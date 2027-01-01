"""Independent HostCore composition root; opt-in base service, never imports Player.

The base supplies a root-owned boot configuration (the base tag and the Node's serial). HostCore speaks to Central
only over the Node's bus (decision 0034, S4c): it states the Node (decision 0038; what is wrong with it is
appliance/host/node_health.py's to judge, how far its start got appliance/kernel/node_start.py's), puts its
metrics and facts on the host line and serves the bus's `reboot`. It makes no HTTP request. Run as
`host-core --last-word`, its unit's stop step, it only leaves the Node's `wrong` reading Can't tell
(appliance/host/last_word.py).
"""
from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event

from appliance.host.bus import HostLine, host_session
from appliance.host.host_linux import (
    WATCHDOG_BOOTSTATUS,
    LinuxHostSampler,
    SystemdRebootDriver,
    node_kind,
    reset_cause,
)
from appliance.host.last_word import write_last_word
from appliance.host.light_sensor import IIO_ROOT, LightMeter, start_light_meter
from appliance.host.meter import CameraMeter, start_camera_meter
from appliance.host.node_health import NodeHealthJudge, NodeReadings, start_stated
from appliance.host.reboot import RebootAsks
from appliance.kernel.clock import boot_id
from appliance.kernel.node_start import NodeStart, start_step
from contracts.layers import NodeRebootOutcome
from contracts.node_host_facts import FACT_RULES, BootReportV2, HostFactsState, valid_fact
from contracts.node_link import NODE_BUS_URL
from contracts.node_observation import HostMetricsState, valid_metrics
from contracts.node_state import HOST_METRICS_EVERY, NodeReboot, NodeState
from contracts.strict_json import loads_object
from nodeapi.node import NodeSession as BusSession

log = logging.getLogger(__name__)
# Seconds between two samples of the host's metrics.
TICK_SECONDS = 2


class HostRunner:
    """Every tick samples the metrics, judges the Node and puts both on the host line (HostLine puts
    what changed, and the metrics every minute), and reads the facts once per HOST_METRICS_EVERY seconds on this process's
    monotonic clock (`_line_facts_at`), as PID1's failed units are (`NodeStart`)."""

    # The hardware watchdog's bootstatus, read into the facts' `reset_cause` (issue #125).
    watchdog_bootstatus: Path = WATCHDOG_BOOTSTATUS
    _line_facts_at: float | None = None

    def __init__(self, line: HostLine, node: NodeState, *, start: NodeStart | None = None, monotonic=time.monotonic):
        """`node`: this start of the Node as it is stated before the first tick (its serial, version,
        boot and kind, which no tick changes)."""
        self.line, self.node, self.monotonic = line, node, monotonic
        self.sampler = LinuxHostSampler()
        self.start = NodeStart(units_every_s=HOST_METRICS_EVERY, monotonic=monotonic) if start is None else start
        self.judge = NodeHealthJudge()

    def tick(self) -> None:
        """This tick's metrics and the Node's state onto the host line, and the facts once per
        HOST_METRICS_EVERY."""
        metrics = (self.sampler.sample() + self.sampler.throttling() + self.sampler.memory_rows()
                   + self.sampler.work_rows())
        boot = self.start.report()
        self._state(metrics, boot)
        self.line.metrics(HostMetricsState(valid_metrics(metrics)))
        if self._line_facts_at is None or self.monotonic() - self._line_facts_at >= HOST_METRICS_EVERY:
            self._line_facts_at = self.monotonic()
            values = self._fact_values()
            self.line.facts(HostFactsState(**{name: values.get(name) for name in FACT_RULES}, boot=boot))

    def _state(self, metrics: tuple, boot: BootReportV2 | None) -> None:
        """Judge the Node by what was just read, and state it."""
        # A start that failed has failed for this boot, as its fault has (NodeHealthJudge); records that
        # cannot be read now say nothing new.
        if self.node.start is None or self.node.start.failed is None:
            reached = start_step(boot)
            if reached is not None:
                self.node = self.node.model_copy(update={"start": start_stated(reached)})
        read = {name: value for name, value, *_ in metrics}
        clock = self.sampler.wall_clock()
        flags = {name: None if (value := read.get(name)) is None else bool(value)
                 for name in ("soft_temperature_limit_now", "under_voltage_now")}
        readings = NodeReadings(
            soc_celsius=read.get("soc_temperature"), throttled_now=flags["soft_temperature_limit_now"],
            under_voltage_now=flags["under_voltage_now"], runtime_free_bytes=read.get("runtime_available"),
            clock_set=None if clock is None else clock == "synchronised", uptime_s=read["uptime"],
            start=self.node.start, failed_units=self.start.failed_units())
        self.node = self.node.model_copy(update={"wrong": self.judge.wrong(readings, self.monotonic())})
        self.line.node(self.node)

    def _fact_values(self) -> dict:
        """The facts read now: the sampler's, the boot's base tag and the reset cause."""
        version = self.node.version
        return {**self.sampler.facts(), "base_tag": version if valid_fact("base_tag", version) else None,
                "reset_cause": reset_cause(self.watchdog_bootstatus)}


