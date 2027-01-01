"""What the Pi's own page says of a Node (decision 0055), from the statements on its bus: the top line,
each section, recent faults, and what it never shows. No bus: tests/integration/test_node_bus_page.py
reads the same from a real one.

Mutation probes: let the top line stay good while a port's Placed is unknown and its cable is out, or while
a picture is missing and not yet overdue; count a stopped Player and the dark port it leaves as two; call a
pulled cable a fault on a port that never had a screen; end a fault because its layer went quiet; begin "no
picture" at its record; show a time from before the Node started; put an asset id in a line: each fails."""
from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest
from node.display.test_display_power_setup import setup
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
    FAULTS_SHOWN,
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
from contracts.node_output import DisplayIdentity, OutputBinding, Power
from contracts.node_player import encode_player_state
from contracts.node_state import FrameNotDrawn, Presenting, StartFailure, StartStep
from nodeapi.stored import Stored, desired_address
from rules.power_press import press_of

CLOCK = NodeClock(now=NOW, started=NOW - 86_400)
SHOWN = frame_report("kitchen", presenting=Presenting(
    assignment_id="assignment-7", asset_id="asset-secret-9", since=NOW - 300, window=(0, 0, 1, 1), aspect=1.5))


def ago(seconds: float) -> str:
    """A set time of the Node's clock, that long before NOW."""
    return f"{datetime.fromtimestamp(NOW - seconds, UTC):%Y-%m-%dT%H:%M:%SZ}"


def undrawn(seconds: float, reason: PlayerReason = PlayerReason.PHOTO_NOT_ARRIVED):
    """The Player's report of a Frame it has not drawn for so long."""
    return frame_report("kitchen", showing=False).model_copy(update={"not_drawn": FrameNotDrawn(reason=reason, since=ago(seconds))})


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


def untold(power: Power | None = Power.ON) -> Node:
    """A Node and its Player, well, that Central has not told of a Frame; `power` None: nor of any power."""
    node = Node().says(node_state(SERIAL)).says(player_state())
    return node if power is None else node.meant(power)


def test_a_well_node_says_nothing_needs_you_and_what_its_frame_shows():
    assert top(shown()) == (Severity.OK, NOTHING_NEEDED)
    assert says(shown(), "HDMI 1") == ["Showing this photo since <300s ago>."]
    assert view(shown()).about == "Raspberry Pi 5 · Version v1.2.3 · Serial ends in 28d0c1"
    assert [one.title for one in view(shown()).sections] == ["HDMI 1", "Player", "Node", "Central"]


def test_a_node_and_its_frame_are_called_what_central_calls_them_and_the_page_says_which_is_which():
    """Decision 0064. Never told (Central is an older release, or not yet there), it makes no name up."""
    told = view(shown().named("Mantel", "Mantel"))
    assert (told.name, told.about) == ("Mantel", "Raspberry Pi 5 · Version v1.2.3")
    assert [(one.title, one.name) for one in told.sections][:1] == [("HDMI 1", "Frame Mantel")]
    untold = view(shown())
    assert (untold.name, untold.sections[0].name) == ("This Pi", None)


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
    # A picture that is missing and not yet overdue, whoever's word it is, is neither trouble nor well.
    (shown().says(black_port(nothing_since=None)), "Can't tell"),
    (well().frames(undrawn(30)).says(port_state(picture_due_since=None)), "Can't tell"),
    (well().frames(frame_report("kitchen", showing=False)), "Can't tell"),
    (shown().says(black_port(why_nothing=PortReason.OFF_ON_PURPOSE, nothing_since=None, picture_due_since=None)), "Can't tell"),   # meant on
    (untold().says(port_state()).frames(SHOWN), NOTHING_NEEDED),     # nobody says a Frame is placed, and one shows
    (untold().says(port_state()), "Can't tell"),
    (untold().says(black_port()), "Can't tell"),
    # Whether it is meant to be off is not known: what turns on that is not known either, the rest is.
    (untold(None).says(port_out()).placed(), "1 thing needs you"),
    (untold(None).says(display_state(drops_signal_when_off=True)).says(port_out()).placed(), "Can't tell"),
    (untold(None).says(port_state()).placed().frames(SHOWN).says(display_state(word=DisplayWord.ANOTHER_INPUT)), "Can't tell"),
    (untold(None).says(port_state()).placed().frames(SHOWN).says(display_state(word=DisplayWord.NOT_RESPONDING)), "1 thing needs you"),
    (shown().says(player_state(notes=(PlayerNote.CANNOT_DRAW,))).says(black_port())
     .frames(frame_report("kitchen", showing=False, not_drawn=PlayerReason.PLAYER_CANNOT_DRAW)), "1 thing needs you"),
    (shown().says(player_state(notes=(PlayerNote.OUT_OF_OPEN_FILES,), wrong_since=SINCE)).says(black_port()), "1 thing needs you"),
    # A start under way does not hide what needs a person.
    (shown().says(player_state(PlayerWord.STARTING_UP)).says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,))), "1 thing needs you"),
    (shown().says(player_state(PlayerWord.STARTING_UP)), "Starting"),
    (shown().says(node_state(SERIAL, start=StartStep(step=StartStepName.STORAGE, failed=None))), "Starting"),
])
def test_the_top_line(node, line):
    assert top(node)[1] == line


