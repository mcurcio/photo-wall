"""Which card each HDMI port's screen shows (appliance/health/cards.py), chosen from what the layers
state: the Player through the broker's real judge and page (`PlayerStatement`), the ports through the
display controller's real rules (`port_times`, `port_says`) and snapshot shape. The table is every case the
health judge had, with the code and the time it gave (decision 0038, step 5: no Frame word and no card
changes).

Mutation probes: the chooser takes the last explanation, not the first with a code -> the order rows
fail; a code with no time reads the statement's own first sight anew each turn -> the clock rows fail."""
from __future__ import annotations

import datetime
from dataclasses import dataclass, replace

import pytest
from node.apps.test_player_state import ONE, RUNNING, TWO, up
from node.player_statement import statement as stated
from node.test_node_probe_broker import statement

from appliance.apps.broker import Restart
from appliance.apps.player_state import (
    ENDED_WINDOW_MS,
    UNANSWERED_WINDOW_MS,
    Answered,
    CannotDraw,
    NotDrawn,
    RendererNamed,
    Unanswered,
)
from appliance.display_host.handoff_cause import NotHandedOff
from appliance.display_host.layer_states import PortFacts, PortTimes, port_says, port_times
from appliance.display_host.overlay.instruction import MAX_TEXT, PresentedReport
from appliance.health.cards import MAX_PORTS, CardChooser, card_time, evidence_wall_s
from appliance.kernel.app_facts import player_stated
from contracts.fault_order import FaultLayer
from contracts.layers import PlayerNote, PlayerReason, PortReason
from contracts.node_faults import FAULTS, FIRST_PHOTO_WINDOW_MS, PLAYER_REASON_CODES

WINDOW = FIRST_PHOTO_WINDOW_MS
PORT, OTHER = "HDMI-A-1", "HDMI-A-2"
WALL_AT_0 = int(datetime.datetime(2026, 10, 20, 7, 17, tzinfo=datetime.UTC).timestamp() * 1000)
LIT = PortFacts(PORT, True, (3840, 2160), drawn=True, off=False, not_handed_off=None)
DARK = replace(LIT, drawn=False)


def snapshot(*said) -> list[dict]:
    """The display controller's part of its page, from each port's (output id, PortSays)."""
    return [{"output_id": name, "connection": one.connection.value, "picture": one.picture.value,
             "why_nothing": None if one.why_nothing is None else one.why_nothing.value,
             "due_ms": one.picture_due_since, "nothing_ms": one.nothing_since} for name, one in said]


class Node:
    """A Node's Player and ports on one running clock, and the chooser that reads both."""

    def __init__(self, *ports: PortFacts) -> None:
        self.now = 0
        self.player = statement(clock=lambda: self.now)
        self.facts = {one.output_id: one for one in ports or (LIT,)}
        self.times = {name: PortTimes() for name in self.facts}
        self.chooser = CardChooser(FAULTS)
        self.run, self.gone, self.record = None, False, RUNNING
        self.read()

    def port(self, facts: PortFacts) -> None:
        self.facts[facts.output_id] = facts
        self.read()

    def starts(self, run=ONE) -> None:
        self.run, self.gone = run, False
        up(self.player.judge, run, self.now)
        self.heard(Answered(run))

    def ends(self) -> None:
        self.gone = True
        self.read()

    def heard(self, fact) -> None:
        self.player.judge.heard(fact, self.now)
        self.read()

    def read(self) -> None:
        """The broker's turn, the controller's pass and the chooser's read of both, now."""
        self.player.judge.turn(launched=self.run, current=None if self.gone else self.run,
                               record=self.record if self.run else None, now_ms=self.now)
        self.player.state()
        self.chooser.player(player_stated(self.player.document))
        said = []
        for name, facts in self.facts.items():
            self.times[name] = port_times(facts, self.times.get(name, PortTimes()), self.now)
            said.append((name, port_says(facts, self.times[name], self.now)))
        self.chooser.ports(snapshot(*said))

    def at(self, now: int) -> Node:
        self.now = now
        self.read()
        return self

    def instructions(self):
        return self.chooser.instructions(self.now, wall_ms=WALL_AT_0 + self.now, zone=datetime.UTC)

    def card(self, name: str = PORT) -> tuple[str, str] | None:
        """(code, "HH:MM") the port's screen shows, its two lines checked; None: no card."""
        shown = next((one for one in self.instructions() if one.output == name), None)
        if shown is None or not shown.tint:
            return None
        code = shown.lines[1].removesuffix(f" · Output {name}")
        line, _, time = shown.lines[0].partition(" · since ")
        assert line == FAULTS[code].household_line and shown.lines[1] == f"{code} · Output {name}"
        return code, time


