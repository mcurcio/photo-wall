"""How far this start of the Node got (appliance/kernel/node_start.py, decision 0038), from the stage records
and PID1's failed units. The reader of the units over systemctl is test_node_boot_stage.py's."""
from __future__ import annotations

import pytest
from support.repo import REPO

from appliance.kernel.node_start import STAGE_UNITS, NodeStart, StartReached, start_step
from contracts.layers import StartStepName
from contracts.node_host_facts import BOOT_STAGES, BootReportV2, BootStageV2


def stage(name: str, state: str = "done", fault=None, required=None, room=None) -> BootStageV2:
    return BootStageV2(name, state, fault, required, room)


HANDOFF, STORAGE, PREPARE = stage("handoff"), stage("storage"), stage("prepare")
S = StartStepName


@pytest.mark.parametrize("stages, units, said", [
    ((), (), StartReached(S.HANDOFF)),
    ((stage("handoff", "running"),), (), StartReached(S.HANDOFF)),
    ((stage("handoff", "failed", "node_measured_base_abi_mismatch"),), (), StartReached(S.HANDOFF, "node_measured_base_abi_mismatch")),
    ((HANDOFF,), (), StartReached(S.STORAGE)),
    ((HANDOFF, stage("storage", "refused", "node_memory_class", 5, 3)), (), StartReached(S.STORAGE, "node_memory_class", 5, 3)),
    ((HANDOFF, STORAGE, stage("prepare", "running")), (), StartReached(S.PREPARE_PLAYER)),
    ((HANDOFF, STORAGE, stage("prepare", "running")), None, StartReached(S.PREPARE_PLAYER)),
    ((HANDOFF, STORAGE, stage("prepare", "running")), ("photo-wall-bus.service",), StartReached(S.PREPARE_PLAYER)),
    ((HANDOFF, STORAGE, stage("prepare", "running")), (STAGE_UNITS["prepare"],), StartReached(S.PREPARE_PLAYER, "unit_failed")),
    ((HANDOFF, STORAGE), (STAGE_UNITS["prepare"],), StartReached(S.PREPARE_PLAYER, "unit_failed")),
    ((HANDOFF, STORAGE, stage("prepare", "failed", "os:ENOSPC")), (STAGE_UNITS["prepare"],), StartReached(S.PREPARE_PLAYER, "os:ENOSPC")),
    ((HANDOFF, STORAGE, PREPARE), (), StartReached(S.DONE)),
    ((HANDOFF, STORAGE, PREPARE), ("photo-wall-bus.service",), StartReached(S.DONE)),
])
def test_the_start_is_in_the_first_stage_not_done(stages, units, said):
    """Mutation probe: ignore the failed units -> a stage killed before its record reads in progress for ever."""
    assert start_step(BootReportV2(stages, units, None if units is None else 0)) == said


def test_with_no_report_nothing_is_known():
    assert start_step(None) is None


def test_each_stage_has_its_unit():
    assert tuple(STAGE_UNITS) == BOOT_STAGES
    for name, unit in STAGE_UNITS.items():
        assert f"node-bootstrap {name}\n" in (REPO / "appliance/systemd" / unit).read_text()


def test_the_units_are_read_at_most_once_per_interval_and_an_unreadable_list_keeps_the_last(tmp_path):
    clock, reads, answers = [0.0], [], [ValueError("failed_units_unreadable"), (("photo-wall-bus.service",), 0),
                                        ValueError("failed_units_unreadable")]

    def units():
        reads.append(clock[0])
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    start = NodeStart(units_every_s=5, directory=tmp_path, units=units, monotonic=lambda: clock[0])
    said = []
    for now in (0.0, 4.9, 5.0, 9.0, 10.0):
        clock[0] = now
        said.append(start.failed_units())
    failed = (("photo-wall-bus.service",), 0)
    assert said == [None, None, failed, failed, failed] and reads == [0.0, 5.0, 10.0]
