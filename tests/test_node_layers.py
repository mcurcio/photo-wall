"""The layers of a Node as Central reads them (decision 0038, central/fleet/node_layers.py): the one
reading rule over what the Node and its Player state, and whether the Node is reached. Pure.

Mutation probes: serve `why_stopped` or `start` of an offline Node, or read `node_wrong` with
`reached=True` -> an offline Node still says what was wrong with it, fails; read `linked` alone as reached -> a Node Central has not read since its bus started
shows its earlier run's Running, fails; read a linked Node not read yet as `offline` -> the moment after the hub comes
back reads Offline, fails; serve presence's change time as `last_heard` -> fails; serve an offline Player's notes -> fails; give
`no_picture` for a port with a picture on it -> fails."""
from __future__ import annotations

import pytest
from support.node_statements import (
    SINCE,
    black_port,
    display_state,
    frame_report,
    port_out,
    port_state,
)

from central.fleet.node_bus_presence import BusLink, node_reach
from central.fleet.node_layers import NodeLayersView, PortFrame, node_layers
from contracts.fault_order import FaultLayer
from contracts.layers import (
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortPicture,
    PortReason,
    StartStepName,
)
from contracts.node_output import PowerResult
from contracts.node_player import PlayerState
from contracts.node_state import NodeState, StartFailure, StartStep

BOOT = "11111111-2222-3333-4444-555555555555"
FAILED = StartStep(step=StartStepName.PREPARE_PLAYER,
                   failed=StartFailure(reason="player_preparer.no_room", needed_bytes=3 * 10**9, room_bytes=2 * 10**9))
NODE = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT, kind="Raspberry Pi 5", start=FAILED,
                 wrong=(NodeFault.TOO_HOT, NodeFault.START_FAILED))
SILENT = {"version": None, "boot": None, "kind": None, "start": None, "wrong": "cant_tell", "since": None,
          "offered_release": None}
HEARD = 4.5   # when Central recorded the Node's newest statement (its clock)
RUNNING = PlayerState(state=PlayerWord.RUNNING, boot=BOOT, run=f"{BOOT}.3", version="1.2.3+g1",
                      notes=(PlayerNote.LOW_ON_OPEN_FILES,), last_restart=None)


def link(*, linked: bool | None = True, reached: bool = True, hub: str = "reachable",
         last_heard: float | None = HEARD) -> BusLink:
    return BusLink(linked=linked, last_heard=last_heard, hub=hub, reached=reached, frames_read=reached)


def read(bus: BusLink, node: NodeState | None = NODE, player: PlayerState | None = None, *, ports=(), displays=(),
         frames=None, known=(), offered: str | None = None) -> NodeLayersView:
    """`node_layers` of statements Central recorded at 6 (the Node), 7 (the Player), 8 (a port) and 9 (a Display)."""
    return node_layers(bus, None if node is None else (6.0, node), None if player is None else (7.0, player),
                       {port.output_id: (8.0, port) for port in ports},
                       {display.output_id: (9.0, display) for display in displays}, frames or {}, known,
                       offered=offered)


