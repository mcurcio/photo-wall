"""The watch of problems (decision 0050): the web process's own loop, which looks once every LOOK_SECONDS and
sends what is due. It is not a step of the scheduler nor a job of the worker, because both are among
what it reports. A look or a send that fails is logged and tried again; nothing ends the loop but its
cancellation. What it did last is `health`, /healthz's `problems` part."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from central.problems.policy import LOOK_SECONDS
from central.problems.ports import Due, MessageSender, Problems

LOG = logging.getLogger(__name__)


class ProblemWatch:
    def __init__(self, problems: Problems, sender: MessageSender, *, now: Callable[[], float] = time.time,
                 look_seconds: float = LOOK_SECONDS) -> None:
        self._problems, self._sender, self._now, self._look_seconds = problems, sender, now, look_seconds
        self._last_look: float | None = None
        self._failing_since: float | None = None

    def health(self) -> dict[str, Any]:
        """`status`: "ok", "failing" since its first failure in a row, or "starting" before its first look."""
        status = "failing" if self._failing_since is not None else "starting" if self._last_look is None else "ok"
        return {"status": status, "last_look": self._last_look, "since": self._failing_since}

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        look_at = loop.time()
        while True:
            wait = look_at - loop.time()
            try:
                if wait <= 0:
                    look_at = loop.time() + self._look_seconds
                    wait = self._look_seconds
                    await asyncio.to_thread(self._problems.look)
                    self._last_look = self._now()
                await self._send()
                due = await asyncio.to_thread(self._problems.next_due_in)
                self._failing_since = None
                if due is not None:
                    wait = min(wait, due)
            except Exception as error:       # the type alone: a driver's message may carry a connection string
                if self._failing_since is None:
                    self._failing_since = self._now()
                    LOG.warning("the watch of problems failed (%s); it goes on", type(error).__name__)
            await asyncio.sleep(max(1.0, min(wait, look_at - loop.time())))

    async def _send(self) -> None:
        """One message on each channel, at once, so a channel that does not answer holds up neither the
        others nor the next look."""
        async def one(due: Due) -> None:
            sent = await self._sender.send(due.kind, due.address, due.message)
            await asyncio.to_thread(self._problems.tried, due, sent)

        ended = await asyncio.gather(*map(one, await asyncio.to_thread(self._problems.due)), return_exceptions=True)
        for error in ended:
            if error is not None:
                raise error


__all__ = ["ProblemWatch"]
