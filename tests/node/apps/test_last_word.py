"""The broker unit's stop step (appliance/apps/last_word.py): the Player's last statement with its word
Can't tell. Pure rules and the launcher's argument; the rewrite on a real bus, revision included, is
tests/integration/test_node_bus_apps.py's, under PID1 tests/test_node_pid1.py's."""
from __future__ import annotations

import sys
import time

import pytest
from support.repo import REPO

from appliance.apps import broker_runner
from appliance.apps.last_word import LAST_WORD_SECONDS, cant_tell, write_last_word
from contracts.layers import PlayerNote, PlayerRestartStep, PlayerStopped, PlayerWord
from contracts.node_player import LastRestart, PlayerState, decode_player_state, encode_player_state

BOOT = "6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10"
RESTART = LastRestart(request_id="r1", step=PlayerRestartStep.STARTED, new_run=f"{BOOT}.2")


@pytest.mark.parametrize("stated", [
    PlayerState(state=PlayerWord.RUNNING, boot=BOOT, run=f"{BOOT}.2", version="0.60.0-1",
                notes=(PlayerNote.LOW_ON_OPEN_FILES,), last_restart=RESTART),
    PlayerState(state=PlayerWord.STOPPED, boot=BOOT, run=None, version="0.60.0-1", notes=(), last_restart=None,
                why_stopped=PlayerStopped.NOT_PREPARED, wrong_since="2026-10-12T22:00:00Z"),
])
def test_the_last_word_is_cant_tell_with_all_else_kept(stated):
    assert decode_player_state(cant_tell(encode_player_state(stated))) == PlayerState(
        state=PlayerWord.CANT_TELL, boot=stated.boot, run=stated.run, version=stated.version, notes=(),
        last_restart=stated.last_restart)


@pytest.mark.parametrize("raw", [b"", b"{}", b"not json", b'{"state":"running"}'])
def test_what_is_not_a_statement_is_left_alone(raw):
    assert cant_tell(raw) is None


def test_with_no_bus_nothing_is_written_and_the_stop_goes_on():
    began = time.monotonic()
    assert write_last_word(url="nats://127.0.0.1:9") is False
    assert time.monotonic() - began < LAST_WORD_SECONDS + 1


def test_the_units_stop_step_runs_the_launcher_with_the_last_word_alone(monkeypatch):
    """It needs no configuration (a crashed broker's may be unreadable) and starts no broker. The
    `-` keeps a failed step from failing the unit."""
    unit = (REPO / "appliance/systemd/photo-wall-app-broker.service").read_text().splitlines()
    start = next(line for line in unit if line.startswith("ExecStart="))
    assert f"ExecStopPost=-{start.removeprefix('ExecStart=')} --last-word" in unit
    written = []
    monkeypatch.setattr(broker_runner, "write_last_word", lambda: written.append("cant_tell"))
    monkeypatch.setattr(sys, "argv", ["app-broker", "--last-word"])
    broker_runner.main()
    assert written == ["cant_tell"]