def playing(*ports: PortFacts) -> Node:
    node = Node(*ports)
    node.starts()
    return node


# -- the Player's own faults: at once ----------------------------------------------------------------


def test_a_player_that_plays_shows_no_card():
    assert playing().at(10 * WINDOW).card() is None


def test_a_player_that_stopped_shows_its_card_since_it_went_dead_or_dark():
    """The time of the death (07:18), not of the read, also while its last picture still stands."""
    for port in (LIT, replace(DARK, not_handed_off=NotHandedOff.NO_RUN)):
        node = playing(port).at(60_000)
        node.ends()
        assert node.at(60_000 + ENDED_WINDOW_MS - 1).card() is None
        assert node.at(60_000 + ENDED_WINDOW_MS).card() == ("app_absent", "07:18")
        assert node.at(60_000 + WINDOW + 5000).card() == ("app_absent", "07:18")
        node.starts(TWO)
        assert node.card() is None or node.card()[0] != "app_absent"


def test_a_player_whose_start_failed_shows_its_card():
    node = Node(DARK).at(60_000)
    node.record = replace(RUNNING, phase="effect_unknown")
    node.run, node.gone = ONE, True
    assert node.at(60_001).card() == ("app_absent", "07:18")


def test_a_player_that_does_not_answer_shows_its_card_since_it_went_silent():
    node = playing().at(60_000)
    node.heard(Unanswered(ONE))
    assert node.at(60_000 + UNANSWERED_WINDOW_MS - 1).card() is None
    assert node.at(60_000 + UNANSWERED_WINDOW_MS).card() == ("app_unresponsive", "07:18")


def test_out_of_open_files_shows_its_card_at_once_and_low_on_them_none():
    node = playing().at(60_000)
    node.player.judge.descriptors(ONE, 900, 1024, node.now)
    node.read()
    assert PlayerNote.LOW_ON_OPEN_FILES.value in node.player.document["notes"] and node.card() is None
    node.at(120_000).player.judge.descriptors(ONE, 1020, 1024, node.now)
    assert node.at(120_000).card() == ("app_descriptor_limit", "07:19")


def test_drawing_without_the_graphics_processor_or_not_at_all_shows_no_card_by_itself():
    node = playing()
    node.heard(RendererNamed(ONE, "llvmpipe (LLVM 19)"))
    node.heard(CannotDraw(ONE, True))
    assert set(node.player.document["notes"]) == {"no_graphics_processor", "cannot_draw"} and node.card() is None


def test_a_player_never_prepared_leaves_the_ports_own_reason_and_one_starting_up_hides_it():
    """The Node's start failed: the Node states that, and the wall names the port's reason. While the
    Player is still starting up that is the explanation, however long the port has heard of none."""
    dark = replace(DARK, not_handed_off=NotHandedOff.NO_RUN)
    node, starting = Node(dark), Node(dark)
    node.player.judge.not_prepared(0)
    assert node.at(WINDOW - 1).card() is None
    assert node.at(WINDOW).card() == ("screen_not_told", "07:17") and node.player.document["why"] == "not_prepared"
    assert starting.at(2 * WINDOW).card() is None and starting.player.document["state"] == "starting_up"


def test_a_player_being_restarted_for_a_person_shows_no_card():
    node = playing(replace(DARK, not_handed_off=NotHandedOff.NO_RUN))
    node.record = replace(RUNNING, restart=Restart("0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0001", "app_stopped"))
    node.ends()
    assert node.at(2 * ENDED_WINDOW_MS).card() is None


def test_a_restart_on_a_port_long_dark_shows_no_card_until_the_new_run_answers():
    """Nobody is said to know why: the Player is starting, and the next card waits for its word."""
    node = playing(DARK).at(WINDOW)
    assert node.card() == ("nothing_to_show", "07:17")
    node.record = replace(RUNNING, restart=Restart("0b0f6d6e-2f0f-4d53-9d0b-1c7f8a5e0001", "app_stopped"))
    node.ends()
    assert node.card() is None
    node.record = RUNNING
    up(node.player.judge, TWO, node.now)
    node.run, node.gone = TWO, False
    node.read()
    assert node.player.document["state"] == "starting_up" and node.card() is None
    node.heard(Answered(TWO))
    assert node.card() == ("nothing_to_show", "07:17")                   # it runs, and the port is still dark


