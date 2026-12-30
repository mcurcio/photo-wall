"""One process held by a pidfd, so "is it still running?" is one kernel call and never a program.

A pid names whichever process has it now; a pidfd names one process for good, and the kernel makes it
readable once that process has ended. So a process whose identity was checked in full while
it was held needs no second check: until the pidfd says it ended it is that same process, whatever
becomes of its pid (decision 0046).
"""
from __future__ import annotations

import os
import select


class HeldProcess:
    """A process as `open` found it. Whoever opened it closes it."""

    def __init__(self, descriptor: int) -> None:
        self._descriptor = descriptor

    @classmethod
    def open(cls, pid: int) -> HeldProcess | None:
        """Hold whichever process has `pid` now; None when none has, or it cannot be held. Check
        its identity after this, never before: only then is what the check proved true of the
        process held."""
        try:
            return cls(os.pidfd_open(pid))
        except (OSError, ValueError):
            return None

    def running(self) -> bool:
        """Whether the process has not ended. False once closed."""
        if self._descriptor < 0:
            return False
        poll = select.poll()
        poll.register(self._descriptor, select.POLLIN)
        return not poll.poll(0)

    def close(self) -> None:
        descriptor, self._descriptor = self._descriptor, -1
        if descriptor >= 0:
            os.close(descriptor)


__all__ = ["HeldProcess"]
