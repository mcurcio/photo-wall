"""What is wrong with the Node (decision 0038; appliance/host/node_health.py): each fault holds and clears
by its own rule, and HostCore's tick states the whole Node, from the stage records as they are written."""
from __future__ import annotations

from dataclasses import replace

import pytest
from node.host.fake_host import NODE, UPTIME, host_runner

from appliance.host.bus import HostLine
from appliance.host.host_linux import node_kind
from appliance.host.node_health import (
    CLOCK_GRACE_S,
    LOW_POWER_HOLD_S,
    NOT_A_PART,
    STORAGE_CLEARS_BYTES,
    STORAGE_LOW_BYTES,
    TOO_HOT_C,
    TOO_HOT_CLEARS_C,
    NodeHealthJudge,
    NodeReadings,
)
from appliance.kernel.boot_stage import run_stage, write_stage
from appliance.kernel.capacity import StorageShort
from contracts.layers import CANT_TELL, NodeFault, StartStepName
from contracts.node_host_facts import BootStageV2
from contracts.node_state import (
    HOST_METRICS_EVERY,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    StartFailure,
    StartStep,
    decode_node_state,
)

DONE = StartStep(step=StartStepName.DONE, failed=None)
REFUSED = StartStep(step=StartStepName.PREPARE_PLAYER,
                    failed=StartFailure(reason="node_storage_capacity", needed_bytes=900, room_bytes=400))
WELL = NodeReadings(soc_celsius=52.0, throttled_now=False, under_voltage_now=False, runtime_free_bytes=3 * 1024**3,
                    clock_set=True, uptime_s=10_000, start=DONE, failed_units=((), 0))
BROKER, BUS = "photo-wall-app-broker.service", "photo-wall-bus.service"

# fault -> the readings in turn, each with its time and whether the fault holds after it.
TURNS = {
    "hot by its sensor": (NodeFault.TOO_HOT, [
        (0, {"soc_celsius": TOO_HOT_C - 0.1}, False), (2, {"soc_celsius": TOO_HOT_C}, True),
        (4, {"soc_celsius": None}, True), (6, {"soc_celsius": TOO_HOT_CLEARS_C}, True),
        (8, {"soc_celsius": TOO_HOT_CLEARS_C - 0.1}, False)]),
    "hot by the firmware's limit": (NodeFault.TOO_HOT, [
        (0, {"throttled_now": True}, True), (2, {"throttled_now": None}, True),
        (4, {"soc_celsius": 76.0}, True), (6, {}, False)]),
    "low power": (NodeFault.LOW_POWER, [
        (0, {"under_voltage_now": True}, True), (LOW_POWER_HOLD_S - 1, {}, True),
        (LOW_POWER_HOLD_S, {"under_voltage_now": True}, True), (2 * LOW_POWER_HOLD_S - 1, {}, True),
        (2 * LOW_POWER_HOLD_S, {"under_voltage_now": None}, True), (2 * LOW_POWER_HOLD_S + 2, {}, False)]),
    "storage": (NodeFault.STORAGE_LOW, [
        (0, {"runtime_free_bytes": STORAGE_LOW_BYTES}, False), (2, {"runtime_free_bytes": STORAGE_LOW_BYTES - 1}, True),
        (4, {"runtime_free_bytes": STORAGE_CLEARS_BYTES}, True), (6, {"runtime_free_bytes": None}, True),
        (8, {"runtime_free_bytes": STORAGE_CLEARS_BYTES + 1}, False)]),
    "clock": (NodeFault.CLOCK_NOT_SET, [
        (0, {"clock_set": False, "uptime_s": CLOCK_GRACE_S - 1}, False),
        (2, {"clock_set": False, "uptime_s": CLOCK_GRACE_S}, True), (4, {"clock_set": None}, True), (6, {}, False)]),
    "start": (NodeFault.START_FAILED, [(0, {"start": REFUSED}, True), (2, {"start": None}, True), (4, {}, True)]),
    "a part": (NodeFault.PART_STOPPED, [
        (0, {"failed_units": ((BUS,), 0)}, True), (2, {"failed_units": None}, True), (4, {}, False)]),
    "a part PID1's list did not name": (NodeFault.PART_STOPPED, [(0, {"failed_units": ((), 1)}, True), (2, {}, False)]),
    "never the Player or a stage of the start": (NodeFault.PART_STOPPED, [
        (0, {"failed_units": ((unit,), 0)}, False) for unit in sorted(NOT_A_PART)]),
    "never the Pi's own page, which nothing depends on": (NodeFault.PART_STOPPED, [
        (0, {"failed_units": (("photo-wall-page.service", "photo-wall-page.socket"), 0)}, False)]),
}


@pytest.mark.parametrize("fault, turns", TURNS.values(), ids=TURNS.keys())
def test_each_fault_holds_and_clears_by_its_rule_alone(fault, turns):
    judge = NodeHealthJudge()
    for now, read, holds in turns:
        assert judge.wrong(replace(WELL, **read), now) == ((fault,) if holds else ()), (now, read)


def test_a_healthy_node_states_no_fault_and_several_are_in_the_stated_order():
    assert NodeHealthJudge().wrong(WELL, 0) == ()
    everything = NodeReadings(soc_celsius=90, throttled_now=True, under_voltage_now=True, runtime_free_bytes=0,
                              clock_set=False, uptime_s=CLOCK_GRACE_S, start=REFUSED, failed_units=((BUS,), 0))
    assert NodeHealthJudge().wrong(everything, 0) == tuple(NodeFault)


