"""How far this start of the Node got (decision 0038): the boot stages' own records and PID1's failed
units, read as one step. Shared by HostCore, which states it (contracts/node_state.py `StartStep`), and
the app broker, which starts the Player once the start is done (appliance/apps/broker_runner.py).

`start_step` is the one rule, pure. `NodeStart` reads for it: the stage records each time
(appliance/kernel/boot_stage.py: three small files), PID1's failed units (one bounded `systemctl`) at
most once per its interval. Units that cannot be read now keep the last reading; until one succeeds they
are not read, never "none failed".
"""
from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final

from appliance.kernel.boot_stage import DIRECTORY, read_boot_report
from contracts.layers import StartStepName
from contracts.node_host_facts import BOOT_STAGES, MAX_BOOT_FAILED_UNITS, BootReportV2
from contracts.node_protocol import token

FailedUnits = tuple[tuple[str, ...], int]      # the units named, and how many more there are

STAGE_UNITS: Final[Mapping[str, str]] = MappingProxyType(
    {stage: f"photo-wall-node-{stage}.service" for stage in BOOT_STAGES})
_STEPS: Final[Mapping[str, StartStepName]] = MappingProxyType(
    {"handoff": StartStepName.HANDOFF, "storage": StartStepName.STORAGE, "prepare": StartStepName.PREPARE_PLAYER})
UNIT_FAILED: Final = "unit_failed"             # the reason of a stage that died before it recorded why


@dataclass(frozen=True, slots=True)
class StartReached:
    """The step this start of the Node is in, or done; `fault`: why it failed there (a stage record's
    token, or UNIT_FAILED), with, for want of room, the bytes it needed and the bytes there were."""
    step: StartStepName
    fault: str | None = None
    needed_bytes: int | None = None
    room_bytes: int | None = None


def _unit_name(value: str) -> bool:
    try:
        token(value, 96)
    except ValueError:
        return False
    return True


def failed_base_units() -> FailedUnits:
    """PID1's failed `photo-wall-*` units on this boot, from one bounded `systemctl` call:
    full names, sorted and unique, at most MAX_BOOT_FAILED_UNITS, and the count of the rest
    (with any name the contract's token rule refuses, never stripped). The stage units are
    included: their own records may be missing (killed before the exit write, or a record
    write failed). Raises ValueError("failed_units_unreadable") when the list
    cannot be read: a value that cannot be read is never sent as "nothing failed"."""
    try:
        result = subprocess.run(["/usr/bin/systemctl", "list-units", "--state=failed", "--plain",
                                 "--no-legend", "photo-wall-*"], capture_output=True, text=True,
                                check=True, timeout=0.25, env={"PATH": "/usr/bin", "LANG": "C"})
        if len(result.stdout) > 4096:
            raise ValueError("failed_units_bound")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError("failed_units_unreadable") from error
    names = sorted({line.split()[0] for line in result.stdout.splitlines() if line.split()})
    valid = [name for name in names if name.startswith("photo-wall-") and _unit_name(name)]
    kept = tuple(valid[:MAX_BOOT_FAILED_UNITS])
    return kept, len(names) - len(kept)


def start_step(report: BootReportV2 | None) -> StartReached | None:
    """PURE. The first stage of BOOT_STAGES not `done`: the step the start is in, with why it failed when
    it did; all done: DONE. `refused` carries its two numbers, `failed` its fault. A stage still
    `running`, or with no record, whose unit has failed died before it could say why (UNIT_FAILED).
    None when there is no report."""
    if report is None:
        return None
    records = {record.stage: record for record in report.stages}
    for stage in BOOT_STAGES:
        record = records.get(stage)
        if record is not None and record.state == "done":
            continue
        if record is not None and record.fault is not None:
            return StartReached(_STEPS[stage], record.fault, record.required_bytes, record.room_bytes)
        return StartReached(_STEPS[stage], UNIT_FAILED if STAGE_UNITS[stage] in (report.failed_units or ()) else None)
    return StartReached(StartStepName.DONE)


class NodeStart:
    """Reads this start of the Node. One thread's: each program's own loop."""

    def __init__(self, *, units_every_s: float, directory: Path = DIRECTORY,
                 units: Callable[[], FailedUnits] | None = None, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._every, self._directory, self._units = units_every_s, directory, units or failed_base_units
        self._monotonic = monotonic
        self._read_at: float | None = None
        self._failed: FailedUnits | None = None

    def failed_units(self) -> FailedUnits | None:
        """The failed units as last read, read again once the interval has passed; None: never read."""
        now = self._monotonic()
        if self._read_at is None or now - self._read_at >= self._every:
            self._read_at = now
            try:
                self._failed = self._units()
            except (OSError, ValueError):
                pass     # unreadable now: the last reading stands
        return self._failed

    def report(self) -> BootReportV2 | None:
        """The stages' records now, and the failed units."""
        return read_boot_report(directory=self._directory, units=self.failed_units)

    def step(self) -> StartReached | None:
        """`start_step` of the report now."""
        return start_step(self.report())


__all__ = ["STAGE_UNITS", "UNIT_FAILED", "FailedUnits", "NodeStart", "StartReached", "failed_base_units", "start_step"]