def test_the_top_line_is_as_bad_as_the_worst_of_them():
    notice = node_state(SERIAL, wrong=(NodeFault.LOW_POWER,))
    assert top(shown().says(notice)) == (Severity.NOTICE, "1 thing needs you")
    assert top(shown().says(notice).says(port_out())) == (Severity.ALARM, "2 things need you")


def test_a_node_that_says_nothing_of_its_ports_is_not_well():
    node = Node().says(node_state(SERIAL)).says(player_state())
    assert top(node) == (Severity.UNKNOWN, "Can't tell")
    assert says(node, "HDMI") == ["The Node has not said anything about its HDMI ports yet."]


def test_a_spare_ports_empty_socket_is_nobodys_and_one_central_has_not_spoken_of_is_not_known():
    spare = shown().says(port_out("HDMI-A-2")).placed("HDMI-A-2", None)
    assert top(spare) == (Severity.OK, NOTHING_NEEDED)
    assert says(spare, "HDMI 2") == ["No Frame is placed here."]
    assert section(spare, "HDMI 2").chips[0].severity is Severity.UNKNOWN
    quiet = shown().says(port_out("HDMI-A-2"))
    assert top(quiet) == (Severity.UNKNOWN, "Can't tell")
    assert says(quiet, "HDMI 2")[-1].startswith("Central has not told this Pi")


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


def test_a_picture_not_yet_drawn_is_never_called_showing():
    assert says(shown().says(black_port(nothing_since=None)), "HDMI 1") == ["No picture yet."]
    assert says(well().frames(frame_report("kitchen", showing=False)), "HDMI 1") == ["No picture, and the Player gives no reason."]


def test_a_frame_central_has_moved_away_counts_for_nothing():
    moved = well().frames(frame_report("kitchen", generation=2, presenting=SHOWN.presenting))
    assert says(moved, "HDMI 1") == ["The Player has not said what it shows here."]


    another = well().frames(frame_report("hall", presenting=SHOWN.presenting))
    assert says(another, "HDMI 1") == ["The Player has not said what it shows here."]


def test_a_statement_its_contract_refuses_is_only_that_layers_silence():
    node = shown()
    for address in [key for key in node.latest if key.subject.endswith(".node")]:
        node.latest[address] = Stored(b"{not json", NOW)
        assert [chip.label for chip in section(node, "Node").chips] == ["Can't tell"]
    assert says(node, "HDMI 1") == ["Showing this photo since <300s ago>."]


def test_the_continuation_is_the_players_own_fact():
    alone = well().frames(SHOWN.model_copy(update={"continuing_since": NOW - 200}))
    assert says(alone, "HDMI 1")[1].startswith("Playing Central's continuation since <200s ago>")
    assert top(alone) == (Severity.OK, NOTHING_NEEDED)


def test_show_time_is_centrals_and_an_impossible_one_breaks_nothing():
    unset = replace(CLOCK, is_set=False)
    assert says(shown(), "HDMI 1", clock=unset) == ["Showing this photo since <300s ago>."]
    for impossible in (0.0, 1e18):
        frame = SHOWN.model_copy(update={"presenting": SHOWN.presenting.model_copy(update={"since": impossible})})
        assert says(well().frames(frame), "HDMI 1") == ["Showing this photo."]
        assert b"Showing this photo." in page_html(view(well().frames(frame)))


def test_a_photo_of_the_pis_own_is_said_to_be_one_with_no_time():
    """With Central away its time is this Pi's running clock's (decision 0063)."""
    own = SHOWN.model_copy(update={"presenting": SHOWN.presenting.model_copy(update={"own": True, "since": 90_000.0})})
    assert says(well().frames(own), "HDMI 1") == ["Showing one of this Pi's own photos."]


