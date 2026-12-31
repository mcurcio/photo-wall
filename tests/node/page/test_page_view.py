"""What the Pi's own page says of a Node (decision 0048), from the statements on its bus: the top line,
each section, recent faults, and what it never shows. No bus: tests/integration/test_node_bus_page.py
reads the same from a real one.

Mutation probes: let the top line stay good while a port's Placed is unknown and its cable is out; count a
stopped Player and the dark port it leaves as two; call a pulled cable a fault on a port that never had a
screen; show a time from before the Node started; put an asset id in a line: each fails here."""
from __future__ import annotations

import pytest
from support.node_page import NOW, SERIAL, Node, well
from support.node_statements import (
    SINCE,
    UNKNOWN_PORT,
    black_port,
    display_state,
    frame_report,
    node_state,
    player_state,
    port_out,
    port_state,
)

from appliance.page.html import page_html
from appliance.page.statements import statements
from appliance.page.view import (
    NOTHING_NEEDED,
    At,
    CentralAnswer,
    NodeClock,
    PageView,
    Severity,
    page_view,
)
from contracts.layers import (
    CANT_TELL,
    DisplayWord,
    NodeFault,
    PlayerNote,
    PlayerReason,
    PlayerStopped,
    PlayerWord,
    PortReason,
    StartStepName,
)
from contracts.node_output import DisplayIdentity, Power
from contracts.node_state import Presenting, StartFailure, StartStep

CLOCK = NodeClock(now=NOW, started=NOW - 86_400)
SHOWN = frame_report("kitchen", presenting=Presenting(
    assignment_id="assignment-7", asset_id="asset-secret-9", since=NOW - 300, window=(0, 0, 1, 1), aspect=1.5))


def view(node: Node, central: CentralAnswer = CentralAnswer.ANSWERS, clock: NodeClock = CLOCK) -> PageView:
    return page_view(statements(node.read()), central, clock)


def top(node: Node) -> tuple[Severity, str]:
    chip = view(node).top
    return chip.severity, chip.label


def section(node: Node, title: str, **given):
    return next(one for one in view(node, **given).sections if one.title == title)


def text(line) -> str:
    return "".join(f"<{NOW - part.epoch:.0f}s ago>" if isinstance(part, At) else part for part in line)


def says(node: Node, title: str, **given) -> list[str]:
    return [text(line) for line in section(node, title, **given).says]


def shown() -> Node:
    return well().frames(SHOWN)


def test_a_well_node_says_nothing_needs_you_and_what_its_frame_shows():
    assert top(shown()) == (Severity.OK, NOTHING_NEEDED)
    assert says(shown(), "HDMI 1") == ["Showing this photo since <300s ago>."]
    assert view(shown()).name == "Node 28d0c1" and view(shown()).about == "Raspberry Pi 5 · Version v1.2.3"
    assert [one.title for one in view(shown()).sections] == ["HDMI 1", "Player", "Node", "Central"]


# --- the top line never reads well over something not known, and counts each trouble once ------------

@pytest.mark.parametrize(("node", "line"), [
    (Node(), "Can't tell"),
    (shown().says(node_state(SERIAL, wrong=CANT_TELL)), "Can't tell"),
    (shown().says(player_state(PlayerWord.CANT_TELL)), "Can't tell"),
    (shown().says(UNKNOWN_PORT), "Can't tell"),
    (well(), "Can't tell"),                                         # the Player says nothing of the Frame there
    (shown().says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,))), "1 thing needs you"),
    (shown().says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT, NodeFault.LOW_POWER))), "2 things need you"),
    (shown().says(player_state(notes=(PlayerNote.CANNOT_DRAW,))), "1 thing needs you"),
    (shown().says(port_out()), "1 thing needs you"),
    (shown().says(display_state(word=DisplayWord.OFF)), "1 thing needs you"),
    (shown().says(display_state(word=DisplayWord.OFF)).meant(Power.OFF), NOTHING_NEEDED),
    (shown().says(display_state(drops_signal_when_off=True)).says(port_out()).meant(Power.OFF), NOTHING_NEEDED),
    # A stopped Player leaves its port dark: one trouble, the Player's.
    (shown().says(player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED, wrong_since=SINCE)).says(black_port()),
     "1 thing needs you"),
    (well().says(black_port()).frames(frame_report("kitchen", showing=False, not_drawn=PlayerReason.PHOTO_NOT_ARRIVED)),
     "1 thing needs you"),
    (shown().says(player_state(PlayerWord.STARTING_UP)), "Starting"),
    (shown().says(node_state(SERIAL, start=StartStep(step=StartStepName.STORAGE, failed=None))), "Starting"),
])
def test_the_top_line(node, line):
    assert top(node)[1] == line


def test_a_spare_ports_empty_socket_is_nobodys_and_one_central_has_not_spoken_of_is_not_known():
    spare = shown().says(port_out("HDMI-A-2")).placed("HDMI-A-2", None)
    assert top(spare) == (Severity.OK, NOTHING_NEEDED)
    assert says(spare, "HDMI 2") == ["No Frame is placed here."]
    assert section(spare, "HDMI 2").chips[0].severity is Severity.UNKNOWN
    untold = shown().says(port_out("HDMI-A-2"))
    assert top(untold) == (Severity.UNKNOWN, "Can't tell")
    assert says(untold, "HDMI 2")[-1].startswith("Central has not told this Pi")


def test_an_off_display_is_not_blamed_while_nobody_says_whether_it_is_meant_to_be():
    node = Node().says(node_state(SERIAL)).says(player_state()).says(port_state()).placed().frames(SHOWN)
    assert top(node.says(display_state(word=DisplayWord.OFF))) == (Severity.UNKNOWN, "Can't tell")