def begin_reboot(asks: RebootAsks, driver: SystemdRebootDriver) -> None:
    """On HostCore's loop, once an accepted ask was answered: ask PID1 for the reboot, once. One that could
    not be begun, or whose effect is unknown, is never tried again on this boot."""
    ask = asks.take()
    if ask is None:
        return
    log.info("reboot asked over the bus: %s (request %s)", ask.reason, ask.request_id)
    try:
        begun = driver.initiate() is True
    except Exception:
        log.exception("reboot asked over the bus: not begun")
        begun = False
    if not begun:
        log.error("reboot asked over the bus: the Node is not seen to go down")
        asks.could_not()


@dataclass(frozen=True)
class HostBus:
    """HostCore on the Node's bus: its host-line session, the wired light meter and the camera meter
    (decision 0041; None without a camera) feeding it."""
    session: BusSession
    meter: LightMeter
    camera: CameraMeter | None = None

    def stop(self) -> None:
        self.meter.stop()
        if self.camera is not None:
            self.camera.stop()
        self.session.stop()


def start_host_bus(node: NodeState, *, reboot: Callable[[NodeReboot], NodeRebootOutcome],
                   accepted: Callable[[], None], url: str = NODE_BUS_URL, iio_root: Path = IIO_ROOT,
                   camera: bool = True) -> HostBus:
    """The host component on the Node's bus (appliance/host/bus.py `host_session`, which says what `reboot`
    and `accepted` are), on its own thread and never waited on, stating `node`, and a wired light meter,
    if any, and a camera meter, if the Node has a camera and `camera`, each on its own thread onto the
    host line's state; all started (it returns at once)."""
    session = host_session(node, url=url, reboot=reboot, accepted=accepted)
    session.start()
    return HostBus(session, start_light_meter(session.state.put, root=iio_root),
                   start_camera_meter(session.state.put) if camera else None)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("/run/photo-wall-node/host.json"))
    parser.add_argument("--last-word", action="store_true",
                        help="the unit's stop step: leave what is wrong with the Node reading Can't tell")
    args = parser.parse_args()
    if args.last_word:
        write_last_word()
        return
    info = args.config.lstat()
    if args.config.is_symlink() or info.st_uid != 0 or info.st_mode & 0o077:
        raise ValueError("host_configuration_ownership")
    value = loads_object(args.config.read_bytes(), max_bytes=8192)
    if value is None or set(value) != {"base_tag", "serial"}:
        raise ValueError("host_configuration_invalid")
    node = NodeState(serial=value["serial"], version=value["base_tag"], boot=str(boot_id()), kind=node_kind())
    asks, answered, driver = RebootAsks(boot=node.boot), Event(), SystemdRebootDriver()
    bus = start_host_bus(node, reboot=asks.ask, accepted=answered.set)
    runner = HostRunner(HostLine.on(bus.session), node)
    last_tick = 0.0
    try:
        while True:
            if answered.is_set():
                answered.clear()
                begin_reboot(asks, driver)
            if time.monotonic() - last_tick >= TICK_SECONDS:
                last_tick = time.monotonic()
                try:
                    runner.tick()
                except (OSError, ValueError):
                    log.warning("host: a tick failed; sampling again at the next", exc_info=True)
            time.sleep(0.05)
    finally:
        bus.stop()


if __name__ == "__main__":
    main()