# -- nothing drawn: after the window ------------------------------------------------------------------


@pytest.mark.parametrize("reason", PlayerReason)
def test_each_reason_of_the_players_shows_its_code_once_the_port_has_been_due_that_long(reason):
    """The Player states a reason only once it has lasted; the port is on and due since 07:17."""
    node = playing(DARK)
    node.at(1000).heard(NotDrawn(ONE, ()))
    node.at(60_000 + WINDOW)
    node.heard(NotDrawn(ONE, ({"output": PORT, "reason": reason.value, "since_ms": 60_000},)))
    assert node.card() == (PLAYER_REASON_CODES[reason], "07:18")
    node.heard(NotDrawn(ONE, ()))                              # drawn again
    node.port(LIT)
    assert node.card() is None


def test_a_changed_reason_keeps_the_time():
    node = playing(DARK).at(60_000 + WINDOW)
    for reason in (PlayerReason.NO_PLAN, PlayerReason.WAITING_TO_START):
        node.heard(NotDrawn(ONE, ({"output": PORT, "reason": reason.value, "since_ms": 60_000},)))
        assert node.card() == (PLAYER_REASON_CODES[reason], "07:18")


@pytest.mark.parametrize(("why", "code"), [
    (NotHandedOff.NO_FRAME, "no_frame_placed"), (NotHandedOff.NO_RUN, "screen_not_told"), (None, "nothing_to_show")])
def test_each_reason_of_the_ports_shows_its_code_after_the_window(why, code):
    node = playing().at(60_000)
    node.port(replace(DARK, not_handed_off=why))
    assert node.at(60_000 + WINDOW - 1).card() is None         # a healthy start shows nothing
    assert node.at(60_000 + WINDOW).card() == (code, "07:18")
    node.port(LIT)
    assert node.card() is None


def test_a_changed_reason_of_the_ports_keeps_its_time():
    node = playing(replace(DARK, not_handed_off=NotHandedOff.NO_RUN)).at(WINDOW)
    assert node.card() == ("screen_not_told", "07:17")
    node.port(DARK)
    assert node.card() == ("nothing_to_show", "07:17")


def test_drawn_again_inside_the_window_starts_it_over():
    node = playing(DARK).at(WINDOW - 1)
    node.port(LIT)
    node.at(WINDOW).port(DARK)
    assert node.at(2 * WINDOW - 1).card() is None
    assert node.at(2 * WINDOW).card() == ("nothing_to_show", "07:19")


@pytest.mark.parametrize("dark", [replace(DARK, off=True), replace(LIT, off=True),
                                  replace(DARK, connected=False, picture_size=None),
                                  replace(DARK, connected=None, picture_size=None)],
                         ids=["off", "off behind a picture", "unplugged", "not known"])
def test_dark_on_purpose_or_with_no_screen_shows_no_card_and_the_window_starts_over(dark):
    """Off and unplugged clear a card; lit again, the port's window and the Frame's both count anew."""
    node = playing(DARK)
    late = NotDrawn(ONE, ({"output": PORT, "reason": "no_plan", "since_ms": 0},))
    node.at(WINDOW).heard(late)
    assert node.card() == ("frame_no_plan", "07:17")
    node.port(dark)
    assert node.card() is None and node.at(10 * WINDOW).card() is None
    node.port(DARK)
    assert node.at(11 * WINDOW - 1).card() is None
    assert node.at(11 * WINDOW).card() == ("frame_no_plan", "07:37")


# -- the one order ----------------------------------------------------------------------------------


def test_the_player_comes_before_the_port_and_the_port_before_the_frame():
    """Mutation probe: the last explanation -> nothing_to_show or the Frame's reason wins."""
    node = playing(DARK)
    late = NotDrawn(ONE, ({"output": PORT, "reason": "no_plan", "since_ms": 0},))
    node.at(WINDOW).heard(late)
    assert node.card() == ("frame_no_plan", "07:17")                       # before nothing_to_show
    node.port(replace(DARK, not_handed_off=NotHandedOff.NO_FRAME))
    assert node.card() == ("no_frame_placed", "07:17")
    node.player.judge.descriptors(ONE, 1020, 1024, node.now)
    node.read()
    assert node.card() == ("app_descriptor_limit", "07:19")
    node.heard(Unanswered(ONE))
    assert node.at(WINDOW + UNANSWERED_WINDOW_MS).card() == ("app_unresponsive", "07:19")
    node.ends()
    assert node.at(WINDOW + UNANSWERED_WINDOW_MS + ENDED_WINDOW_MS).card() == ("app_absent", "07:19")


