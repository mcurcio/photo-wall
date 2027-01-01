"""One piece of work in a program of its own that ends with it (decision 0068): its memory goes back whole, a file
that crashes the decoder takes nothing else along, and giving up stops it."""
from __future__ import annotations

import asyncio
import multiprocessing
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Final

from media.work.model import NotDone

SECONDS: Final = 120.0
"""The longest one piece of work may take; a photo takes a second or a few."""
_PROGRAMS: Final = multiprocessing.get_context("spawn")


async def alone[**P, T](work: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """What `work` answers; NotDone as it raised it, or `lost` when it ended otherwise. `work` and what it takes and
    gives cross between programs, so they are plain values and functions of a module."""
    if kwargs:
        raise TypeError("work takes its arguments in order")
    ours, theirs = _PROGRAMS.Pipe(duplex=False)
    program = _PROGRAMS.Process(target=_do, args=(theirs, work, args), daemon=True)
    loop, answered = asyncio.get_running_loop(), asyncio.Event()
    try:
        await asyncio.to_thread(program.start)
        theirs.close()
        loop.add_reader(ours.fileno(), answered.set)                 # an answer, or the program's end
        try:
            async with asyncio.timeout(SECONDS):
                await answered.wait()
            answer = await asyncio.to_thread(ours.recv)
        except (TimeoutError, EOFError, OSError):
            raise NotDone("lost") from None
        finally:
            loop.remove_reader(ours.fileno())
    finally:
        if program.pid is not None:
            program.kill()
            program.join()
        ours.close()
        theirs.close()
    if isinstance(answer, NotDone):
        raise answer
    return answer


def _do(answer: Connection, work: Callable[..., object], args: tuple[object, ...]) -> None:
    try:
        answer.send(work(*args))
    except NotDone as reason:
        answer.send(reason)


__all__ = ["SECONDS", "alone"]