def test_a_bus_that_does_not_answer_is_said_and_central_still_stands():
    page = page_view(None, CentralAnswer.NO_ANSWER, CLOCK)
    assert page.top.label == "Can't tell" and page.faults is None
    assert [(one.title, one.chips[0].label) for one in page.sections] == [("Node", "Can't tell"), ("Central", "Does not answer")]


# --- the sections -----------------------------------------------------------------------------------

def test_a_dark_port_says_why_and_a_port_off_on_purpose_says_so():
    dark = well().says(black_port(why_nothing=None)).frames(
        frame_report("kitchen", showing=False, not_drawn=PlayerReason.NO_PLAN))
    assert says(dark, "HDMI 1") == ["No picture: the Player has no plan from Central."]     # SINCE is before this start
    assert [chip.label for chip in section(dark, "HDMI 1").chips] == ["Connected", "No picture"]
    off = well().meant(Power.OFF).says(black_port(why_nothing=PortReason.OFF_ON_PURPOSE, nothing_since=None,
                                                  picture_due_since=None))
    assert says(off, "HDMI 1") == ["No picture: it is off on purpose."]
    assert top(off) == (Severity.OK, NOTHING_NEEDED)


def test_a_frame_central_has_moved_away_counts_for_nothing():
    moved = well().frames(frame_report("kitchen", generation=2, presenting=SHOWN.presenting))
    assert says(moved, "HDMI 1") == ["The Player has not said what it shows here."]


def test_the_continuation_is_the_players_own_fact():
    alone = well().frames(SHOWN.model_copy(update={"continuing_since": NOW - 200}))
    assert says(alone, "HDMI 1")[1].startswith("Playing Central's continuation since <200s ago>")
    assert top(alone) == (Severity.OK, NOTHING_NEEDED)


def test_a_failed_start_names_its_step():
    failed = StartStep(step=StartStepName.STORAGE, failed=StartFailure(reason="os:ENOSPC", needed_bytes=None, room_bytes=None))
    node = shown().says(node_state(SERIAL, wrong=(NodeFault.START_FAILED,), start=failed))
    assert says(node, "Node") == ["Could not start fully: it stopped while preparing its storage."]
    assert [chip.label for chip in section(node, "Node").chips] == ["Could not start fully"]


@pytest.mark.parametrize("answer", list(CentralAnswer))
def test_every_answer_of_central_is_worded_and_none_changes_the_top_line(answer):
    page = view(shown(), answer)
    assert page.sections[-1].title == "Central" and page.sections[-1].says and page.top.label == NOTHING_NEEDED


# --- recent faults ----------------------------------------------------------------------------------

def faults(node: Node, clock: NodeClock = CLOCK) -> list[tuple[str, str]]:
    return [(row.what, text(row.when)) for row in view(node, clock=clock).faults]


def test_a_fault_has_its_start_and_its_end():
    node = shown().says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), 400).says(node_state(SERIAL), 300)
    assert faults(node) == [("Node: Too hot", "From <400s ago> to <300s ago>")]
    assert view(node).faults[0].severity is Severity.OK


def test_a_fault_that_holds_says_so_even_with_no_record_of_it():
    held = shown().says(node_state(SERIAL, wrong=(NodeFault.LOW_POWER,)), 200)
    assert faults(held) == [("Node: Low power", "Since <200s ago>, still so")]
    dropped = shown().says(node_state(SERIAL, wrong=(NodeFault.LOW_POWER,)), record=False)
    assert faults(dropped) == [("Node: Low power", "Began at a time not known, still so")]


def test_a_program_that_stopped_speaking_ends_nothing():
    node = shown().says(player_state(PlayerWord.NOT_RESPONDING, wrong_since=SINCE), 200) \
        .says(player_state(PlayerWord.CANT_TELL), 100, record=False)
    assert faults(node) == [("Player: Not responding", "Since <200s ago>; whether it still is cannot be told")]


def test_a_cable_is_a_fault_only_where_a_screen_that_was_on_left():
    pulled = shown().says(port_out(), 90).says(port_state(), 30)
    assert faults(pulled) == [("HDMI 1 disconnected", "From <90s ago> to <30s ago>")]
    never = shown().says(port_out("HDMI-A-2"))
    assert faults(never) == []
    slept = shown().says(black_port(why_nothing=PortReason.OFF_ON_PURPOSE, nothing_since=None,
                                       picture_due_since=None), 100).says(port_out(), 90)
    assert faults(slept) == []


def test_a_time_from_before_the_clock_was_right_is_not_shown():
    node = shown().says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), 400)
    late = NodeClock(now=NOW, started=NOW - 100)
    assert faults(node, late) == [("Node: Too hot", "Began at a time not known, still so")]
    unset = shown().says(node_state(SERIAL, wrong=(NodeFault.CLOCK_NOT_SET,)), 50)
    assert faults(unset) == [("Node: Clock not set", "Began at a time not known, still so")]
    assert not view(unset).clock_set


# --- what anyone on the home network never sees -----------------------------------------------------

def test_the_page_shows_no_photo_no_frame_id_no_whole_serial_and_escapes_what_a_display_calls_itself():
    named = DisplayIdentity(maker="XYM", product=5475, name="<b>TV", serial="display-serial-42")
    node = shown().says(display_state(identity=named))
    page = page_html(view(node)).decode()
    assert "&lt;b&gt;TV" in page and "<b>TV" not in page
    for private in ("asset-secret-9", "assignment-7", "kitchen", SERIAL, "display-serial-42"):
        assert private not in page, private
    assert " style=" not in page
