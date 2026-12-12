"""The layers' words, the one reading rule and the Player's and Node's statements (decision 0038)."""
from __future__ import annotations

import ast
import itertools
import json
import sys
from pathlib import Path

import pytest

from contracts import layers, node_player, node_state
from contracts.layers import (
    CANT_TELL,
    DisplayWord,
    NodeFault,
    NodeRebootOutcome,
    PlayerNote,
    PlayerRestartOutcome,
    PlayerRestartStep,
    PlayerStopped,
    PlayerWord,
    PortConnection,
    PortPicture,
    PortReason,
    StartStepName,
    cable_word,
    frame_showing,
    layer_word,
    node_wrong,
)
from contracts.node_player import LastRestart, PlayerRestart, PlayerRestartAnswer, PlayerState
from contracts.node_state import NodeReboot, NodeRebootAnswer, NodeState, StartFailure, StartStep

BOOT = "0b9f3f4e-6f0e-4a53-9a0d-2c7f5f0e9b11"
RUN = f"{BOOT}.{10**19 - 1}"          # the longest a run's name gets
WORDS = (PlayerWord, PortConnection, PortPicture, DisplayWord)   # every layer's vocabulary: a new layer is added here


@pytest.mark.parametrize("words", WORDS)
def test_a_node_not_reached_or_a_layer_not_written_reads_cant_tell(words) -> None:
    for word in words:
        assert layer_word(words, word, reached=False) is words(CANT_TELL)
        assert layer_word(words, word, reached=True) is word
    assert layer_word(words, None, reached=True) is words(CANT_TELL)
    assert layer_word(words, None, reached=False) is words(CANT_TELL)


def test_a_node_not_reached_or_that_states_nothing_wrong_reads_cant_tell() -> None:
    for stated in ((), (NodeFault.TOO_HOT,), CANT_TELL):
        assert node_wrong(stated, reached=True) == stated
        assert node_wrong(stated, reached=False) == CANT_TELL
    assert node_wrong(None, reached=True) == CANT_TELL


def test_a_port_is_out_unless_its_display_is_meant_off_and_drops_its_signal() -> None:
    """Mutation probes: ignore either condition."""
    for stated in (*PortConnection, None):
        for meant_off, drops in itertools.product((True, False), repeat=2):
            hidden = stated is PortConnection.DISCONNECTED and meant_off and drops
            assert cable_word(stated, meant_off=meant_off, drops_signal_when_off=drops) is (
                PortConnection.CANT_TELL if hidden else stated)


def test_a_frame_shows_only_by_a_running_players_report_on_a_port_nobody_says_is_out() -> None:
    """Nor on one that states it is off on purpose. Mutation probes: True beside a stopped Player; a port
    that can't tell read as disconnected; the report standing on a port off on purpose."""
    for reported, player, port, why in itertools.product((True, False, None), (*PlayerWord, None), (*PortConnection, None),
                                                         (*PortReason, None)):
        found = frame_showing(reported, player=player, port=port, why_nothing=why)
        if port is PortConnection.DISCONNECTED or why is PortReason.OFF_ON_PURPOSE or player in (
                PlayerWord.STARTING_UP, PlayerWord.NOT_RESPONDING, PlayerWord.STOPPED):
            assert found is False
        elif player is PlayerWord.RUNNING:
            assert found is reported
        else:
            assert found is None


def test_the_words_need_only_the_stdlib() -> None:
    """The health judge and the kernel's readers import them without pydantic."""
    tree = ast.parse(Path(layers.__file__).read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert {name.split(".")[0] for name in imported if name} <= set(sys.stdlib_module_names)


def player(**changes) -> dict[str, object]:
    return {"state": PlayerWord.RUNNING, "boot": BOOT, "run": RUN, "version": "1.0", "notes": (),
            "last_restart": None, **changes}


@pytest.mark.parametrize("word", PlayerWord)
def test_a_word_names_a_run_exactly_when_it_is_about_one(word) -> None:
    with_run = word is not PlayerWord.STOPPED
    without = word not in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING)
    for run, allowed in ((RUN, with_run), (None, without)):
        if allowed:
            state = PlayerState(**player(state=word, run=run))
            assert node_player.decode_player_state(node_player.encode_player_state(state)) == state
        else:
            with pytest.raises(ValueError, match="player_state_run"):
                PlayerState(**player(state=word, run=run))


def test_wrong_since_is_said_of_a_fault_alone() -> None:
    at = "2026-12-10T21:04:00Z"
    for changes in ({"state": PlayerWord.STOPPED, "run": None}, {"state": PlayerWord.NOT_RESPONDING},
                    {"notes": (PlayerNote.OUT_OF_OPEN_FILES,)}):
        state = PlayerState(**player(wrong_since=at, **changes))
        assert node_player.decode_player_state(node_player.encode_player_state(state)) == state
    for changes in ({}, {"notes": (PlayerNote.LOW_ON_OPEN_FILES,)}, {"state": PlayerWord.STARTING_UP},
                    {"state": PlayerWord.CANT_TELL}):
        with pytest.raises(ValueError, match="player_state_wrong_since"):
            PlayerState(**player(wrong_since=at, **changes))


def test_notes_are_the_runs_and_have_one_order() -> None:
    for count in range(len(PlayerNote) + 1):
        for notes in itertools.combinations(PlayerNote, count):
            assert PlayerState(**player(notes=notes)).notes == notes
    for notes, run, word in (((PlayerNote.CANNOT_DRAW, PlayerNote.LOW_ON_OPEN_FILES), RUN, PlayerWord.RUNNING),
                             ((PlayerNote.CANNOT_DRAW,) * 2, RUN, PlayerWord.RUNNING),
                             ((PlayerNote.CANNOT_DRAW,), None, PlayerWord.STOPPED)):
        with pytest.raises(ValueError, match="player_state_notes"):
            PlayerState(**player(notes=notes, run=run, state=word))


