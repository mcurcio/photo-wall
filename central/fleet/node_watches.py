"""A process's watch of every enrolled Node (decision 0042): one `nodeapi.hub` NodeWatch per enrolled
serial, each feeding `central/infra/node_state_mirror.py`, so the process reads what a Node states from
memory, and may ask it something over the same connection (`call`, decision 0067). The web process
(central/app.py) and the worker (central/node_bus_wiring.py) each run one.

It follows the enrolled set as FleetHub's look does in the worker (`enrolled_serials_in`): at start, at
each wake its caller hands it (an enrolment, a retirement or a Node's
first boot offer, central/infra/equipment_wakes.py, heard on the process's own LISTEN) and at most HUB_LOOK_SECONDS after the last look, which bounds a missed
wake. A serial that joins gets a watch; one that leaves has its watch stopped and its values dropped.
A database that does not answer a look changes nothing: every watch goes on, with what it heard, until a
look says otherwise. A watch never ends by itself (it reconnects); one that raises ends `run`, which is a
failure of the worker (it restarts), and in the web process a new start (`run_always`): that process goes on
serving, so a watching that had ended there would leave every Node "Can't tell" until Central restarted. Each watch connects as the worker's links do, Central's user in the Node's hub account, so the
hub's configuration is unchanged.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Final, Protocol

import psycopg

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.fleet.node_bus_hub import HUB_LOOK_SECONDS, enrolled_serials_in
from central.infra.node_state_mirror import NodeStateMirror
from nodeapi.hub import HubUnavailable, NodeWatch, run_node_watch

log = logging.getLogger(__name__)

WATCH_AGAIN_SECONDS: Final = 5.0
"""How long `run_always` waits after a failure before it watches every Node again."""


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
        self._running: dict[str, NodeWatch] = {}      # device id -> its watch while it runs
        self._failed: asyncio.Future[None] | None = None

    async def run(self, wakes: Wakes) -> None:
        """Look, then look again at each of `wakes` or after HUB_LOOK_SECONDS, until cancelled; every
        watch is stopped on the way out. A look the database did not answer is logged and looked at again;
        a watch's error propagates."""
        self._failed = asyncio.get_running_loop().create_future()
        try:
            while True:
                seen = wakes.count()
                try:
                    self._track(await asyncio.to_thread(self._enrolled))
                except psycopg.Error as exc:     # the pool's own errors are among them
                    log.warning("enrolled Nodes not read (%s); every watch goes on", type(exc).__name__)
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

    async def run_always(self, wakes: Wakes) -> None:
        """`run`, started again WATCH_AGAIN_SECONDS after anything ends it, until cancelled."""
        while True:
            try:
                await self.run(wakes)
            except Exception:
                log.exception("watching the Nodes failed; starting again")
            await asyncio.sleep(WATCH_AGAIN_SECONDS)

    @property
    def watched(self) -> frozenset[str]:
        """The serials watched now."""
        return frozenset(self._watches)

    async def call(self, device_id: str, component: str, method: str, payload: bytes, *,
                   timeout: float) -> bytes | None:
        """`component`'s `method` on the Node, over its watch's own connection: the reply, or None when it is not
        reached or does not answer within `timeout` (logged). On the loop that runs the watches."""
        watch = self._running.get(device_id)
        if watch is None:
            log.info("%s.%s on %s: not reached", component, method, device_id)
            return None
        try:
            return await watch.call(component, method, payload, timeout=timeout)
        except HubUnavailable as error:
            log.info("%s.%s on %s: not answered: %s", component, method, device_id, error)
            return None

    def _watching(self, serial: str) -> Callable[[NodeWatch | None], None]:
        device_id = device_id_for_serial(serial)

        mine: NodeWatch | None = None

        def watching(watch: NodeWatch | None) -> None:
            nonlocal mine
            if device_id is None:
                return
            if watch is not None:
                self._running[device_id] = watch
            elif self._running.get(device_id) is mine:       # a Node enrolled again has another watch by now
                self._running.pop(device_id, None)
            mine = watch
        return watching

    def _enrolled(self) -> frozenset[str]:
        with self._db.transaction() as conn:
            return enrolled_serials_in(conn)

    def _track(self, serials: frozenset[str]) -> None:
        for serial in sorted(serials - self._watches.keys()):
            stop = asyncio.Event()
            task = asyncio.create_task(run_node_watch(self._hub_url, serial, self._mirror.sink(serial), stop,
                                                      watching=self._watching(serial)),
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
