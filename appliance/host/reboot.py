"""A Reboot of the Node between the bus and HostCore's loop (decision 0038), as appliance/apps/restart.py is
for a Restart of the Player.

The bus method is answered on the session's thread, at once; the reboot itself is the loop's
(appliance/host/host_runner.py). `RebootAsks` stands between them and judges the whole ask from what it
holds, in contracts/node_state.py's order, so one ask delivered twice, or a late one naming a boot that is
over, reboots nothing. The Node goes down for good with this process, so nothing is ever settled: a new
boot is the end.
"""
from __future__ import annotations

from threading import Lock

from contracts.layers import NodeRebootOutcome
from contracts.node_state import NodeReboot


class RebootAsks:
    """`ask` (the session's thread) answers an ask and holds an accepted one for `take` (the loop's
    thread); `could_not` (the loop) says its initiation failed on this boot, which none repeats."""

    def __init__(self, *, boot: str) -> None:
        self._lock = Lock()
        self._boot = boot
        self._served: set[str] = set()
        self._waiting: NodeReboot | None = None
        self._under_way = self._failed = False

    def ask(self, ask: NodeReboot) -> NodeRebootOutcome:
        """The answer, before the Node goes down; an accepted ask waits for the loop."""
        with self._lock:
            if ask.request_id in self._served or ask.boot != self._boot:
                return NodeRebootOutcome.ALREADY_DONE
            if self._under_way:
                return NodeRebootOutcome.ALREADY_REBOOTING
            if self._failed:
                return NodeRebootOutcome.REBOOT_NOT_POSSIBLE
            self._served.add(ask.request_id)
            self._under_way, self._waiting = True, ask
            return NodeRebootOutcome.ACCEPTED

    def take(self) -> NodeReboot | None:
        """The accepted ask, once."""
        with self._lock:
            waiting, self._waiting = self._waiting, None
            return waiting

    def could_not(self) -> None:
        """The accepted reboot could not be begun: no later ask of this boot is tried."""
        with self._lock:
            self._under_way, self._failed = False, True


__all__ = ["RebootAsks"]