@pytest.mark.parametrize("word", PlayerWord)
def test_only_a_stopped_player_says_why(word) -> None:
    run = RUN if word in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING) else None
    for why in PlayerStopped:
        if word is PlayerWord.STOPPED:
            assert PlayerState(**player(state=word, run=run, why_stopped=why)).why_stopped is why
        else:
            with pytest.raises(ValueError, match="player_state_why_stopped"):
                PlayerState(**player(state=word, run=run, why_stopped=why))


@pytest.mark.parametrize("step", PlayerRestartStep)
def test_only_a_started_restart_names_a_run(step) -> None:
    started = step is PlayerRestartStep.STARTED
    LastRestart(request_id="r1", step=step, new_run=RUN if started else None)
    with pytest.raises(ValueError, match="last_restart_run"):
        LastRestart(request_id="r1", step=step, new_run=None if started else RUN)


def test_the_largest_statements_and_asks_fit_their_caps() -> None:
    restart = LastRestart(request_id="r" * 64, step=PlayerRestartStep.STARTED, new_run=RUN)
    node_player.encode_player_state(PlayerState(**player(
        state=PlayerWord.NOT_RESPONDING, version="v" * 128, notes=tuple(PlayerNote), last_restart=restart)))
    node_player.encode_player_restart(PlayerRestart(request_id="r" * 64, boot=BOOT, run=RUN))
    failed = StartFailure(reason="r" * 64, needed_bytes=2**63 - 1, room_bytes=2**63 - 1)
    node_state.encode_node_state(NodeState(
        serial="s" * 128, version="v" * 128, boot=BOOT, kind="k" * 64, wrong=tuple(NodeFault),
        start=StartStep(step=StartStepName.PREPARE_PLAYER, failed=failed)))
    node_state.encode_node_reboot(NodeReboot(request_id="r" * 64, boot=BOOT, reason="y" * 128))


@pytest.mark.parametrize("outcome", PlayerRestartOutcome)
def test_asks_and_answers_round_trip(outcome) -> None:
    for run in (RUN, None):
        ask = PlayerRestart(request_id="r1", boot=BOOT, run=run)
        assert node_player.decode_player_restart(node_player.encode_player_restart(ask)) == ask
    answer = PlayerRestartAnswer(outcome=outcome)
    assert node_player.decode_player_restart_answer(node_player.encode_player_restart_answer(answer)) == answer


def node(**changes) -> NodeState:
    return NodeState(**{"serial": "75628d0c", "version": "v0.51.0", "boot": BOOT, **changes})


def test_the_node_s_statement_round_trips() -> None:
    """One that says no more than who it is reads Can't tell."""
    failed = StartStep(step=StartStepName.PREPARE_PLAYER,
                       failed=StartFailure(reason="os:ECONNREFUSED", needed_bytes=None, room_bytes=None))
    assert node().wrong == CANT_TELL
    for state in (node(), node(kind="Raspberry Pi 5", start=StartStep(step=StartStepName.DONE, failed=None), wrong=()),
                  node(start=failed, wrong=(NodeFault.START_FAILED, NodeFault.PART_STOPPED)),
                  node(start=failed, wrong=CANT_TELL)):
        assert node_state.decode_node_state(node_state.encode_node_state(state)) == state


def test_the_node_s_faults_have_one_order_and_agree_with_its_start() -> None:
    start = StartStep(step=StartStepName.STORAGE, failed=StartFailure(reason="x", needed_bytes=None, room_bytes=None))
    for wrong in ((NodeFault.LOW_POWER, NodeFault.TOO_HOT), (NodeFault.TOO_HOT,) * 2):
        with pytest.raises(ValueError, match="node_state_wrong"):
            node(wrong=wrong)
    for changes in ({"wrong": (NodeFault.START_FAILED,)}, {"start": start, "wrong": ()}):
        with pytest.raises(ValueError, match="node_state_start"):
            node(**changes)
    with pytest.raises(ValueError, match="start_step_failed"):
        StartStep(step=StartStepName.DONE, failed=start.failed)
    with pytest.raises(ValueError, match="start_failure_bytes"):
        StartFailure(reason="x", needed_bytes=1, room_bytes=None)


@pytest.mark.parametrize("outcome", NodeRebootOutcome)
def test_a_reboot_s_ask_and_answer_round_trip(outcome) -> None:
    ask = NodeReboot(request_id="r1", boot=BOOT, reason="install:v0.51.0")
    assert node_state.decode_node_reboot(node_state.encode_node_reboot(ask)) == ask
    answer = NodeRebootAnswer(outcome=outcome)
    assert node_state.decode_node_reboot_answer(node_state.encode_node_reboot_answer(answer)) == answer
    with pytest.raises(ValueError, match="^node_reboot$"):     # the ask of a Central before decision 0038's
        node_state.decode_node_reboot(b'{"reason":"install:v0.50.0"}')


@pytest.mark.parametrize("change", [{"boot": "boot-1"}, {"run": BOOT}, {"run": f"{BOOT}.0"}, {"state": "showing"},
                                    {"extra": 1}, {"version": ""}, {"notes": ["too_hot"]}])
def test_a_statement_outside_the_contract_is_refused(change) -> None:
    raw = json.dumps({"state": "running", "boot": BOOT, "run": RUN, "version": "1.0", "notes": [],
                      "last_restart": None, **change}).encode()
    with pytest.raises(ValueError, match="^player_state$"):
        node_player.decode_player_state(raw)
