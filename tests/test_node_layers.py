"""The layers of a Node as Central reads them (decision 0038, central/fleet/node_layers.py): the one
reading rule over what the Node and its Player state, and whether the Node is reached. Pure.

Mutation probes: read `linked` alone as reached -> a Node Central has not read since its bus started
shows its earlier run's Running, fails; serve an offline Player's notes -> fails."""
from __future__ import annotations

import pytest

from central.fleet.node_bus_presence import BusLink, node_reach
from central.fleet.node_layers import node_layers
from contracts.layers import PlayerNote, PlayerWord
from contracts.node_player import PlayerState
from contracts.node_state import NodeState

BOOT = "11111111-2222-3333-4444-555555555555"
NODE = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT)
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


def test_an_online_node_and_its_player_read_as_they_stated():
    view = node_layers(link(), NODE, (7.0, RUNNING))
    assert view.model_dump(mode="json") == {
        "node": {"reach": "online", "version": "v1.2.3", "boot": BOOT},
        "player": {"state": "running", "notes": ["low_on_open_files"], "version": "1.2.3+g1", "since": 7.0}}


@pytest.mark.parametrize("bus", [link(reached=False), link(linked=False), link(hub="worker_stopped")])
def test_nothing_stated_is_shown_for_a_node_that_is_not_reached(bus):
    view = node_layers(bus, NODE, (7.0, RUNNING)).model_dump(mode="json")
    assert view["node"] == {"reach": node_reach(bus), "version": None, "boot": None}
    assert view["player"] == {"state": "cant_tell", "notes": [], "version": None, "since": None}


def test_an_online_node_whose_layers_state_nothing_reads_cant_tell():
    """An older release, or a statement that did not decode: online, and the rest is not known."""
    view = node_layers(link(), None, None).model_dump(mode="json")
    assert view["node"] == {"reach": "online", "version": None, "boot": None}
    assert view["player"]["state"] == "cant_tell" and view["player"]["since"] is None


@pytest.mark.parametrize("word", list(PlayerWord))
def test_each_stated_word_is_read_as_stated(word):
    run = RUNNING.run if word in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING) else None
    stated = PlayerState(state=word, boot=BOOT, run=run, version="1.2.3", notes=(), last_restart=None)
    assert node_layers(link(), NODE, (7.0, stated)).player.state is word
