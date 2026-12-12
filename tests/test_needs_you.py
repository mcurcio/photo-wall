"""Who needs a person on Hardware (decision 0038 step 6, central/fleet/needs_you.py), pure: one test row per
row of the UX page's two columns, counted and not counted, over the layers as central/fleet/node_layers.py
reads them.

Mutation probes: `request_under_way` hides a fault, or Not responding -> the under-way rows fail; count a
port with no Frame -> the spare's rows fail; ignore `meant_off` -> the night rows fail; count entries in
`needs_you_count` -> one hot Node whose cable is out is 2; count `cant_tell` -> the not-known rows fail.
"""
from __future__ import annotations

import pytest
from support.node_statements import display_state, node_state, player_state, port_out, port_state

from central.fleet.central_layer import (
    CentralFaultCode,
    CentralFaultView,
    CentralLayerView,
    CentralWord,
)
from central.fleet.needs_you import (
    NODE_SEVERITY,
    NOTE_SEVERITY,
    NeedSeverity,
    needs_you,
    needs_you_count,
)
from central.fleet.node_bus_presence import BusLink
from central.fleet.node_layers import PortFrame, node_layers
from contracts.layers import (
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerStopped,
    PlayerWord,
    StartStepName,
)
from contracts.node_state import StartFailure, StartStep

HDMI_1, HDMI_2 = "HDMI-A-1", "HDMI-A-2"
ALARM, NOTICE = "alarm", "notice"
WELL = node_state("c0ffee02")
RUNNING = player_state()
STOPPED = player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)


def needs(node=WELL, player=RUNNING, port=None, display=None, *, linked: bool | None = True, hub="reachable",
          feeds: bool = True, off: bool = False, under_way: bool = False) -> list[tuple]:
    """What a person is needed for at a Node whose HDMI 1 feeds a Frame (a spare's: `feeds` False), its
    Display meant to be off when `off`: (layer, port, word, severity) each."""
    port, display = port or port_state(), display or display_state()
    frames = {HDMI_1: PortFrame("hall", "Hall", off, None)} if feeds else {}
    layers = node_layers(BusLink(linked=linked, last_heard=5.0, hub=hub, reached=bool(linked)),
                         None if node is None else (6.0, node), None if player is None else (7.0, player),
                         {} if node is None else {HDMI_1: (8.0, port)}, {} if node is None else {HDMI_1: (9.0, display)},
                         frames, (HDMI_1, HDMI_2), offered=None)
    return [(need["layer"], need.get("output_id"), need["word"], need["severity"]) for need in (
        each.model_dump(mode="json") for each in needs_you(layers, frames, request_under_way=under_way))]


def hurt(*faults: NodeFault):
    failed = (StartStep(step=StartStepName.STORAGE, failed=StartFailure(reason="storage", needed_bytes=None, room_bytes=None))
              if NodeFault.START_FAILED in faults else None)
    return node_state("c0ffee02", wrong=faults, start=failed)


# Counted: each fault once with its severity; the Node's and the Player's a spare's too.
NODE_FAULTS = {"too_hot": ALARM, "low_power": NOTICE, "storage_low": NOTICE, "clock_not_set": NOTICE,
               "start_failed": ALARM, "part_stopped": ALARM}
PLAYER_NOTES = {"low_on_open_files": NOTICE, "out_of_open_files": ALARM, "no_graphics_processor": NOTICE,
                "cannot_draw": ALARM}


def test_every_fault_and_note_has_its_severity():
    assert NODE_SEVERITY == NODE_FAULTS and set(NODE_FAULTS) == set(NodeFault)
    assert NOTE_SEVERITY == PLAYER_NOTES and set(PLAYER_NOTES) == set(PlayerNote)


@pytest.mark.parametrize("feeds", [True, False])
@pytest.mark.parametrize("under_way", [True, False])
def test_what_is_wrong_with_the_node_or_its_player_counts_a_spares_too_and_whatever_is_asked_of_it(feeds, under_way):
    where = {"feeds": feeds, "under_way": under_way}
    for fault, severity in NODE_FAULTS.items():
        assert needs(hurt(NodeFault(fault)), **where) == [("node", None, fault, severity)]
    for note, severity in PLAYER_NOTES.items():
        assert needs(player=player_state(notes=(PlayerNote(note),)), **where) == [("player", None, note, severity)]
    assert needs(player=player_state(PlayerWord.NOT_RESPONDING), **where) == [("player", None, "not_responding", ALARM)]


