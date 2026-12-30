"""The app's driver with its current run held (decision 0046).

The broker looks at the app twice a turn, several turns a second, and each full look
(`SystemdAppProcessDriver.current`) starts `systemctl` twice. A run observed in full once and held by
its pidfd is the same run of the same unit until the kernel says it ended: PID1 gives a unit another
main process or invocation only after that process is gone, and the Player can change neither its
cgroup, its user nor its root (`process_linux.app_unit_properties`: no capabilities, no new
privileges). So a look while it runs asks the kernel alone.
"""
from __future__ import annotations

from pathlib import Path
from uuid import UUID

from appliance.apps.broker import AppProcessDriver, Launch, PurposefulRestart, RunningApp
from appliance.kernel.held_process import HeldProcess
from appliance.process_identity import read_proc_start_ticks
from contracts.app_environment import AppEnvironmentRefV2


class HeldRunDriver:
    """`AppProcessDriver` over another: `current` answers the held run while it runs, and every other
    look, effect and fault is the inner driver's. The inner driver's own looks stay full, so a start,
    a stop's end and an adoption are proved as before.

    While the unit stops, its process still running, `current` answers the run where a full look
    raises AppUnitSettling; both leave the broker waiting, and the look after the process ended is a
    full one. A process stuck in the kernel that outlives its unit (systemd gave the unit up) is
    still answered, where a full look finds no run: the Player then reads Not responding, not
    Stopped, until the process ends (decision 0046). A run that cannot be held is looked at in full every time."""

    def __init__(self, driver: AppProcessDriver, *, proc: Path = Path("/proc")) -> None:
        self._driver, self._proc = driver, proc
        self._run: RunningApp | None = None
        self._held: HeldProcess | None = None

    def current(self) -> RunningApp | None:
        if self._held is not None and self._held.running():
            return self._run
        self._release()
        run = self._driver.current()
        if run is not None:
            held = HeldProcess.open(run.process.pid)
            if held is not None and read_proc_start_ticks(self._proc, run.process.pid) == run.process.start_ticks:
                self._run, self._held = run, held
            elif held is not None:
                held.close()
        return run

    def _release(self) -> None:
        if self._held is not None:
            self._held.close()
        self._run = self._held = None

    def start(self, environment: AppEnvironmentRefV2, operation_id: UUID) -> RunningApp:
        return self._driver.start(environment, operation_id)

    def stop(self) -> None:
        self._driver.stop()

    def stop_foreign(self) -> None:
        self._driver.stop_foreign()

    def verify(self, environment: AppEnvironmentRefV2) -> bool:
        return self._driver.verify(environment)

    def select(self, environment: AppEnvironmentRefV2) -> None:
        self._driver.select(environment)

    def display_incarnation(self) -> str | None:
        return self._driver.display_incarnation()

    def launched(self) -> Launch | None:
        return self._driver.launched()

    def unit_collected(self) -> bool:
        return self._driver.unit_collected()

    def purposeful_restart(self) -> PurposefulRestart | None:
        return self._driver.purposeful_restart()


__all__ = ["HeldRunDriver"]
