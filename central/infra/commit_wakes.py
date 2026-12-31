"""A count of wakes heard from PostgreSQL's NOTIFY: how a loop in Central's web process waits for another
transaction's commit, in whichever process it was made, without a timer. Who notifies, and when, is each
channel's own module: central/infra/*_wakes.py."""
from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import Final

from central.db import PoolName
from central.infra.listen import listen

_LISTEN_RETRY_SECONDS: Final = 1.0


class CommitWakes:
    """A count of wakes, so a waiter never misses one that came between two waits: `wake` from any
    thread, `after` on the event loop, `listen` for every process's commits on `channels`, on one
    connection named `application`; a NOTIFY whose payload is `ignored` (its channel's own word for who
    wrote) wakes nobody here. `listening` says whether that LISTEN is up now: while it is
    not, a NOTIFY can be lost, so a reader that caches on these wakes trusts nothing."""

    def __init__(self, channels: tuple[str, ...], application: PoolName, *,
                 ignored: str | None = None) -> None:
        self._channels, self._application, self._ignored = channels, application, ignored
        self._lock = threading.Lock()
        self._count = 0
        self._listening = False
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []

    def count(self) -> int:
        with self._lock:
            return self._count

    @property
    def listening(self) -> bool:
        with self._lock:
            return self._listening

    def _connected(self) -> None:
        with self._lock:
            self._listening = True
        self.wake()

    def _disconnected(self) -> None:
        with self._lock:
            self._listening = False

    def _notified(self, payload: str) -> None:
        if payload != self._ignored:
            self.wake()

    def wake(self) -> None:
        with self._lock:
            self._count += 1
            waiters, self._waiters = self._waiters, []
        for loop, event in waiters:
            with contextlib.suppress(RuntimeError):   # that loop is closed: nobody waits there
                loop.call_soon_threadsafe(event.set)

    async def after(self, seen: int) -> int:
        """The count, once it differs from `seen`."""
        loop = asyncio.get_running_loop()
        while True:
            event = asyncio.Event()
            with self._lock:
                if self._count != seen:
                    return self._count
                self._waiters.append((loop, event))
            await event.wait()

    async def listen(self, dsn: str) -> None:
        """Until cancelled: LISTEN on one connection of its own, waking on each NOTIFY and on every
        (re)connect (notifications sent while none listened are lost)."""
        await listen(dsn, self._channels, application=self._application,
                     connected=self._connected, notified=self._notified, disconnected=self._disconnected,
                     retry_seconds=_LISTEN_RETRY_SECONDS)


__all__ = ["CommitWakes"]