def test_a_dead_runs_reasons_go_with_it():
    node = playing(DARK)
    node.at(WINDOW).heard(NotDrawn(ONE, ({"output": PORT, "reason": "no_plan", "since_ms": 0},)))
    node.starts(TWO)
    assert node.card() == ("nothing_to_show", "07:17")


def test_each_port_has_its_own_card():
    node = playing(DARK, replace(LIT, output_id=OTHER), replace(DARK, output_id="Virtual-1", connected=False))
    node.at(WINDOW)
    assert (node.card(), node.card(OTHER), node.card("Virtual-1")) == (("nothing_to_show", "07:17"), None, None)
    assert [one.output for one in node.instructions()] == [PORT, OTHER]       # connected ones alone


def test_before_anything_is_stated_there_is_nothing_to_show():
    chooser = CardChooser(FAULTS)
    assert chooser.instructions(0, wall_ms=0) == () and chooser.cards() == {}
    said = port_says(DARK, PortTimes(0, 0), WINDOW)
    chooser.ports(snapshot((PORT, said)))                       # the broker not read yet: the port alone
    assert chooser.cards()[PORT].code == "nothing_to_show"


# -- the lines, the time and the serial ----------------------------------------------------------------


def test_the_card_time_is_hours_and_minutes_in_the_nodes_zone():
    at = int(datetime.datetime(2026, 10, 20, 7, 17, 59, tzinfo=datetime.UTC).timestamp())
    assert card_time(at, datetime.UTC) == "07:17"
    assert card_time(at, datetime.timezone(datetime.timedelta(hours=-7))) == "00:17"
    assert evidence_wall_s(since_ms=1_000, now_ms=61_000, wall_ms=1_700_000_060_500) == 1_700_000_000


def test_the_wall_clock_set_meanwhile_moves_the_cards_time():
    """The statement's time is on the running clock, so a wall clock the time client sets is followed."""
    node = playing(DARK).at(WINDOW)
    (before,) = node.instructions()
    (after,) = node.chooser.instructions(WINDOW, wall_ms=WALL_AT_0 + WINDOW + 3_600_000, zone=datetime.UTC)
    assert before.lines[0].endswith("07:17") and after.lines[0].endswith("08:17") and after.serial > before.serial


def test_a_code_with_no_time_shows_the_first_time_it_was_seen():
    chooser = CardChooser(FAULTS)
    chooser.ports(snapshot((PORT, port_says(LIT, PortTimes(0), 0))))
    chooser.player(stated("stopped", ONE.document()))

    def lines(now):
        return chooser.instructions(now, wall_ms=WALL_AT_0 + now, zone=datetime.UTC)[0].lines[0]

    assert lines(60_000).endswith("07:18") and lines(600_000).endswith("07:18")
    chooser.player(stated("not_responding", ONE.document()))            # another code: its own first sight
    assert lines(660_000).endswith("07:28")


def test_a_time_ahead_of_the_choosers_clock_is_taken_as_now():
    chooser = CardChooser(FAULTS)
    chooser.ports(snapshot((PORT, port_says(LIT, PortTimes(0), 0))))
    chooser.player(stated("stopped", ONE.document(), since=600_000))
    assert chooser.instructions(0, wall_ms=WALL_AT_0, zone=datetime.UTC)[0].lines[0].endswith("07:17")


def test_the_serial_rises_on_every_change_of_a_card_and_only_then():
    node = playing(DARK, replace(LIT, output_id=OTHER))
    first = {one.output: one.serial for one in node.instructions()}
    assert len(set(first.values())) == 2
    assert {one.output: one.serial for one in node.at(WINDOW - 1).instructions()} == first
    shown = {one.output: one for one in node.at(WINDOW).instructions()}
    assert shown[PORT].serial > max(first.values()) and shown[OTHER].serial == first[OTHER]
    assert node.at(WINDOW + 5000).instructions() == tuple(shown.values())
    node.port(replace(LIT))
    cleared = {one.output: one for one in node.instructions()}
    assert cleared[PORT].serial > shown[PORT].serial and (cleared[PORT].tint, cleared[PORT].lines) == (False, ("", ""))