@pytest.mark.parametrize(("bus", "reach"), [
    (link(), "online"),
    (link(reached=False), "cant_tell"),                # linked, its bus not read yet: the hub just came back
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


EARLIER = "2026-11-22T08:00:00Z"


def stopped(why: PlayerStopped | None, wrong_since: str | None = None) -> PlayerState:
    return PlayerState(state=PlayerWord.STOPPED, boot=BOOT, run=None, version="1.2.3", notes=(), last_restart=None,
                       why_stopped=why, wrong_since=wrong_since)


def test_an_online_node_and_its_player_read_as_they_stated():
    view = read(link(), NODE, RUNNING)
    assert view.model_dump(mode="json") == {
        "node": {"reach": "online", "version": "v1.2.3", "boot": BOOT, "kind": "Raspberry Pi 5",
                 "start": {"step": "prepare_player", "failed": {
                     "reason": "player_preparer.no_room", "needed_bytes": 3 * 10**9, "room_bytes": 2 * 10**9}},
                 "wrong": ["too_hot", "start_failed"], "since": 6.0, "last_heard": None, "offered_release": None},
        "player": {"state": "running", "why_stopped": None, "notes": ["low_on_open_files"], "version": "1.2.3+g1",
                   "since": 7.0},
        "ports": []}


@pytest.mark.parametrize("bus", [link(reached=False), link(linked=False), link(hub="worker_stopped")])
def test_nothing_stated_is_shown_for_a_node_that_is_not_reached(bus):
    for player in (RUNNING, stopped(PlayerStopped.NOT_PREPARED)):
        view = read(bus, NODE, player).model_dump(mode="json")
        assert view["node"] == {"reach": node_reach(bus), **SILENT,
                                "last_heard": HEARD if node_reach(bus) == "offline" else None}
        assert view["player"] == {"state": "cant_tell", "why_stopped": None, "notes": [], "version": None, "since": None}


def test_an_online_node_whose_layers_state_nothing_reads_cant_tell():
    """An older release, or a statement that did not decode: online, and the rest is not known."""
    view = read(link(), None).model_dump(mode="json")
    assert view["node"] == {"reach": "online", **SILENT, "last_heard": None}
    assert view["player"]["state"] == "cant_tell" and view["player"]["since"] is None


def test_the_release_central_offered_at_the_nodes_last_boot_is_served_beside_what_it_states():
    """An older release states no version: the one Central offered it at its last boot names it."""
    assert read(link(), None, offered="v0.50.1").node.offered_release == "v0.50.1"
    assert read(link(), NODE, offered="v1.2.3").node.model_dump(mode="json") | {"since": None} == {
        "reach": "online", "version": "v1.2.3", "boot": BOOT, "kind": "Raspberry Pi 5",
        "start": FAILED.model_dump(mode="json"), "wrong": ["too_hot", "start_failed"], "since": None,
        "last_heard": None, "offered_release": "v1.2.3"}


@pytest.mark.parametrize(("bus", "heard"), [
    (link(linked=False), HEARD),                         # the Node's newest statement, not when its leaf went
    (link(linked=False, reached=False), HEARD),          # kept while it stays Offline
    (link(linked=False, last_heard=None), None),         # it never said anything Central kept
    (link(reached=False), None),                         # linked and not read yet: Can't tell, nothing heard to say
    (link(), None),                                      # online: it is heard now
    (link(linked=False, hub="unreachable"), None),       # Central's own side is down
])
def test_last_heard_is_centrals_time_of_the_nodes_newest_statement_while_it_is_offline(bus, heard):
    assert read(bus, NODE).node.last_heard == heard


@pytest.mark.parametrize("word", list(PlayerWord))
def test_each_stated_word_is_read_as_stated(word):
    run = RUNNING.run if word in (PlayerWord.RUNNING, PlayerWord.NOT_RESPONDING) else None
    stated = PlayerState(state=word, boot=BOOT, run=run, version="1.2.3", notes=(), last_restart=None)
    assert read(link(), NODE, stated).player.state is word


def test_a_healthy_node_states_no_fault_and_one_that_cannot_judge_itself_reads_cant_tell():
    healthy = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT, wrong=())
    unsure = NodeState(serial="c0ffee02", version="v1.2.3", boot=BOOT)
    assert read(link(), healthy).node.wrong == ()
    assert read(link(), unsure).node.wrong == "cant_tell"


@pytest.mark.parametrize("why", [*PlayerStopped, None])
def test_a_stopped_player_reads_why_as_stated(why):
    view = read(link(), NODE, stopped(why)).player
    assert (view.state, view.why_stopped) == (PlayerWord.STOPPED, why)


PORT, OTHER = "HDMI-A-1", "HDMI-A-2"


def test_each_port_and_its_display_read_as_they_stated():
    hung = port_state(picture_size=(2560, 1440))
    view = read(link(), NODE, RUNNING, ports=(hung, port_out(OTHER)), frames={PORT: PortFrame("hall", "Hall", True, None)},
                displays=(display_state(last_power_change=PowerResult.CONFIRMED, drops_signal_when_off=True),), known=(OTHER,))
    first, second = view.model_dump(mode="json")["ports"]
    assert first == {
        "output_id": PORT, "state": "connected", "picture_size": [2560, 1440], "no_picture": None, "meant_off": True,
        "since": 8.0,
        "display": {"state": "on", "last_answered": SINCE, "drops_signal_when_off": True, "last_power_change": "confirmed",
                    "identity": {"maker": "XYM", "product": 5475, "name": "MNN", "serial": "42"}, "since": 9.0}}
    # Nothing on it: no reason is given, its connection is the reason; its Display states nothing.
    assert second == {
        "output_id": OTHER, "state": "disconnected", "picture_size": None, "no_picture": None, "meant_off": False,
        "since": 8.0,
        "display": {"state": "cant_tell", "last_answered": None, "drops_signal_when_off": False, "last_power_change": None,
                    "identity": None, "since": None}}


@pytest.mark.parametrize("bus", [link(linked=False), link(reached=False), link(hub="unreachable")])
def test_a_node_not_reached_lists_the_ports_central_knows_and_says_nothing_of_them(bus):
    """Which Frame Central placed there and which display it was are Central's own: they stay."""
    [port] = read(bus, NODE, RUNNING, ports=(black_port(),), displays=(display_state(word=DisplayWord.OFF, drops_signal_when_off=True),),
                  frames={PORT: PortFrame("hall", "Hall", True, None)}, known=(PORT,)).ports
    assert port.model_dump(mode="json") == {
        "output_id": PORT, "state": "cant_tell", "picture_size": None, "no_picture": None, "meant_off": True, "since": None,
        "display": {"state": "cant_tell", "last_answered": None, "drops_signal_when_off": False, "last_power_change": None,
                    "identity": {"maker": "XYM", "product": 5475, "name": "MNN", "serial": "42"}, "since": None}}


def test_an_older_release_that_states_no_port_still_lists_them():
    ports = read(link(), None, known=(OTHER, PORT)).ports
    assert [(port.output_id, port.state, port.display.state) for port in ports] == [
        (PORT, "cant_tell", "cant_tell"), (OTHER, "cant_tell", "cant_tell")]


@pytest.mark.parametrize(("player", "port", "not_drawn", "says"), [
    (RUNNING, port_state(), None, None),
    (RUNNING, port_out(), None, None),
    # The last picture still stands on it: the Player's own word says the rest.
    (stopped(PlayerStopped.ENDED), port_state(), None, None),
    # Its black ground stands, so the port says drawn; the Player says the Frame's photo is not there.
    (RUNNING, port_state(picture_due_since=SINCE), PlayerReason.PHOTO_NOT_ARRIVED, (FaultLayer.FRAME, PlayerReason.PHOTO_NOT_ARRIVED, True)),
    (stopped(PlayerStopped.ENDED), port_state(), PlayerReason.PHOTO_NOT_ARRIVED, None),     # a run that ended says no more
    (RUNNING, black_port(picture=PortPicture.CANT_TELL, nothing_since=None), None, None),
    (RUNNING, black_port(why_nothing=PortReason.OFF_ON_PURPOSE, picture_due_since=None, nothing_since=None), None,
     (FaultLayer.PORT, PortReason.OFF_ON_PURPOSE, False)),
    (RUNNING, black_port(why_nothing=PortReason.NO_PLAYER, picture_due_since=None, nothing_since=None), None,
     (FaultLayer.PORT, PortReason.NO_PLAYER, False)),                # said at once, and not yet on the wall
    (RUNNING, black_port(why_nothing=PortReason.NO_FRAME_PLACED), None, (FaultLayer.PORT, PortReason.NO_FRAME_PLACED, True)),
    (stopped(PlayerStopped.ENDED), black_port(why_nothing=PortReason.NO_PLAYER), None,
     (FaultLayer.PLAYER, PlayerWord.STOPPED, True)),                 # the Player before the port
    # It never had software to start: its own word comes first, and the wall names the port's reason.
    (stopped(PlayerStopped.NOT_PREPARED), black_port(why_nothing=PortReason.NO_PLAYER), None,
     (FaultLayer.PLAYER, PlayerWord.STOPPED, False)),
    (RUNNING, black_port(), PlayerReason.NO_PLAN, (FaultLayer.FRAME, PlayerReason.NO_PLAN, True)),
    (RUNNING, black_port(), None, (FaultLayer.PORT, None, True)),    # nobody on the Node says why
    (None, black_port(), PlayerReason.NO_PLAN, (FaultLayer.PORT, None, True)),
    (RUNNING, black_port(picture_due_since=None, nothing_since=None), None, None),
])
def test_a_connected_port_that_draws_nothing_says_why_once_in_the_order_of_fault(player, port, not_drawn, says):
    frame = PortFrame("hall", "Hall", False, frame_report("hall", showing=False, not_drawn=not_drawn))
    [view] = read(link(), NODE, player, ports=(port,), frames={PORT: frame}).ports
    found = view.no_picture
    assert (None if found is None else (found.layer, found.reason, found.overdue)) == says


@pytest.mark.parametrize(("player", "port", "reason", "since"), [
    (stopped(PlayerStopped.ENDED, wrong_since=EARLIER), black_port(), None, EARLIER),     # the Player's own time
    (stopped(PlayerStopped.ENDED), black_port(), None, None),                             # its statement gives none
    (RUNNING, black_port(), None, SINCE),                                                 # the port's
    (RUNNING, black_port(nothing_since=None, picture_due_since=None, why_nothing=PortReason.NO_PLAYER), None, None),
    (RUNNING, black_port(), PlayerReason.NO_PLAN, SINCE),                                 # the later of the two that count
])
def test_why_a_port_has_no_picture_says_since_when_by_the_nodes_own_clock(player, port, reason, since):
    """What the page that Find the cause opens says beside it; the time the card shows, never Central's."""
    frame = PortFrame("hall", "Hall", False, frame_report("hall", showing=False, not_drawn=reason))
    [view] = read(link(), NODE, player, ports=(port,), frames={PORT: frame}).ports
    assert view.no_picture.since == since