def test_a_display_says_when_it_was_last_asked_and_goes_by_its_model_when_it_has_no_name():
    unnamed = DisplayIdentity(maker="XYM", product=5475, name="", serial="display-serial-42")
    inside = section(shown().says(display_state(identity=unnamed, last_answered=ago(120))), "HDMI 1").inside
    assert (inside.name, [text(line) for line in inside.says]) == ("XYM 5475", ["When last asked, <120s ago>."])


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
    node = shown().says(player_state(PlayerWord.NOT_RESPONDING, wrong_since=ago(260)), 200) \
        .says(player_state(PlayerWord.CANT_TELL), 100, record=False)
    assert faults(node) == [("Player: Not responding", "Since <260s ago>; whether it still is cannot be told")]


@pytest.mark.parametrize(("bad", "silent", "good", "what"), [
    (node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), node_state(SERIAL, wrong=CANT_TELL), node_state(SERIAL), "Node: Too hot"),
    (player_state(notes=(PlayerNote.NO_GRAPHICS_PROCESSOR,)), player_state(PlayerWord.CANT_TELL), player_state(), None),
    (port_out(), UNKNOWN_PORT, port_state(), "HDMI 1 disconnected"),
    (display_state(word=DisplayWord.NOT_RESPONDING), display_state(word=DisplayWord.CANT_TELL), display_state(),
     "Display on HDMI 1: Not responding"),
])
def test_what_a_layer_cannot_tell_neither_ends_a_fault_nor_keeps_it(bad, silent, good, what):
    node = shown().says(bad, 300).says(bad, 250).says(silent, 200)
    (row,) = faults(node)
    assert what in (None, row[0]) and row[1] == "Since <300s ago>; whether it still is cannot be told"
    (row,) = faults(node.says(good, 100))
    assert row[1] == "From <300s ago> to <100s ago>"


def test_each_layers_own_faults_are_listed_each_once_with_its_own_times():
    stopped = player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED, wrong_since=ago(505))
    assert faults(shown().says(stopped, 500).says(player_state(), 450)) == [("Player: Stopped", "From <505s ago> to <450s ago>")]
    starved = player_state(notes=(PlayerNote.LOW_ON_OPEN_FILES, PlayerNote.OUT_OF_OPEN_FILES), wrong_since=ago(310))
    assert faults(shown().says(player_state(notes=(PlayerNote.LOW_ON_OPEN_FILES,)), 400).says(starved, 300).says(player_state(), 200)) == [
        ("Player: Out of open files", "From <310s ago> to <200s ago>"), ("Player: Low on open files", "From <400s ago> to <200s ago>")]
    # A picture counts as missing two minutes late; it was missing from the time stated.
    assert faults(shown().says(black_port(nothing_since=ago(420)), 300).says(port_state(), 200)) == [
        ("HDMI 1 had no picture", "From <420s ago> to <200s ago>")]
    # Off, or on another input, may be as it should: no record says, so neither is called a fault.
    assert faults(shown().says(display_state(word=DisplayWord.OFF), 300).says(display_state(word=DisplayWord.ANOTHER_INPUT), 200)) == []


def test_a_port_and_its_display_answer_for_themselves_alone():
    node = shown().placed("HDMI-A-2").says(port_state("HDMI-A-2"), 500).says(display_state(), 500) \
        .says(display_state("HDMI-A-2", DisplayWord.NOT_RESPONDING), 400).says(display_state(), 300)
    assert faults(node) == [("Display on HDMI 2: Not responding", "Since <400s ago>, still so")]
    assert faults(node.placed("HDMI-A-2", None)) == []               # a spare port is nobody's trouble


def test_a_frame_the_player_does_not_draw_is_listed_while_it_holds():
    dark = well().frames(undrawn(400)).says(port_state(picture_due_since=ago(600)))
    assert faults(dark) == [("HDMI 1 had no picture", "Since <400s ago>, still so")]
    assert faults(well().frames(undrawn(400)).says(port_state(picture_due_since=ago(600))).placed("HDMI-A-1", None)) == []
    stopped = dark.says(player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED, wrong_since=ago(50)), 50)
    assert [what for what, _when in faults(stopped)] == ["Player: Stopped"]