def test_units_never_read_are_cant_tell_until_a_fault_or_a_reading():
    judge = NodeHealthJudge()
    assert judge.wrong(replace(WELL, failed_units=None), 0) == CANT_TELL
    assert judge.wrong(replace(WELL, failed_units=None, soc_celsius=90), 2) == (NodeFault.TOO_HOT,)
    assert judge.wrong(replace(WELL, failed_units=None), 4) == CANT_TELL
    assert judge.wrong(WELL, 6) == ()
    assert judge.wrong(replace(WELL, failed_units=None), 8) == ()


# -- HostCore's tick -----------------------------------------------------------------------------


class Stated:
    """A real HostLine: what its `node` key and its records hold."""

    def __init__(self, tmp_path, **read) -> None:
        self.clock, self.units, self.keys, self.records = [100.0], ((), 0), [], []
        line = HostLine(lambda key, value: self.keys.append(decode_node_state(value)) if key == HOST_NODE_KEY else None,
                        lambda subject, value: self.records.append((subject, decode_node_state(value))),
                        monotonic=lambda: self.clock[0])
        self.runner = host_runner(line, monotonic=lambda: self.clock[0], stages=tmp_path, units=lambda: self.units, **read)

    def after(self, seconds: float):
        until = self.clock[0] + seconds
        while self.clock[0] < until:
            self.runner.tick()
            self.clock[0] += 2
        return self.keys[-1]


def test_the_node_is_stated_on_each_change_with_one_record_and_never_otherwise(tmp_path):
    host = Stated(tmp_path)
    first = host.after(60)
    assert first == NODE.model_copy(update={"start": StartStep(step=StartStepName.HANDOFF, failed=None), "wrong": ()})
    for stage in ("handoff", "storage", "prepare"):
        run_stage(stage, lambda: None, directory=tmp_path)
        host.after(4)
    assert [state.start.step.value for state in host.keys] == ["handoff", "storage", "prepare_player", "done"]
    assert host.records == [(HOST_NODE_RECORD, state) for state in host.keys]


def test_a_prepare_refused_for_room_is_a_failed_start_with_its_numbers_and_no_stopped_part(tmp_path):
    """Acceptance 2. Mutation probe: leave the stage units out of NOT_A_PART -> part_stopped."""
    for stage in ("handoff", "storage"):
        run_stage(stage, lambda: None, directory=tmp_path)

    def short():
        raise StorageShort(900, 400)
    with pytest.raises(StorageShort):
        run_stage("prepare", short, directory=tmp_path)
    host = Stated(tmp_path)
    host.units = (("photo-wall-node-prepare.service",), 0)
    stated = host.after(2)
    assert stated.start == REFUSED and stated.wrong == (NodeFault.START_FAILED,)
    # It stays so on this boot, whatever the records say later.
    write_stage(BootStageV2("prepare", "done", None, None, None), directory=tmp_path)
    host.units = ((), 0)
    assert host.after(2 * HOST_METRICS_EVERY) == stated


def test_a_stage_that_died_before_its_record_is_a_failed_start(tmp_path):
    for stage in ("handoff", "storage"):
        run_stage(stage, lambda: None, directory=tmp_path)
    write_stage(BootStageV2("prepare", "running", None, None, None), directory=tmp_path)
    host = Stated(tmp_path)
    assert host.after(2).wrong == ()
    host.units = (("photo-wall-node-prepare.service",), 0)
    stated = host.after(2 * HOST_METRICS_EVERY)
    assert stated.start == StartStep(step=StartStepName.PREPARE_PLAYER, failed=StartFailure(
        reason="unit_failed", needed_bytes=None, room_bytes=None))
    assert stated.wrong == (NodeFault.START_FAILED,)


def test_what_the_tick_reads_reaches_the_judge(tmp_path):
    """Each reading by the name the sampler gives it."""
    flag = lambda name: ((f"{name}_now", 1, "boolean", "firmware"),)  # noqa: E731
    for fault, read in {
            NodeFault.TOO_HOT: {"metrics": (("soc_temperature", 85.0, "celsius"),)},
            NodeFault.LOW_POWER: {"throttling": flag("under_voltage")},
            NodeFault.STORAGE_LOW: {"metrics": (("runtime_available", 5, "bytes"),)},
            NodeFault.CLOCK_NOT_SET: {"clock": "unsynchronised"}}.items():
        assert Stated(tmp_path, **read).after(2).wrong == (fault,)
    assert Stated(tmp_path, throttling=flag("soft_temperature_limit")).after(2).wrong == (NodeFault.TOO_HOT,)
    assert UPTIME[1] >= CLOCK_GRACE_S


@pytest.mark.parametrize("model, kind", [
    ("Raspberry Pi 5 Model B Rev 1.0\0", "Raspberry Pi 5"), ("Raspberry Pi Compute Module 5 Rev 1.0\0", "Raspberry Pi Compute Module 5"),
    ("Some board\0", "Some board"), ("x" * 80, "x" * 64), ("\0", None), (None, None)])
def test_the_hardware_says_its_kind(tmp_path, model, kind):
    (tmp_path / "device-tree").mkdir()
    if model is not None:
        (tmp_path / "device-tree/model").write_text(model)
    assert node_kind(tmp_path) == kind
