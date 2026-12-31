"""The process a surface grant names: checked in full when a grant is decided, held after that, so a
presented frame costs one kernel call and starts no program (decision 0046)."""
from __future__ import annotations

from collections.abc import Callable

from appliance.kernel.held_process import HeldProcess
from contracts.node_protocol import NodeProcessIdentity

from .weston import SurfaceGrant


class GrantedProcess:
    """`check` is the full check (`runner.verify_process`: PID1's main process and invocation around
    the kernel's start time, user and cgroup). One process is held, the last one `verify` passed:
    the Player is one process, whatever Outputs it draws on. Used on the display controller's main
    loop alone."""

    def __init__(self, check: Callable[[SurfaceGrant], bool]) -> None:
        self._check = check
        self._who: tuple[NodeProcessIdentity, int] | None = None   # the held process and its user
        self._held: HeldProcess | None = None

    def verify(self, grant: SurfaceGrant) -> bool:
        """The full check, for a decision: a grant, a candidate, a revision, a release. A process
        that passes is held from before its check; one that cannot be held passes all the same."""
        held = HeldProcess.open(grant.surface.process.pid)
        # One that ended meanwhile passes nothing: until PID1 reaps it, it still looks whole.
        passed = self._check(grant) and (held is None or held.running())
        if held is not None and not passed:
            held.close()
            held = None
        if self._held is not None:
            self._held.close()
        self._who, self._held = (grant.surface.process, grant.uid), held
        return passed

    def alive(self, grant: SurfaceGrant) -> bool:
        """Whether the grant's process is still the one that passed `verify`, for a frame already
        shown. A grant whose process is not the held one is checked in full."""
        if self._held is not None and self._who == (grant.surface.process, grant.uid):
            return self._held.running()
        return self.verify(grant)


__all__ = ["GrantedProcess"]