def test_what_holds_comes_first_then_the_newest_and_the_rest_are_counted():
    node = shown().says(node_state(SERIAL, wrong=(NodeFault.LOW_POWER,)), 590)
    for index in range(FAULTS_SHOWN + 2):
        node.says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT, NodeFault.LOW_POWER)), 580 - 20 * index)
        node.says(node_state(SERIAL, wrong=(NodeFault.LOW_POWER,)), 570 - 20 * index)
    listed = faults(node)
    assert len(listed) == FAULTS_SHOWN and view(node).faults_left_out == 3
    assert listed[0] == ("Node: Low power", "Since <590s ago>, still so")
    assert listed[1] == ("Node: Too hot", "From <320s ago> to <310s ago>")
    assert b"3 older not shown." in page_html(view(node))
    assert b"older not shown" not in page_html(view(shown()))


def test_the_list_goes_back_only_as_far_as_every_layers_changes_were_read():
    hot = node_state(SERIAL, wrong=(NodeFault.TOO_HOT,))
    node = shown().says(hot, 5_000).says(node_state(SERIAL), 4_900).says(hot, 400).says(node_state(SERIAL), 300)
    assert view(node).faults_since == At(NOW - 5_000) and len(faults(node)) == 2
    # The Player's older changes were not read: a fault of its own from then would be missing.
    node.history[next(key for key in node.history if key.subject == "apps.record.player")].insert(0, Stored(
        encode_player_state(player_state()), NOW - 1_000))
    node.reads_in_part(player_state())
    assert view(node).faults_since == At(NOW - 1_000)
    node.reads_in_part(node_state(SERIAL))                           # the latest beginning is the one that holds for all
    assert view(node).faults_since == At(NOW - 1_000)
    assert faults(node) == [("Node: Too hot", "From <400s ago> to <300s ago>")]


def test_with_nothing_recorded_the_page_never_says_there_was_nothing():
    drawn = page_html(view(Node())).decode()
    assert "None recorded." in drawn and "Since the Pi's own message bus last started" in drawn.replace("&#x27;", "'")
    assert "last started" not in page_html(view(shown())).decode()


def test_a_cable_is_a_fault_only_where_a_screen_that_was_on_left():
    pulled = shown().says(port_out(), 90).says(port_state(), 30)
    assert faults(pulled) == [("HDMI 1 disconnected", "From <90s ago> to <30s ago>")]
    # A second word on a cable that is still out is not a second fault, nor its start.
    still = shown().says(port_out(), 90).says(port_out(), 60)
    assert faults(still) == [("HDMI 1 disconnected", "Since <90s ago>, still so")]
    unrecorded = shown().says(port_out(), 90, record=False)
    assert faults(unrecorded) == [("HDMI 1 disconnected", "Began at a time not known, still so")]
    never = shown().says(port_out("HDMI-A-2"))
    assert faults(never) == []
    slept = shown().meant(Power.OFF).says(display_state(drops_signal_when_off=True)).says(black_port(why_nothing=PortReason.OFF_ON_PURPOSE, nothing_since=None,
                                       picture_due_since=None), 100).says(port_out(), 90)
    assert faults(slept) == []


def test_a_time_from_before_the_clock_was_right_is_not_shown():
    node = shown().says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), 400)
    late = NodeClock(now=NOW, started=NOW - 100)
    assert faults(node, late) == [("Node: Too hot", "Began at a time not known, still so")]
    # The kernel's word is what counts, not the fault, which waits two minutes after power-on.
    assert faults(node, replace(CLOCK, is_set=False)) == [("Node: Too hot", "Began at a time not known, still so")]
    assert not view(node, clock=replace(CLOCK, is_set=False)).clock_set and view(node).clock_set


# --- what anyone on the home network never sees -----------------------------------------------------

def test_the_page_shows_no_photo_no_frame_id_no_whole_serial_and_escapes_what_a_display_calls_itself():
    named = DisplayIdentity(maker="XYM", product=5475, name="<b>TV", serial="display-serial-42")
    node = shown().says(display_state(identity=named))
    page = page_html(view(node)).decode()
    assert "&lt;b&gt;TV" in page and "<b>TV" not in page
    for private in ("asset-secret-9", "assignment-7", "kitchen", SERIAL, "display-serial-42"):
        assert private not in page, private
    assert " style=" not in page
    odd = page_html(view(shown().says(node_state(SERIAL, kind="<i>Pi", version="<u>1")))).decode()
    assert "&lt;i&gt;Pi" in odd and "&lt;u&gt;1" in odd and "<u>" not in odd


# --- All off, All on, Resume schedule (decision 0061) -------------------------------------------------

UNSET = replace(CLOCK, is_set=False)


