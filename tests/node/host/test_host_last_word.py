"""HostCore's unit's stop step (appliance/host/last_word.py, decision 0038): the Node's last statement with
what is wrong with it Can't tell. The rewrite on a real bus is tests/integration/test_node_bus_host.py's."""
from __future__ import annotations

import sys

import pytest
from support.repo import REPO

from appliance.host import host_runner
from appliance.host.last_word import cant_tell
from contracts.layers import CANT_TELL, NodeFault, StartStepName
from contracts.node_state import (
    NodeState,
    StartFailure,
    StartStep,
    decode_node_state,
    encode_node_state,
)

NODE = NodeState(serial="serial-h", version="v2.1.0", boot="6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10", kind="Raspberry Pi 5",
                 start=StartStep(step=StartStepName.PREPARE_PLAYER, failed=StartFailure(
                     reason="node_storage_capacity", needed_bytes=900, room_bytes=400)),
                 wrong=(NodeFault.TOO_HOT, NodeFault.START_FAILED))


def test_the_last_word_is_cant_tell_with_all_else_kept():
    """Mutation probes: keep `wrong`; drop `start`."""
    said = decode_node_state(cant_tell(encode_node_state(NODE)))
    assert said.wrong == CANT_TELL and said.model_copy(update={"wrong": NODE.wrong}) == NODE


@pytest.mark.parametrize("raw", [b"", b"{}", b"not json"])
def test_what_is_not_a_statement_is_left_alone(raw):
    assert cant_tell(raw) is None


def test_the_units_stop_step_runs_the_launcher_with_the_last_word_alone(monkeypatch):
    """It needs no configuration and starts no session. The `-` keeps a failed step from failing the unit."""
    unit = (REPO / "appliance/systemd/photo-wall-host-core.service").read_text().splitlines()
    start = next(line for line in unit if line.startswith("ExecStart="))
    assert f"ExecStopPost=-{start.removeprefix('ExecStart=')} --last-word" in unit
    written = []
    monkeypatch.setattr(host_runner, "write_last_word", lambda: written.append("cant_tell"))
    monkeypatch.setattr(sys, "argv", ["host-core", "--last-word"])
    host_runner.main()
    assert written == ["cant_tell"]
