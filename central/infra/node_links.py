"""One pipe's NodeLink supervisor: every tracked Node's link, recorded in PostgreSQL (E3b design §7.2
"NodeLink supervisors", §9.1, §11).

The fleet pipe and the show pipe each run one `NodeLinks` in the worker, on its own hub connection per
Node (`nodeapi.hub.run_link`), so the pipes stay apart: a link reads, cursors and writes only its own
pipe's streams. Each link is a long-lived task, never a job and never a process per Node; it
reconnects by itself. A Node that leaves the tracked set has its link stopped and its records kept. A
store error is Central's own failure: it ends the supervisor, and the worker with it. `call` asks one
Node's method over its running link (the fleet pipe's: the host's `reboot`, central/fleet/pi_reboot.py).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Collection
from typing import Protocol

from central.content_catalog.catalog import device_id_for_serial
from central.infra.node_link_store import PgLinkStores
from contracts.node_link import Pipe
from contracts.time import Clock, SystemClock
from nodeapi.hub import DocumentSource, HubUnavailable, NodeLink, run_link

log = logging.getLogger(__name__)


class DocumentSources(Protocol):
    """Central's desired-document projections, one `DocumentSource` per (Node, pipe) link, as
    `PgLinkStores.store` is one LinkStore per link (roadmap 1b, slice C1): a projection is per Node,
    and `nodeapi.hub.DocumentSource.documents(stream)` names no Node."""

    def source(self, serial: str, pipe: Pipe) -> DocumentSource: ...


class NodeLinks:
    """Every tracked Node's link on one pipe, each a long-lived task (never a job, never a process per
    Node): a serial that joins gets a link, one that leaves has its link stopped; records are kept."""

    def __init__(self, pipe: Pipe, hub_url: str, stores: PgLinkStores, documents: DocumentSources, *,
                 clock: Clock | None = None) -> None:
        """`clock` (default SystemClock()): Central's, which times each link's last answered read of its
        Node, kept as the Node's last heard (`nodeapi.hub.LinkStore.unreached`)."""
        self._pipe = Pipe(pipe)
        self._clock = clock or SystemClock()
        self._hub_url = hub_url
        self._stores = stores
        self._documents = documents
        self._links: dict[str, tuple[asyncio.Event, asyncio.Task[None]]] = {}
        self._running: dict[str, NodeLink] = {}   # device id -> its link while it runs
        self._failed = asyncio.Event()
        self._error: BaseException | None = None

    async def track(self, serials: Collection[str]) -> None:
        """Start a link for each serial not linked; stop and await each linked serial not listed."""
        wanted = set(serials)
        for serial in sorted(wanted - self._links.keys()):
            stop = asyncio.Event()
            task = asyncio.create_task(
                run_link(self._hub_url, serial, self._pipe, self._stores.store(serial, self._pipe),
                         self._documents.source(serial, self._pipe), stop, clock=self._clock,
                         linked=self._linked(serial)),
                name=f"node-link {self._pipe} {serial}")
            task.add_done_callback(self._ended)
            self._links[serial] = (stop, task)
        await self._stop([serial for serial in self._links if serial not in wanted])

    @property
    def pipe(self) -> Pipe:
        return self._pipe

    async def call(self, device_id: str, component: str, method: str, payload: bytes, *,
                   timeout: float) -> bytes | None:
        """`component`'s `method` on `device_id`'s Node over its running link: the reply, or None when
        it has no link now or does not answer within `timeout` (logged)."""
        link = self._running.get(device_id)
        if link is None:
            log.info("%s %s.%s on %s: no link now", self._pipe, component, method, device_id)
            return None
        try:
            return await link.call(component, method, payload, timeout=timeout)
        except HubUnavailable as error:
            log.info("%s %s.%s on %s: not answered: %s", self._pipe, component, method, device_id, error)
            return None

    def _linked(self, serial: str):
        device_id = device_id_for_serial(serial)

        def linked(link: NodeLink | None) -> None:
            if device_id is None:
                return
            if link is None:
                self._running.pop(device_id, None)
            else:
                self._running[device_id] = link
        return linked

    async def run(self, stop: asyncio.Event) -> None:
        """Until `stop` or a link fails, then stop every link; raises the first exception a link
        raised (a store error)."""
        stopping = asyncio.create_task(stop.wait())
        failing = asyncio.create_task(self._failed.wait())
        try:
            await asyncio.wait((stopping, failing), return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in (stopping, failing):
                waiter.cancel()
            await self._stop(list(self._links))
        if self._error is not None:
            raise self._error

    async def _stop(self, serials: list[str]) -> None:
        links = [self._links.pop(serial) for serial in serials]
        for stop, _ in links:
            stop.set()
        for _, task in links:
            with contextlib.suppress(Exception):   # a link's own error is `run`'s to raise
                await task

    def _ended(self, task: asyncio.Task[None]) -> None:
        if task.cancelled() or task.exception() is None:
            return
        log.error("%s ended: %r", task.get_name(), task.exception())
        if self._error is None:
            self._error = task.exception()
        self._failed.set()
