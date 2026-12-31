"""The one judge of what is wrong with the Node (decision 0038), pure: HostCore's loop reads, this
judges, the host line states it (appliance/host/bus.py `HostLine.node`). Nothing about the Player, an
HDMI port or a Display is judged here: each is its own layer's.

A fault holds and clears by its own rule (`NodeHealthJudge`), so a value on a threshold does not flap.
A reading that is None (it could not be read now) keeps the fault as it was.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from appliance.kernel.app_facts import PLAYER_UNIT
from appliance.kernel.capacity import MIB
from appliance.kernel.node_start import STAGE_UNITS, FailedUnits, StartReached
from contracts.layers import CANT_TELL, NodeFault, NodeWrong
from contracts.node_observation import HOST_METRIC_BANDS
from contracts.node_state import StartFailure, StartStep

TOO_HOT_CLEARS_C: Final = 75
LOW_POWER_HOLD_S: Final = 60                 # low power clears after this long with none seen
CLOCK_GRACE_S: Final = 120                   # an unset clock is no fault this soon after power-on
STORAGE_LOW_BYTES: Final = 64 * MIB          # free on /run, which is memory
STORAGE_CLEARS_BYTES: Final = 128 * MIB
# Failed units that are never PART_STOPPED: the Player's own is the Player's to state, a stage of the
# start is START_FAILED, which names it, and with the Pi's own page gone (decision 0048) it still does all
# it is for.
PAGE_UNITS: Final = ("photo-wall-page.socket", "photo-wall-page.service")
NOT_A_PART: Final[frozenset[str]] = frozenset({PLAYER_UNIT, *STAGE_UNITS.values(), *PAGE_UNITS})


def _alarm(name: str) -> float:
    """The band at which metric `name` is an alarm (contracts/node_observation.py, the one table)."""
    alarm = next(band.alarm_at for band in HOST_METRIC_BANDS if band.name == name)
    assert alarm is not None
    return alarm


TOO_HOT_C: Final = _alarm("soc_temperature")


@dataclass(frozen=True, slots=True)
class NodeReadings:
    """What HostCore read of the Node now; None: it could not be read."""
    soc_celsius: float | None
    throttled_now: bool | None         # the firmware's soft temperature limit holds now
    under_voltage_now: bool | None
    runtime_free_bytes: int | None     # free on /run
    clock_set: bool | None             # the kernel's verdict on the wall clock
    uptime_s: float
    start: StartStep | None
    failed_units: FailedUnits | None   # None: never read on this boot


def start_stated(reached: StartReached) -> StartStep:
    """How far the start got, in the Node's own words (`NodeState.start`)."""
    return StartStep(step=reached.step, failed=None if reached.fault is None else StartFailure(
        reason=reached.fault, needed_bytes=reached.needed_bytes, room_bytes=reached.room_bytes))


class NodeHealthJudge:
    """Told the readings and the caller's time on one monotonic clock; keeps only what its holds need."""

    def __init__(self) -> None:
        self._held: set[NodeFault] = set()
        self._limited = False                      # the firmware's limit as last read
        self._low_power_s: float | None = None     # under-voltage last seen
        self._units_read = False

    def wrong(self, readings: NodeReadings, now_s: float) -> NodeWrong:
        """The Node's faults now, in `NodeFault` order; `cant_tell` while its units were never read and
        no fault holds."""
        self._too_hot(readings)
        self._low_power(readings.under_voltage_now, now_s)
        if readings.runtime_free_bytes is not None:
            self._hold(NodeFault.STORAGE_LOW, readings.runtime_free_bytes < STORAGE_LOW_BYTES,
                       readings.runtime_free_bytes > STORAGE_CLEARS_BYTES)
        if readings.clock_set is not None:
            self._hold(NodeFault.CLOCK_NOT_SET, not readings.clock_set and readings.uptime_s >= CLOCK_GRACE_S,
                       readings.clock_set)
        self._hold(NodeFault.START_FAILED, readings.start is not None and readings.start.failed is not None, False)
        if readings.failed_units is not None:
            self._units_read = True
            named, more = readings.failed_units
            stopped = more > 0 or any(unit not in NOT_A_PART for unit in named)
            self._hold(NodeFault.PART_STOPPED, stopped, not stopped)
        if not self._held and not self._units_read:
            return CANT_TELL
        return tuple(fault for fault in NodeFault if fault in self._held)

    def _hold(self, fault: NodeFault, holds: bool, clears: bool) -> None:
        if holds:
            self._held.add(fault)
        elif clears:
            self._held.discard(fault)

    def _too_hot(self, readings: NodeReadings) -> None:
        if readings.throttled_now is not None:
            self._limited = readings.throttled_now
        celsius = readings.soc_celsius
        self._hold(NodeFault.TOO_HOT, self._limited or (celsius is not None and celsius >= TOO_HOT_C),
                   celsius is not None and celsius < TOO_HOT_CLEARS_C)

    def _low_power(self, under_voltage: bool | None, now_s: float) -> None:
        if under_voltage:
            self._low_power_s = now_s
        self._hold(NodeFault.LOW_POWER, under_voltage is True,
                   under_voltage is False and self._low_power_s is not None
                   and now_s - self._low_power_s >= LOW_POWER_HOLD_S)


__all__ = ["CLOCK_GRACE_S", "LOW_POWER_HOLD_S", "NOT_A_PART", "STORAGE_CLEARS_BYTES", "STORAGE_LOW_BYTES",
           "TOO_HOT_C", "TOO_HOT_CLEARS_C", "NodeHealthJudge", "NodeReadings", "start_stated"]
