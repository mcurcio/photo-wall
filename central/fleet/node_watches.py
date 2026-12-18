"""A process's watch of every enrolled Node (decision 0042): one `nodeapi.hub` NodeWatch per enrolled
serial, each feeding `central/infra/node_state_mirror.py`, so the process reads what a Node states from
memory. The web process (central/app.py) and the worker (central/node_bus_wiring.py) each run one.

It follows the enrolled set as FleetHub's look does in the worker (`enrolled_serials_in`): at start, at
each wake its caller hands it (the Player state commits every enrolment and retirement is, and a Node's
first boot offer, heard on the process's own LISTEN) and at most HUB_LOOK_SECONDS after the last look, which bounds a missed
wake. A serial that joins gets a watch; one that leaves has its watch stopped and its values dropped.
A watch never ends by itself (it reconnects); one that raises is a failure of the process and ends
`run`. Each watch connects as the worker's links do, Central's user in the Node's hub account, so the
hub's configuration is unchanged.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Protocol

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.fleet.node_bus_hub import HUB_LOOK_SECONDS, enrolled_serials_in
from central.infra.node_state_mirror import NodeStateMirror
from nodeapi.hub import run_node_watch

log = logging.getLogger(__name__)


class Wakes(Protocol):
    """A count of commits that may have changed the enrolled set (`central/infra/commit_wakes.py`)."""

    def count(self) -> int: ...

    async def after(self, seen: int) -> int: ...


class NodeWatches:
    """Every enrolled Node's watch, each a long-lived task of the process."""

    def __init__(self, db: Database, hub_url: str, mirror: NodeStateMirror) -> None:
        self._db = db
        self._hub_url = hub_url
        self._mirror = mirror
        self._watches: dict[str, tuple[asyncio.Event, asyncio.Task[None]]] = {}
        self._failed: asyncio.Future[None] | None = None

    async def run(self, wakes: Wakes) -> None:
        """Look, then look again at each of `wakes` or after HUB_LOOK_SECONDS, until cancelled; every
        watch is stopped on the way out. A database error or a watch's error propagates."""
        self._failed = asyncio.get_running_loop().create_future()
        try:
            while True:
                seen = wakes.count()
                self._track(await asyncio.to_thread(self._enrolled))
                wake = asyncio.ensure_future(wakes.after(seen))
                try:
                    await asyncio.wait((wake, self._failed), timeout=HUB_LOOK_SECONDS,
                                       return_when=asyncio.FIRST_COMPLETED)
                finally:
                    wake.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await wake
                if self._failed.done():
                    self._failed.result()
        finally:
            await self._stop(list(self._watches))

    @property
    def watched(self) -> frozenset[str]:
        """The serials watched now."""
        return frozenset(self._watches)

    def _enrolled(self) -> frozenset[str]:
        with self._db.transaction() as conn:
            return enrolled_serials_in(conn)

    def _track(self, serials: frozenset[str]) -> None:
        for serial in sorted(serials - self._watches.keys()):
            stop = asyncio.Event()
            task = asyncio.create_task(run_node_watch(self._hub_url, serial, self._mirror.sink(serial), stop),
                                       name=f"node-watch {serial}")
            task.add_done_callback(self._ended)
            self._watches[serial] = (stop, task)
        gone = [serial for serial in self._watches if serial not in serials]
        if gone:
            asyncio.ensure_future(self._stop(gone))

    async def _stop(self, serials: list[str]) -> None:
        stopping = [self._watches.pop(serial) for serial in serials if serial in self._watches]
        for stop, _ in stopping:
            stop.set()
        for _, task in stopping:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        for serial in serials:
            device_id = device_id_for_serial(serial)
            if device_id is not None:
                self._mirror.forget(device_id)

    def _ended(self, task: asyncio.Task[None]) -> None:
        if task.cancelled() or task.exception() is None:
            return
        log.error("node watch failed: %r", task.exception())
        if self._failed is not None and not self._failed.done():
            self._failed.set_exception(task.exception())


__all__ = ["NodeWatches"]