@pytest.mark.parametrize(("found", "expected"), [
    ({"linked": False}, [("node", None, "offline", ALARM)]),
    ({"player": STOPPED}, [("player", None, "stopped", ALARM)]),
    ({"player": STOPPED, "feeds": False}, [("player", None, "stopped", ALARM)]),
    ({"port": port_out(), "display": display_state(word=DisplayWord.CANT_TELL)}, [("port", HDMI_1, "disconnected", ALARM)]),
    ({"display": display_state(word=DisplayWord.OFF)}, [("display", HDMI_1, "off", ALARM)]),
    ({"display": display_state(word=DisplayWord.ANOTHER_INPUT)}, [("display", HDMI_1, "another_input", ALARM)]),
    ({"display": display_state(word=DisplayWord.NOT_RESPONDING)}, [("display", HDMI_1, "not_responding", ALARM)]),
    # Meant to be off: a display that does not answer may be on, and one out that never did so is unplugged.
    ({"display": display_state(word=DisplayWord.NOT_RESPONDING), "off": True}, [("display", HDMI_1, "not_responding", ALARM)]),
    ({"port": port_out(), "display": display_state(word=DisplayWord.CANT_TELL), "off": True},
     [("port", HDMI_1, "disconnected", ALARM)]),
])
def test_what_is_counted(found, expected):
    assert needs(**found) == expected


@pytest.mark.parametrize("found", [
    {},
    {"node": node_state("c0ffee02", start=None)},                        # starting
    {"player": player_state(PlayerWord.STARTING_UP)},
    {"linked": False, "feeds": False},                                   # nobody misses a spare
    {"linked": False, "under_way": True},                                # it ends by itself, or reads late
    {"player": STOPPED, "under_way": True},
    {"linked": None},                                                    # nothing that is not known
    {"hub": "unreachable"},
    {"hub": "worker_stopped"},
    {"node": node_state("c0ffee02", wrong="cant_tell")},
    {"player": player_state(PlayerWord.CANT_TELL)},
    {"display": display_state(word=DisplayWord.CANT_TELL)},
    {"node": None, "player": None},                                      # an older release
    {"port": port_out(), "feeds": False},                                # a port with no Frame
    {"display": display_state(word=DisplayWord.OFF), "feeds": False},
    {"display": display_state(word=DisplayWord.ANOTHER_INPUT), "feeds": False},
    {"display": display_state(word=DisplayWord.NOT_RESPONDING), "feeds": False},
    {"display": display_state(word=DisplayWord.OFF), "off": True},       # as it is meant to be
    {"display": display_state(word=DisplayWord.ANOTHER_INPUT), "off": True},
    {"port": port_out(), "off": True, "display": display_state(word=DisplayWord.CANT_TELL, drops_signal_when_off=True)},
])
def test_what_is_not_counted(found):
    assert needs(**found) == []


def test_several_are_listed_in_the_order_of_fault_then_by_port():
    layers = node_layers(
        BusLink(linked=True, last_heard=5.0, hub="reachable", reached=True),
        (6.0, hurt(NodeFault.TOO_HOT, NodeFault.LOW_POWER)),
        (7.0, player_state(PlayerWord.NOT_RESPONDING, notes=(PlayerNote.OUT_OF_OPEN_FILES,))),
        {HDMI_1: (8.0, port_state()), HDMI_2: (8.0, port_out(HDMI_2))},
        {HDMI_1: (9.0, display_state(word=DisplayWord.OFF)), HDMI_2: (9.0, display_state(HDMI_2, DisplayWord.CANT_TELL))},
        {port: PortFrame(port, port, False, None) for port in (HDMI_1, HDMI_2)}, (), offered=None)
    found = needs_you(layers, (HDMI_1, HDMI_2), request_under_way=False)
    assert [(need.layer, str(need.word)) for need in found] == [
        ("node", "too_hot"), ("node", "low_power"), ("player", "not_responding"), ("player", "out_of_open_files"),
        ("port", "disconnected"), ("display", "off")]


def central(*severities: NeedSeverity | None) -> CentralLayerView:
    return CentralLayerView(state=CentralWord.WORKING, jobs=(), faults=tuple(
        CentralFaultView(code=CentralFaultCode.HUB_NOT_SET_UP, severity=severity) for severity in severities))


def test_the_count_is_rows_not_faults_and_the_worst_of_them():
    def node(**found):
        frames = {HDMI_1: PortFrame("hall", "Hall", False, None)}
        return needs_you(node_layers(BusLink(linked=True, last_heard=5.0, hub="reachable", reached=True),
                                     (6.0, found.get("node", WELL)), (7.0, RUNNING), {HDMI_1: (8.0, found.get("port", port_state()))},
                                     {}, frames, (), offered=None), frames, request_under_way=False)

    def count(nodes, view):
        found = needs_you_count(nodes, view)
        return found.count, found.severity
    hot_and_out = node(node=hurt(NodeFault.TOO_HOT), port=port_out())
    low = node(node=hurt(NodeFault.LOW_POWER))
    assert len(hot_and_out) == 2
    assert count([node()], central()) == (0, None)
    assert count([hot_and_out, node()], central()) == (1, "alarm")           # one visit
    assert count([low], central()) == (1, "notice")
    assert count([low, hot_and_out], central(NeedSeverity.NOTICE, NeedSeverity.NOTICE)) == (3, "alarm")
    assert count([], central(None)) == (0, None)                              # shown, not counted
    assert count([], central(None, NeedSeverity.ALARM)) == (1, "alarm")