def pressed(power: Power | None, at: float | None = NOW - 60, *, lasts="until-resumed", over=None):
    return press_of(UUID(int=7), power, over or setup(), lasts, ["hall"], at)


def hall() -> Node:
    """A Node whose one Frame is the setup's "hall"."""
    return shown().placed(binding=OutputBinding("hall", 1, 1))


def power_says(node: Node, clock: NodeClock = CLOCK) -> tuple[list[str], bool]:
    power = view(node, clock=clock).power
    return [text(line) for line in power.says], power.held


@pytest.mark.parametrize(("given", "clock", "lines", "held"), [
    ((setup(),), CLOCK, ["On and off by the schedule."], False),
    ((setup(hold=(Power.OFF, None)),), CLOCK, ["Held off until you resume."], True),
    ((setup(hold=(Power.ON, NOW + 60)),), CLOCK, ["Held on until <-60s ago>."], True),
    ((setup(hold=(Power.ON, NOW - 60)),), CLOCK, ["On and off by the schedule."], False),
    # A press Central has not taken up stands in front of Central's own word.
    ((setup(hold=(Power.ON, None)), pressed(Power.OFF)), CLOCK,
     ["Held off until you resume.", "Central has not heard of the last press yet. It counts here meanwhile."], True),
    ((setup(hold=(Power.ON, None)), pressed(None)), CLOCK,
     ["On and off by the schedule.", "Central has not heard of the last press yet. It counts here meanwhile."], False),
    ((setup(), pressed(Power.OFF, None)), UNSET,
     ["Held off. This Pi's clock was not set when it was pressed, so Central says until when, once it hears of it."], True),
    ((setup(hold=(Power.OFF, None)), pressed(None, None)), UNSET,
     ["Resume schedule was pressed. This Pi's clock is not set, so it waits for that or for Central."], False),
    # The clock came right since, Central still away: the Pi resumed by itself, and the hold stands.
    ((setup(hold=(Power.OFF, None)), pressed(None, None)), CLOCK,
     ["On and off by the schedule.", "Central has not heard of the last press yet. It counts here meanwhile."], False),
    ((setup(), pressed(Power.OFF, None)), CLOCK,
     ["Held off. This Pi's clock was not set when it was pressed, so Central says until when, once it hears of it.",
      "Central has not heard of the last press yet. It counts here meanwhile."], True),
])
def test_the_power_section_says_what_holds_this_pis_frames(given, clock, lines, held):
    node = hall().powered(*given)
    assert power_says(node, clock) == (lines, held)
    page = page_html(view(node, clock=clock)).decode()
    assert [page.count(f'value="{value}"') for value in ("off", "on", "resume")] == [1, 1, int(held)]


def test_there_are_no_buttons_where_none_would_do_anything():
    """Mutation probe: offer them whenever the bus is read -> buttons under an older Central that never ends a hold."""
    unsaid = shown().powered(setup())
    del unsaid.latest[next(address for address in unsaid.latest if address.subject.endswith("power-press"))]
    for node in (shown(), unsaid, Node().says(node_state(SERIAL)).says(port_state()).placed(binding=None).powered(setup())):
        assert view(node).power is None and b"<form" not in page_html(view(node))
    assert b"<form" not in page_html(page_view(None, CentralAnswer.ANSWERS, CLOCK))


def test_two_frames_held_apart_are_named_by_their_ports():
    two = shown().placed(binding=OutputBinding("hall", 1, 1)).says(port_state("HDMI-A-2")).placed(
        "HDMI-A-2", OutputBinding("attic", 1, 1))
    assert power_says(two.powered(setup(hold=(Power.OFF, None)))) == (
        ["HDMI 1: Held off until you resume.", "HDMI 2: On and off by the schedule."], True)
    named = two.powered(setup(hold=(Power.OFF, None))).named("Mantel", "Mantel")  # only the first is told
    assert power_says(named)[0] == ["Frame Mantel: Held off until you resume.", "HDMI 2: On and off by the schedule."]
    both = press_of(UUID(int=7), Power.OFF, setup(), "until-resumed", ["attic", "hall"], NOW)
    assert power_says(two.powered(setup(), both))[0][0] == "Held off until you resume."


def test_terms_of_a_newer_central_that_do_not_read_take_the_buttons_away():
    node = shown().powered(setup())
    node.latest[desired_address("display", "power-press")] = Stored(b'{"hold_lasts":"for-ever","taken":null}', NOW)
    assert view(node).power is None
