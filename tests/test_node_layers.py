"""The layers of a Node as Central reads them (decision 0038, central/fleet/node_layers.py): the one
reading rule over what the Node and its Player state, and whether the Node is reached. Pure.

Mutation probes: serve `why_stopped` or `start` of an offline Node, or read `node_wrong` with
`reached=True` -> an offline Node still says what was wrong with it, fails; read `linked` alone as reached -> a Node Central has not read since its bus started
shows its earlier run's Running, fails; serve an offline Player's notes -> fails."""
from __future__ import annotations

import pytest

from central.fleet.node_bus_presence import BusLink, node_reach
from central.fleet.node_layers import node_layers
from contracts.layers import NodeFault, PlayerNote, PlayerStopped, PlayerWord, StartStepName
from contracts.node_player import PlayerState
from contracts.node_state import NodeState, StartFailure, StartStep

BOOT = "11111111-2222-3333-4444-555555555555"
FAILED = StartStep(step=StartStepName.PREPARE_PLAYER,
                   failed=StartFailure(reason="player_preparer.no_room", needed_bytes=3 * 10**9, room_bytes=2 * 10**9))
NODE = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT, kind="Raspberry Pi 5", start=FAILED,
                 wrong=(NodeFault.TOO_HOT, NodeFault.START_FAILED))
SILENT = {"version": None, "boot": None, "kind": None, "start": None, "wrong": "cant_tell"}
RUNNING = PlayerState(state=PlayerWord.RUNNING, boot=BOOT, run=f"{BOOT}.3", version="1.2.3+g1",
                      notes=(PlayerNote.LOW_ON_OPEN_FILES,), last_restart=None)


def link(*, linked: bool | None = True, reached: bool = True, hub: str = "reachable") -> BusLink:
    return BusLink(linked=linked, changed_at=5.0, hub=hub, reached=reached)


@pytest.mark.parametrize(("bus", "reach"), [
    (link(), "online"),
    (link(reached=False), "offline"),                  # linked, its bus not read since it started
    (link(linked=False), "offline"),
    (link(linked=False, reached=False), "offline"),
    (link(linked=None, reached=False), "cant_tell"),   # the hub never looked
    (link(hub="unreachable"), "cant_tell"),            # Central's own side is down: never Offline
    (link(hub="worker_stopped"), "cant_tell"),
    (link(hub="no_hub"), "cant_tell"),
    (link(linked=False, hub="worker_stopped"), "cant_tell"),
])
def test_a_node_is_online_only_when_linked_and_read_since_its_bus_started(bus, reach):
    assert node_reach(bus) == reach


def stopped(why: PlayerStopped | None) -> PlayerState:
    return PlayerState(state=PlayerWord.STOPPED, boot=BOOT, run=None, version="1.2.3", notes=(), last_restart=None,
                       why_stopped=why)


def test_an_online_node_and_its_player_read_as_they_stated():
    view = node_layers(link(), NODE, (7.0, RUNNING))
    assert view.model_dump(mode="json") == {
        "node": {"reach": "online", "version": "v1.2.3", "boot": BOOT, "kind": "Raspberry Pi 5",
                 "start": {"step": "prepare_player", "failed": {
                     "reason": "player_preparer.no_room", "needed_bytes": 3 * 10**9, "room_bytes": 2 * 10**9}},
                 "wrong": ["too_hot", "start_failed"]},
        "player": {"state": "running", "why_stopped": None, "notes": ["low_on_open_files"], "version": "1.2.3+g1",
                   "since": 7.0}}


@pytest.mark.parametrize("bus", [link(reached=False), link(linked=False), link(hub="worker_stopped")])
def test_nothing_stated_is_shown_for_a_node_that_is_not_reached(bus):
    for player in (RUNNING, stopped(PlayerStopped.NOT_PREPARED)):
        view = node_layers(bus, NODE, (7.0, player)).model_dump(mode="json")
        assert view["node"] == {"reach": node_reach(bus), **SILENT}
        assert view["player"] == {"state": "cant_tell", "why_stopped": None, "notes": [], "version": None, "since": None}


def test_an_online_node_whose_layers_state_nothing_reads_cant_tell():
    """An older release, or a statement that did not decode: online, and the rest is not known."""
    view = node_layers(link(), None, None).model_dump(mode="json")
    assert view["node"] == {"reach": "online", **SILENT}
    assert view["player"]["state"] == "cant_tell" and view["player"]["since"] is None


@pytest.mark.parametrize("word", list(PlayerWord))
def test_each_stated_word_is_read_as_stated(word):
    run = RUNNING.run if word in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING) else None
    stated = PlayerState(state=word, boot=BOOT, run=run, version="1.2.3", notes=(), last_restart=None)
    assert node_layers(link(), NODE, (7.0, stated)).player.state is word


def test_a_healthy_node_states_no_fault_and_one_that_cannot_judge_itself_reads_cant_tell():
    healthy = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT, wrong=())
    unsure = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT)
    assert node_layers(link(), healthy, None).node.wrong == ()
    assert node_layers(link(), unsure, None).node.wrong == "cant_tell"


@pytest.mark.parametrize("why", [*PlayerStopped, None])
def test_a_stopped_player_reads_why_as_stated(why):
    view = node_layers(link(), NODE, (7.0, stopped(why))).player
    assert (view.state, view.why_stopped) == (PlayerWord.STOPPED, why)