def test_every_line_fits_the_overlays_language():
    for code, fault in FAULTS.items():
        assert len(f"{fault.household_line} · since 00:00") <= MAX_TEXT and len(f"{code} · Output {PORT}") <= MAX_TEXT


# -- what the overlay client presented, and the status answer ----------------------------------------


def test_a_presented_serial_is_kept_once_and_only_one_that_was_projected():
    node = playing(DARK).at(WINDOW)
    (instruction,) = node.instructions()

    def say(output, serial, now):
        return node.chooser.presented(PresentedReport(output, serial), now)

    assert say(PORT, instruction.serial + 1, 5) is False and say(OTHER, instruction.serial, 5) is False
    assert say(PORT, instruction.serial, WINDOW) is True and say(PORT, instruction.serial, WINDOW + 1) is False
    assert node.chooser.status(WINDOW + 7)["presented"] == [{"output": PORT, "serial": instruction.serial, "age_ms": 7}]


def test_the_status_names_the_card_whose_statement_it_is_and_since_when():
    node = playing(DARK, replace(LIT, output_id=OTHER)).at(WINDOW)
    assert node.chooser.status(WINDOW)["ports"] == [
        {"output": PORT, "card": "nothing_to_show", "layer": FaultLayer.PORT.value, "reason": None, "since_ms": 0},
        {"output": OTHER, "card": None, "layer": None, "reason": None, "since_ms": None}]
    node.port(replace(DARK, not_handed_off=NotHandedOff.NO_FRAME))
    assert node.chooser.status(WINDOW)["ports"][0]["reason"] == PortReason.NO_FRAME_PLACED.value


# -- what it refuses --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Not:
    """An entry with one field other than the contract's."""
    field: str
    value: object


GOOD = {"output_id": PORT, "connection": "connected", "picture": "nothing", "why_nothing": None, "due_ms": 0,
        "nothing_ms": 0}


@pytest.mark.parametrize("value", [
    None, {}, "x", [1], [{key: GOOD[key] for key in list(GOOD)[1:]}], [{**GOOD, "more": 1}], [GOOD, GOOD],
    [{**GOOD, "output_id": f"V{index}"} for index in range(MAX_PORTS + 1)],
    *([{**GOOD, one.field: one.value}] for one in (
        Not("output_id", ""), Not("output_id", "O" * (MAX_TEXT + 1)), Not("output_id", 1), Not("connection", "up"),
        Not("connection", ["connected"]), Not("picture", None), Not("why_nothing", "tired"), Not("due_ms", -1),
        Not("due_ms", True), Not("nothing_ms", "0")))])
def test_a_snapshot_that_is_not_the_ports_is_refused_and_changes_nothing(value):
    node = playing(DARK).at(WINDOW)
    with pytest.raises(ValueError, match="^display_snapshot$"):
        node.chooser.ports(value)
    assert node.card() == ("nothing_to_show", "07:17")


@pytest.mark.parametrize("value", [
    None, {}, {**stated("running", ONE.document()), "why": "ended"}, {**stated("running", ONE.document()), "more": "x"},
    {**stated("stopped"), "why": None}, {**stated("stopped"), "why": "tired"}, stated("asleep", ONE.document()),
    stated("running", ONE.document(), "sleepy"), {**stated("stopped"), "run": {"pid": 1}},
    {**stated("stopped"), "notes": "cannot_draw"}, stated("running", ONE.document(), "cannot_draw", "cannot_draw"),
    *(stated("stopped", ONE.document(), since=since) for since in (-1, 1.5, True, "0")),
    stated("stopped", frames=[{"output": PORT, "reason": "no_plan", "since_ms": 0}]),
    stated("running", frames=[{"output": PORT, "reason": "tired", "since_ms": 0}]),
    stated("running", frames=[{"output": PORT, "reason": "no_plan"}]),
    stated("running", frames=[{"output": PORT, "reason": "no_plan", "since_ms": 0}] * 2)])
def test_what_is_not_the_players_statement_is_refused(value):
    with pytest.raises(ValueError, match="^player_stated$"):
        player_stated(value)


def test_a_catalogue_with_a_misnamed_row_is_refused():
    with pytest.raises(ValueError, match="^fault_catalogue$"):
        CardChooser({"other": FAULTS["app_absent"]})
