"""A Frame's status rules (decision 0036), pure: `central/frame_status/policy.py` over hand-built
facts. No database, no clock but the `now` handed in.

One test per row of the decision table, in order: the row's own facts give the row, and with the
row above it also true the row above wins (where the two can hold together; rows 5, 6 and 7 split
one condition, the display wanted off, and each says which side it is). Then the cause table,
exhaustive over contracts/node_faults.py and `PlayerReason`; where each cause is stated; "since when";
the house word; a house problem leaving out the Frames it explains. A Frame's own problem is Central's key
(`Composed.key`), never served.

Mutation probes: swap two adjacent rows of `ROWS` (rows 3 and 4, or 11 and 12) -> that row's
precedence test fails; drop a row of `CAUSES` -> the exhaustiveness test fails; row 4 on a linked Node,
row 6 without the Disconnected case, the preparing or enrolment step out of row 10 -> that row's fails;
PLAYER and PORT swapped in `_place`, since kept by the whole key, row 5 before row 7 -> each its own test.
"""
from __future__ import annotations

import typing

import pytest

from central.central_errors.views import FrameClear, FrameImpeded
from central.displays.model import Readiness
from central.displays.views import InForceView
from central.everyday.model import AskedAction, AskState
from central.everyday.ports import AskFact, LayerOrigin, Showing, ShownPhoto
from central.fleet.node_bus_presence import NodeReach
from central.frame_status.model import (
    WORST_FIRST,
    Action,
    CentralCause,
    FrameStatus,
    HouseProblemCode,
    LibraryCause,
    LightsCause,
    NodeCause,
    Override,
    OverrideKind,
    ProblemCode,
    ProgressStep,
    Row,
    SceneCause,
    SetupStep,
    StatusWord,
)
from central.frame_status.policy import (
    CAUSES,
    CONTINUATION_LIMIT_SECONDS,
    DISPLAY_PROBLEMS,
    HOUSE_PROBLEM_WORDS,
    NEEDS_ATTENTION,
    ROWS,
    STATED_BY,
    UNKNOWN_CAUSE,
    Composed,
    StatedBy,
    frame_status,
    house_status,
)
from central.frame_status.ports import (
    DisplayPower,
    FrameFacts,
    HouseFacts,
    Hub,
    KeptStatus,
    NodeHearing,
    OnTheWay,
    Picture,
    PlanningTrouble,
    Preparation,
    Reach,
    SourceTrouble,
    StatusKey,
)
from central.frame_status.views import PlayingKind, wall_can
from central.planner import _UNFILLED_CODES
from central.planning_codes import PHOTO_PLANNING_CODES
from central.why.explain import is_resting
from central.why.model import ContentKind
from contracts.fault_order import _PORT_CODES, FaultLayer
from contracts.layers import PlayerReason, PlayerWord, PortConnection, PortReason, frame_showing
from contracts.liveness import SILENT_AFTER_SECONDS
from contracts.models import Layer, Variant
from contracts.node_faults import FAULTS, PLAYER_REASON_CODES
from contracts.node_impeded import Impeded
from contracts.node_output import InForceKind, Power, PowerResult
from contracts.photo_crop import CENTRED
from contracts.room_light import CentralWords

NOW = 100_000.0
PI, PORT = "pi-1", "HDMI-A-1"
REACHABLE = HouseFacts(hub=Hub("reachable"))
HEARD = NodeHearing(reach="online", enrolled_at=NOW - 9000)
JUST_ENROLLED = NodeHearing(reach="online", enrolled_at=NOW - SILENT_AFTER_SECONDS)
RUNNING, STARTING_UP, STOPPED, FROZEN = (PlayerWord.RUNNING, PlayerWord.STARTING_UP, PlayerWord.STOPPED,
                                         PlayerWord.NOT_RESPONDING)
ON = DisplayPower(wanted=Power.ON, because="on-underneath", resting=False, result=None, due_on_at=None)
OFF = DisplayPower(wanted=Power.OFF, because="night-off", resting=True, result=PowerResult.CONFIRMED,
                   due_on_at=NOW + 3600)
SHOWING = Picture(showing=True, continuing_since=None)
BLACK = Picture(showing=False, continuing_since=None)
IMPEDED = FrameImpeded(by=Impeded(frame_id="hall", output_id="HDMI-A-1", grant_id="11111111-2222-4333-8444-555555555555",
                                  lights=("lamp",), words=CentralWords(line1="a", line2="b")))
LIBRARY = SourceTrouble("immich", since=NOW - 700)


def facts(**changes) -> FrameFacts:
    """A Frame that is set up, its Node online, its Player running, its port connected, wanted on and
    showing, with `changes` on top."""
    base = {"frame_id": "hall", "readiness": Readiness.READY, "device_id": PI, "output_id": PORT, "power": ON, "hearing": HEARD,
            "player": RUNNING, "port": PortConnection.CONNECTED, "picture": SHOWING, "impediment": FrameClear(), "wanted": True}
    return FrameFacts(**{**base, **changes})


def composed(house: HouseFacts = REACHABLE, kept: KeptStatus | None = None, **changes) -> Composed:
    return frame_status(facts(**changes), house, NOW, kept)


def status(house: HouseFacts = REACHABLE, kept: KeptStatus | None = None, **changes) -> FrameStatus:
    return composed(house, kept, **changes).status


def problem(house: HouseFacts = REACHABLE, **changes) -> ProblemCode | None:
    """What is wrong, as Central keeps it."""
    return composed(house, **changes).key.problem


def row(house: HouseFacts = REACHABLE, **changes) -> Row:
    return status(house, **changes).because.row


# What makes each row true, on top of the Frame above.
UNBOUND = {"readiness": Readiness.UNBOUND}
HUB_DOWN = HouseFacts(hub=Hub("unreachable", NOW - 300))
ALLOWED = 600.0
INSTALLING = {"on_the_way": OnTheWay(install="restarting", install_since=NOW - 30, restart_allowed_seconds=ALLOWED)}
LINK_DOWN = {"hearing": NodeHearing(reach="offline", enrolled_at=NOW - 9000), "player": None,
             "port": None}
RESTING = {"power": OFF}
APP_GONE = {"player": STOPPED, "dark": "app_absent"}
DID_NOT_ANSWER = {"power": DisplayPower(wanted=Power.OFF, because="night-off", resting=False,
                                        result=PowerResult.DID_NOT_ANSWER, due_on_at=NOW + 3600)}
BLACKED = {"impediment": IMPEDED}
UNPLUGGED = {"port": PortConnection.DISCONNECTED}
NOT_ON_SCREEN = {"picture": BLACK}
UNFILLED = {"unfilled": True}
NO_REPORT = {"picture": None}
PORT_OFF = {"port_off": True}


def test_the_table_has_the_records_thirteen_rows_and_nothing_wanted_in_order():
    """Decision 0036's thirteen, and the one it lacked, before row 10: a black Frame nothing is to play on."""
    assert [name for name, _ in ROWS] == list(Row) and len(ROWS) == 14
    assert list(Row).index(Row.NOTHING_WANTED) + 1 == list(Row).index(Row.NOT_ON_SCREEN) == 10


def test_row_1_a_frame_not_set_up_has_no_word_but_its_setup_step():
    for readiness, step in ((Readiness.UNBOUND, SetupStep.NEEDS_A_PI),
                            (Readiness.DISPLAY_CHANGED, SetupStep.DISPLAY_CHANGED),
                            (Readiness.POSITION_NEEDED, SetupStep.CHECK_POSITION)):
        found = status(readiness=readiness)
        assert (found.word, found.setup, found.because.row, found.cause_at) == (None, step, Row.SETUP, None)
        assert problem(readiness=readiness) is None
    assert status().setup is None


def test_row_2_central_cannot_hear_is_cant_tell_and_row_1_wins_over_it():
    found = status(HUB_DOWN)
    assert (found.word, found.because.row, found.since) == (StatusWord.CANT_TELL, Row.CENTRAL_CANT_HEAR, NOW)
    assert problem(HUB_DOWN) is ProblemCode.HUB_UNREACHABLE
    stopped = HouseFacts(hub=Hub("worker_stopped"))
    assert (problem(stopped), status(stopped).since) == (ProblemCode.WORKER_STOPPED, NOW)
    assert row(HouseFacts(hub=Hub("no_hub"))) is Row.SHOWING      # no hub at all is not a hub that is down
    assert row(HUB_DOWN, **UNBOUND) is Row.SETUP


def test_row_3_something_on_the_way_is_getting_ready_with_its_step_and_row_2_wins_over_it():
    found = status(**INSTALLING)
    assert (found.word, found.because.row, found.cause_at) == (StatusWord.GETTING_READY, Row.ON_THE_WAY, None)
    assert found.progress.step is ProgressStep.INSTALL_RESTARTING
    # Whether a reboot is in progress is its owner's rule (tests/test_pi_reboot_progress.py), taken as served.
    assert status(on_the_way=OnTheWay(rebooting=True)).progress.step is ProgressStep.REBOOTING
    assert row(on_the_way=OnTheWay(rebooting=False)) is Row.SHOWING
    assert row(HUB_DOWN, **INSTALLING) is Row.CENTRAL_CANT_HEAR


def test_row_3_a_player_starting_up_is_getting_ready_whatever_else_is_said():
    """A Restart, or the Node's own start: the port may be dark past its time, its cable may be out, and
    the last run's report may stand."""
    for changes in ({}, NOT_ON_SCREEN, NO_REPORT, BLACKED, RESTING, UNPLUGGED, {"dark": "no_frame_placed"}):
        found = status(player=STARTING_UP, **changes)
        assert (found.word, found.because.row, found.progress.step, found.cause_at) == (
            StatusWord.GETTING_READY, Row.ON_THE_WAY, ProgressStep.STARTING, None), changes


def test_row_3_a_player_that_just_enrolled_is_getting_ready_while_nothing_is_said():
    """No picture, no dark code and no dead Player, and only for the time it may take."""
    for player in (None, RUNNING, PlayerWord.CANT_TELL):
        found = status(hearing=JUST_ENROLLED, player=player, **NO_REPORT)
        assert (found.because.row, found.progress.step) == (Row.ON_THE_WAY, ProgressStep.STARTING)
    late = NodeHearing(reach="online", enrolled_at=NOW - SILENT_AFTER_SECONDS - 1)
    assert row(hearing=late, **NO_REPORT) is Row.NOTHING_KNOWN
    assert row(hearing=JUST_ENROLLED) is Row.SHOWING                                # it shows already
    assert row(hearing=JUST_ENROLLED, picture=None, **APP_GONE) is Row.DARK
    assert row(hearing=JUST_ENROLLED, picture=None, player=STOPPED) is Row.DARK
    assert row(hearing=JUST_ENROLLED, picture=None, player=FROZEN) is Row.NOTHING_KNOWN


def test_row_3_an_install_is_on_the_way_only_while_it_restarts_the_pi_and_only_for_the_time_allowed():
    """An install has a ceiling as a reboot has, and `downloading` is Central's fetch: nothing has
    happened on the Pi, so the Frame keeps its own word and a fault on it is still said."""
    downloading = OnTheWay(install="downloading", install_since=NOW - 30)
    assert row(on_the_way=downloading) is Row.SHOWING
    assert status(on_the_way=downloading, **APP_GONE).word is StatusWord.NOT_SHOWING
    at_the_limit = OnTheWay(install="restarting", install_since=NOW - ALLOWED,
                            restart_allowed_seconds=ALLOWED)
    assert row(on_the_way=at_the_limit) is Row.ON_THE_WAY
    late = OnTheWay(install="restarting", install_since=NOW - ALLOWED - 1, restart_allowed_seconds=ALLOWED)
    assert row(on_the_way=late) is Row.SHOWING
    assert row(on_the_way=OnTheWay(install="restarting", restart_allowed_seconds=ALLOWED)) is Row.SHOWING      # no beginning known: no end either
    # The Pi never came back from the install's restart: Can't tell (U6), not Getting ready for days.
    gone = NodeHearing(reach="offline", enrolled_at=0)
    lost = status(on_the_way=OnTheWay(install="restarting", install_since=NOW - 86_400,
                                        restart_allowed_seconds=ALLOWED), hearing=gone)
    assert (lost.word, lost.because.row) == (StatusWord.CANT_TELL, Row.PI_NOT_HEARD)


def test_row_4_a_node_central_does_not_reach_is_cant_tell_at_once_and_row_3_wins_over_it():
    found = status(**LINK_DOWN)
    assert (found.word, found.because.row) == (StatusWord.CANT_TELL, Row.PI_NOT_HEARD)
    assert (problem(**LINK_DOWN), found.since) == (ProblemCode.PI_NOT_LINKED, NOW)
    assert row(**LINK_DOWN, **INSTALLING) is Row.ON_THE_WAY
    just = NodeHearing(reach="offline", enrolled_at=NOW)
    assert row(hearing=just, player=None, port=None, **NO_REPORT) is Row.ON_THE_WAY


def test_row_4_is_never_a_node_nobody_looked_at():
    """Central never looked, or its own side is down: nothing is known of the Frame, and nobody says the
    Node cannot be reached. The Player's last report says nothing either."""
    unread = NodeHearing(reach="cant_tell", enrolled_at=NOW - 9000)
    found = status(hearing=unread, player=None, port=None)
    assert (found.word, found.because.row) == (StatusWord.CANT_TELL, Row.NOTHING_KNOWN)
    assert problem(hearing=unread, player=None, port=None) is ProblemCode.NO_REPORT
    assert found.since == NOW         # not since a report that says nothing now
    assert row(hearing=None, player=None, port=None) is Row.NOTHING_KNOWN


def test_the_reach_is_the_one_presence_judges():
    assert typing.get_args(Reach) == typing.get_args(NodeReach)


def test_row_5_a_display_off_on_purpose_is_resting_and_row_4_wins_over_it():
    found = status(**RESTING)
    assert (found.word, found.because.row, found.cause_at) == (StatusWord.RESTING, Row.RESTING, None)
    assert (found.because.power, found.because.until) == ("night-off", NOW + 3600)
    # A cause that ends by itself is not something wrong: still Resting.
    assert row(**RESTING, dark=PLAYER_REASON_CODES[PlayerReason.WAITING_TO_START]) is Row.RESTING
    assert row(**RESTING, **LINK_DOWN) is Row.PI_NOT_HEARD
    # A screen known to drop its signal when off: nobody can tell whether the cable is there (`cable_word`).
    assert row(**RESTING, port=PortConnection.CANT_TELL) is Row.RESTING


def test_row_5_a_port_that_is_off_on_purpose_is_resting_before_its_result_and_while_it_turns_on():
    """Bench finding: at 22:00 and at 07:00 the Frame read Can't tell for some seconds. The port says it
    is off on purpose; the Player's last report stands, and no result was heard yet."""
    unheard = DisplayPower(wanted=Power.OFF, because="night-off", resting=False, result=None, due_on_at=NOW + 3600)
    by_night = status(power=unheard, **PORT_OFF)
    assert (by_night.word, by_night.because.row, by_night.because.power, by_night.because.until) == (
        StatusWord.RESTING, Row.RESTING, "night-off", NOW + 3600)
    turning_on = status(**PORT_OFF)                           # wanted on, its screen not on yet
    assert (turning_on.word, turning_on.because.row, turning_on.because.power, turning_on.because.until) == (
        StatusWord.RESTING, Row.RESTING, None, None)
    assert row(**PORT_OFF, power=None) is Row.RESTING
    # Something wrong is said all the same; a cause that ends by itself is not.
    for wrong, dark in ((APP_GONE, Row.DARK), (BLACKED, Row.CENTRAL_BLACKS), (NOT_ON_SCREEN, Row.NOT_ON_SCREEN)):
        assert row(**PORT_OFF, **wrong) is dark
    assert row(**PORT_OFF, **NOT_ON_SCREEN, hearing=JUST_ENROLLED) is Row.RESTING
    assert row(**PORT_OFF, **LINK_DOWN) is Row.PI_NOT_HEARD


@pytest.mark.parametrize("result", DISPLAY_PROBLEMS)
def test_row_7_wins_over_a_port_that_states_it_is_off(result):
    """A display that did not answer, or shows another input, is said though its signal is off."""
    stayed = DisplayPower(wanted=Power.OFF, because="night-off", resting=False, result=result, due_on_at=NOW + 3600)
    assert row(power=stayed, **PORT_OFF) is Row.DISPLAY_STAYED_ON


@pytest.mark.parametrize("wrong", [APP_GONE, BLACKED, NOT_ON_SCREEN, UNPLUGGED])
def test_row_6_a_failure_during_intended_darkness_needs_a_look_until_the_display_is_due_on(wrong):
    """Finding F1: Needs a look with the failing row's problem, and "Won't show at ..."; once the
    display is wanted on, the same facts are Not showing. Without the failure it is row 5."""
    found = status(**RESTING, **wrong)
    lit = status(**wrong)
    assert (found.word, found.because.row, found.because.until) == (StatusWord.NEEDS_A_LOOK, Row.WONT_SHOW, NOW + 3600)
    assert lit.word is StatusWord.NOT_SHOWING and lit.because.row in (Row.DARK, Row.CENTRAL_BLACKS, Row.NOT_ON_SCREEN)
    assert found.cause_at == lit.cause_at and problem(**RESTING, **wrong) is problem(**wrong) is not None
    assert row(**RESTING) is Row.RESTING


@pytest.mark.parametrize("result", [None, PowerResult.DID_NOT_ANSWER])
def test_row_6_a_display_that_is_gone_is_said_at_night_though_nothing_could_be_carried_out(result):
    """Before row 7: a display that is not there did not refuse to answer."""
    gone = DisplayPower(wanted=Power.OFF, because="night-off", resting=False, result=result, due_on_at=NOW + 3600)
    found = status(power=gone, **UNPLUGGED)
    assert (found.word, found.because.row, found.because.until) == (StatusWord.NEEDS_A_LOOK, Row.WONT_SHOW, NOW + 3600)
    assert problem(power=gone, **UNPLUGGED) is ProblemCode.DISPLAY_DISCONNECTED
    assert row(power=gone, port=PortConnection.CANT_TELL) is (Row.SHOWING if result is None else Row.DISPLAY_STAYED_ON)


@pytest.mark.parametrize("ready", [{"hearing": JUST_ENROLLED}, {"preparation": Preparation(17, 0, 0)}])
def test_what_ends_by_itself_never_spoils_resting(ready):
    assert row(**NOT_ON_SCREEN, **ready) is Row.NOT_ON_SCREEN
    assert row(**RESTING, **NOT_ON_SCREEN, **ready) is Row.RESTING


def test_row_7_a_display_that_stayed_on_needs_a_look_before_rows_8_to_10():
    found = status(**DID_NOT_ANSWER)
    assert (found.word, found.because.row) == (StatusWord.NEEDS_A_LOOK, Row.DISPLAY_STAYED_ON)
    assert problem(**DID_NOT_ANSWER) is ProblemCode.DISPLAY_DID_NOT_ANSWER
    other = DisplayPower(wanted=Power.OFF, because="hold", resting=False, result=PowerResult.ANOTHER_INPUT, due_on_at=None)
    assert problem(power=other) is ProblemCode.DISPLAY_ANOTHER_INPUT
    assert row(**DID_NOT_ANSWER, **APP_GONE) is Row.DISPLAY_STAYED_ON
    # The Pi has not answered the latest change yet: no display problem, the rows below speak.
    unanswered = DisplayPower(wanted=Power.OFF, because="night-off", resting=False, result=None, due_on_at=None)
    assert row(power=unanswered) is Row.SHOWING
    # Wanted on, a result alone is nothing: the row is about a display that should be off.
    on = DisplayPower(wanted=Power.ON, because="on-underneath", resting=False, result=PowerResult.DID_NOT_ANSWER,
                      due_on_at=None)
    assert row(power=on) is Row.SHOWING


def test_the_display_problems_are_the_results_the_resting_rule_refuses():
    """Row 7 names what central/why/explain.py's Resting rule judges: the two cannot drift."""
    off = InForceView(kind=InForceKind.TIMETABLE, power=Power.OFF, request_id=None, remaining_seconds=None, since=None)
    assert {result for result in PowerResult if not is_resting(Power.OFF, off, result)} == set(DISPLAY_PROBLEMS)


def test_row_8_a_dark_verdict_is_not_showing_by_its_cause_and_row_7_wins_over_it():
    found = status(**APP_GONE)
    assert (found.word, found.because.row) == (StatusWord.NOT_SHOWING, Row.DARK)
    assert problem(**APP_GONE) is ProblemCode.APP_ABSENT
    assert row(**APP_GONE, picture=SHOWING) is Row.DARK          # the verdict holds whatever the app still reports
    assert row(**{**APP_GONE, **DID_NOT_ANSWER}) is Row.DISPLAY_STAYED_ON


def test_row_8_takes_a_stopped_player_first_then_the_code_then_a_port_with_no_screen():
    """Acceptance 2: at the next read, whatever the last run reported and whatever the port says."""
    for dark in (None, "screen_not_told", "app_absent"):
        for port in (None, *PortConnection):
            found = composed(player=STOPPED, dark=dark, port=port)
            assert (found.key.row, found.key.problem, found.status.cause_at) == (
                Row.DARK, ProblemCode.APP_ABSENT, NodeCause(device_id=PI, part="player"))
    assert problem(player=FROZEN, dark="app_unresponsive", **UNPLUGGED) is ProblemCode.APP_UNRESPONSIVE
    unplugged = status(**UNPLUGGED)
    assert (unplugged.word, unplugged.because.row) == (StatusWord.NOT_SHOWING, Row.DARK)
    assert problem(**UNPLUGGED) is ProblemCode.DISPLAY_DISCONNECTED


def test_a_player_that_could_not_be_prepared_is_the_nodes_to_state():
    """contracts/fault_order.py: a Player not prepared is the Node's fault, and the Node's section holds the
    failed start, its numbers and Reboot: Find the cause lands there, not on the Player's "See Node"."""
    found = composed(player=STOPPED, player_unprepared=True, dark="app_absent")
    assert (found.key.row, found.key.problem, found.status.cause_at) == (
        Row.DARK, ProblemCode.APP_ABSENT, NodeCause(device_id=PI, part="node"))


def test_row_9_central_blacking_the_frame_is_not_showing_and_row_8_wins_over_it():
    found = status(**BLACKED)
    assert (found.word, found.because.row) == (StatusWord.NOT_SHOWING, Row.CENTRAL_BLACKS)
    assert problem(**BLACKED) is ProblemCode.CENTRAL_BLACKS
    assert row(**BLACKED, **APP_GONE) is Row.DARK
    # An ended or a silent run cannot take its report back: what it last said counts only while it runs.
    assert row(**BLACKED, player=FROZEN) is Row.NOTHING_KNOWN
    assert row(**BLACKED, player=None) is Row.NOTHING_KNOWN


def test_row_10_a_picture_not_on_screen_is_not_showing_and_row_9_wins_over_it():
    found = status(**NOT_ON_SCREEN)
    assert (found.word, found.because.row) == (StatusWord.NOT_SHOWING, Row.NOT_ON_SCREEN)
    assert problem(**NOT_ON_SCREEN) is ProblemCode.PICTURE_NOT_ON_SCREEN
    assert row(**NOT_ON_SCREEN, **BLACKED) is Row.CENTRAL_BLACKS
    for player in (None, FROZEN, PlayerWord.CANT_TELL):
        assert row(**NOT_ON_SCREEN, player=player) is Row.NOTHING_KNOWN
        assert row(**NOT_ON_SCREEN, player=player, wanted=False) is Row.NOTHING_KNOWN


def test_row_10_a_player_that_just_enrolled_or_prepares_photos_is_getting_ready():
    starting = status(**NOT_ON_SCREEN, hearing=JUST_ENROLLED)
    assert (starting.word, starting.because.row, starting.cause_at, starting.progress.step) == (
        StatusWord.GETTING_READY, Row.NOT_ON_SCREEN, None, ProgressStep.STARTING)
    preparing = status(**NOT_ON_SCREEN, preparation=Preparation(planned=17, prepared=0, failed=0))
    assert (preparing.word, preparing.because.row, preparing.cause_at) == (StatusWord.GETTING_READY, Row.NOT_ON_SCREEN, None)
    assert (preparing.progress.step, preparing.progress.done, preparing.progress.total) == (
        ProgressStep.PREPARING_PHOTOS, 0, 17)
    assert problem(**NOT_ON_SCREEN, preparation=Preparation(planned=17, prepared=0, failed=1)) is (
        ProblemCode.PICTURE_NOT_ON_SCREEN)


def test_a_black_frame_nothing_is_to_play_on_is_resting_never_a_failure():
    """No Scene targets the Frame now, or its Scene blacks it: the Player draws nothing and states
    no cause, on purpose. Dark on purpose is Resting; a verdict or Central's error still speaks first."""
    found = status(**NOT_ON_SCREEN, wanted=False)
    assert (found.word, found.because.row, found.cause_at, found.progress) == (
        StatusWord.RESTING, Row.NOTHING_WANTED, None, None)
    assert house_status((found,), REACHABLE, NOW, NAMES).word == "all-good"
    assert row(**NOT_ON_SCREEN, **APP_GONE, wanted=False) is Row.DARK
    assert row(**NOT_ON_SCREEN, **BLACKED, wanted=False) is Row.CENTRAL_BLACKS
    # Under Night off it is plain Resting (row 5), not "Won't show at 07:00" every night.
    assert row(**NOT_ON_SCREEN, **RESTING, wanted=False) is Row.RESTING
    # A picture on screen is Showing whatever is wanted; no report at all is still Can't tell.
    assert row(wanted=False) is Row.SHOWING
    assert row(picture=None, wanted=False) is Row.NOTHING_KNOWN


def test_row_11_showing_with_trouble_needs_a_look_by_cause_and_row_10_wins_over_it():
    found = status(**UNFILLED)
    assert (found.word, found.because.row) == (StatusWord.NEEDS_A_LOOK, Row.SHOWING_WITH_TROUBLE)
    assert problem(**UNFILLED) is ProblemCode.NO_PHOTO_PLACED
    long = Picture(showing=True, continuing_since=NOW - CONTINUATION_LIMIT_SECONDS - 1)
    for changes, code in (
            ({"planning": (PlanningTrouble("no_photo_free", "evenings", NOW - 50),)}, ProblemCode.PLANNING_ISSUE),
            ({"planning": (PlanningTrouble("source_empty", None, None),)}, ProblemCode.SOURCE_TROUBLE),
            ({"planning": (PlanningTrouble("a_code_of_tomorrow", None, None),)}, ProblemCode.PLANNING_ISSUE),
            ({"sources": (LIBRARY,)}, ProblemCode.LIBRARY_NEEDS_A_LOOK), ({"picture": long}, ProblemCode.CONTINUING_PAST_LIMIT)):
        assert (row(**changes), problem(**changes)) == (Row.SHOWING_WITH_TROUBLE, code)
    within = Picture(showing=True, continuing_since=NOW - CONTINUATION_LIMIT_SECONDS)
    assert row(picture=within) is Row.SHOWING
    # The same trouble on a Frame whose picture is not on screen: row 10 speaks.
    assert row(**UNFILLED, **NOT_ON_SCREEN) is Row.NOT_ON_SCREEN


def test_row_12_showing_for_centrals_generation_is_showing_and_row_11_wins_over_it():
    found = status()
    assert (found.word, found.because.row, found.cause_at, found.progress) == (StatusWord.SHOWING, Row.SHOWING, None, None)
    assert row(**UNFILLED) is Row.SHOWING_WITH_TROUBLE


@pytest.mark.parametrize("player", [*PlayerWord, None])
@pytest.mark.parametrize("port", [*PortConnection, None])
@pytest.mark.parametrize("picture", [SHOWING, BLACK, None])
@pytest.mark.parametrize("trouble", [{}, UNFILLED])
@pytest.mark.parametrize("off", [True, False])
def test_a_frame_reads_as_playing_exactly_when_any_reader_of_its_node_would_say_so(player, port, picture, trouble, off):
    """Home and Home Assistant's Showing hold one truth (contracts/layers.py `frame_showing`)."""
    showing = frame_showing(None if picture is None else picture.showing, player=player, port=port,
                            why_nothing=PortReason.OFF_ON_PURPOSE if off else None)
    word = status(player=player, port=port, picture=picture, port_off=off, **trouble).word
    assert (word in (StatusWord.SHOWING, StatusWord.NEEDS_A_LOOK)) == (showing is True)


def test_row_13_nothing_known_is_cant_tell_since_then():
    found = status(**NO_REPORT)
    assert (found.word, found.because.row, found.since) == (StatusWord.CANT_TELL, Row.NOTHING_KNOWN, NOW)
    assert problem(**NO_REPORT) is ProblemCode.NO_REPORT
    # A Node that states no Player (an older release): what it reported says nothing of now.
    assert row(player=None, port=None) is Row.NOTHING_KNOWN


# --- The cause table ----------------------------------------------------------------------------

# The two notes that stand beside a drawn picture: the wall never goes dark for them.
NEVER_DARK = {"software_renderer", "app_resource_exhausted"}


def test_the_cause_table_has_a_row_for_every_code_the_wall_can_go_dark_by():
    """A new code without a row fails here. Mutation probe: drop any row of CAUSES."""
    assert set(CAUSES) == set(FAULTS) - NEVER_DARK
    assert {PLAYER_REASON_CODES[reason] for reason in PlayerReason} <= set(CAUSES)


def test_decision_0036s_cause_table_row_by_row():
    ends_by_itself, no_photo = "frame_not_started", "frame_no_content"
    for code in set(CAUSES) - {ends_by_itself, no_photo}:
        assert status(dark=code).word is StatusWord.NOT_SHOWING, code
    assert status(dark=no_photo).word is StatusWord.NEEDS_A_LOOK
    started = composed(dark=ends_by_itself)
    assert (started.status.word, started.key.problem, started.status.progress.step) == (
        StatusWord.GETTING_READY, None, ProgressStep.WAITING_TO_START)


@pytest.mark.parametrize(("code", "wrong"), [
    ("frame_no_photo", ProblemCode.PHOTO_NOT_ARRIVED), ("nothing_to_show", ProblemCode.DARK_UNKNOWN),
    ("screen_not_told", ProblemCode.APP_ABSENT)])
def test_a_cause_the_wall_names_is_said_also_while_photos_are_being_prepared(code, wrong):
    """Acceptance 7: the card says it too; "0 of 17" without an end hid it."""
    found = composed(dark=code, preparation=Preparation(planned=17, prepared=0, failed=0))
    assert (found.status.word, found.key.problem) == (StatusWord.NOT_SHOWING, wrong)


def test_no_photo_placed_is_getting_ready_while_photos_are_being_prepared_else_needs_a_look():
    """U2's per-Frame progress: the step and its count."""
    code = "frame_no_content"
    being = status(dark=code, preparation=Preparation(planned=5, prepared=2, failed=0))
    assert (being.word, being.cause_at) == (StatusWord.GETTING_READY, None)
    assert (being.progress.step, being.progress.done, being.progress.total) == (ProgressStep.PREPARING_PHOTOS, 2, 5)
    for held in (None, Preparation(0, 0, 0), Preparation(5, 5, 0), Preparation(5, 2, 1)):
        found = composed(dark=code, preparation=held, scene_id="evenings")
        assert (found.status.word, found.key.problem) == (StatusWord.NEEDS_A_LOOK, ProblemCode.NO_PHOTOS)


def test_a_dark_code_the_table_lacks_is_still_not_showing():
    found = composed(dark="a_code_of_tomorrow")
    assert (found.status.word, found.key.problem) == (UNKNOWN_CAUSE.word, ProblemCode.DARK_UNKNOWN) == (
        StatusWord.NOT_SHOWING, ProblemCode.DARK_UNKNOWN)


EVERY_PROBLEM = [
    (HUB_DOWN, {}), (HouseFacts(hub=Hub("worker_stopped")), {}), (REACHABLE, LINK_DOWN), (REACHABLE, {**RESTING, **APP_GONE}),
    (REACHABLE, DID_NOT_ANSWER), (REACHABLE, BLACKED), (REACHABLE, NOT_ON_SCREEN), (REACHABLE, UNFILLED),
    (REACHABLE, {"sources": (LIBRARY,)}), (REACHABLE, UNPLUGGED), (REACHABLE, {**RESTING, **UNPLUGGED}), (REACHABLE, NO_REPORT),
    *((REACHABLE, {"dark": code}) for code in (*CAUSES, "a_code_of_tomorrow")),
]


def test_a_problem_is_kept_exactly_with_a_word_that_needs_a_look():
    for house, changes in EVERY_PROBLEM:
        found = composed(house, **changes)
        assert (found.key.problem is not None) == (found.status.word in NEEDS_ATTENTION), changes
        assert (found.status.progress is not None) <= (found.status.word is StatusWord.GETTING_READY)
        assert (found.key.word, found.key.setup, found.key.row) == (
            found.status.word, found.status.setup, found.status.because.row)


# --- Where a cause is stated --------------------------------------------------------------------

def at(part: str) -> NodeCause:
    return NodeCause(device_id=PI, part=part)


SCENE, CENTRAL = SceneCause(scene_id="evenings"), CentralCause()
PLAYING = {"scene_id": "evenings"}
CANT_TELL_PLAYER = {"player": PlayerWord.CANT_TELL}
# Every code with a problem, and where it is stated (docs: decision 0038, Find the cause).
CAUSE_PLACES = {
    "app_absent": at("player"), "app_unresponsive": at("player"),
    "app_descriptor_limit": at("player"), "frame_no_renderer": at("player"),
    "frame_cannot_draw": at(PORT), "screen_not_told": at(PORT), "frame_no_time": at(PORT), "frame_no_photo": at(PORT),
    "no_frame_placed": CENTRAL, "frame_no_plan": CENTRAL, "frame_no_content": SCENE}
NOT_A_PROBLEM = {"frame_not_started"}                     # it ends by itself: Getting ready
CAUSE_NOT_KNOWN = {"nothing_to_show"}                     # nothing is drawn and no layer knows why
PROBLEM_PLACES = [
    (HUB_DOWN, {}, ProblemCode.HUB_UNREACHABLE, CENTRAL),
    (HouseFacts(hub=Hub("worker_stopped")), {}, ProblemCode.WORKER_STOPPED, CENTRAL),
    (REACHABLE, LINK_DOWN, ProblemCode.PI_NOT_LINKED, at("node")),
    (REACHABLE, DID_NOT_ANSWER, ProblemCode.DISPLAY_DID_NOT_ANSWER, at(PORT)),
    (REACHABLE, UNPLUGGED, ProblemCode.DISPLAY_DISCONNECTED, at(PORT)),
    (REACHABLE, {**RESTING, **UNPLUGGED}, ProblemCode.DISPLAY_DISCONNECTED, at(PORT)),
    (REACHABLE, BLACKED, ProblemCode.CENTRAL_BLACKS, LightsCause()),
    (REACHABLE, UNFILLED, ProblemCode.NO_PHOTO_PLACED, SCENE),
    (REACHABLE, {"sources": (LIBRARY,)}, ProblemCode.LIBRARY_NEEDS_A_LOOK, LibraryCause()),
    (REACHABLE, {"picture": Picture(True, 0.0)}, ProblemCode.CONTINUING_PAST_LIMIT, CENTRAL),
    (REACHABLE, {"planning": (PlanningTrouble("source_empty", "mornings", None),)}, ProblemCode.SOURCE_TROUBLE,
     SceneCause(scene_id="mornings")),
    *((REACHABLE, {"planning": (PlanningTrouble(code, None, None),)}, ProblemCode.PLANNING_ISSUE, SCENE)
      for code in sorted(PHOTO_PLANNING_CODES)),
    (REACHABLE, {"planning": (PlanningTrouble("intent_refused", "evenings", None),)}, ProblemCode.PLANNING_ISSUE, CENTRAL),
    (REACHABLE, {**NO_REPORT, "player": None}, ProblemCode.NO_REPORT, at("node")),
    (REACHABLE, {**NO_REPORT, "player": None, "hearing": NodeHearing(reach="cant_tell", enrolled_at=0)},
     ProblemCode.NO_REPORT, at("node")),
    (REACHABLE, {**NO_REPORT, **CANT_TELL_PLAYER}, ProblemCode.NO_REPORT, at("player")),
    (REACHABLE, NO_REPORT, ProblemCode.NO_REPORT, None),                           # its Player runs: nobody states one
    *((REACHABLE, {**NOT_ON_SCREEN, "at_fault": layer}, ProblemCode.PICTURE_NOT_ON_SCREEN, place) for layer, place in (
        (None, None), (FaultLayer.NODE, at("player")), (FaultLayer.PLAYER, at("player")), (FaultLayer.PORT, at(PORT)),
        (FaultLayer.DISPLAY, at(PORT)), (FaultLayer.FRAME, at(PORT)))),
]


@pytest.mark.parametrize(("house", "changes", "code", "place"), PROBLEM_PLACES)
def test_each_problem_says_where_its_cause_is_stated(house, changes, code, place):
    found = composed(house, **{**PLAYING, **changes})
    assert (found.key.problem, found.status.cause_at) == (code, place)


@pytest.mark.parametrize("code", sorted(CAUSES))
def test_each_code_the_wall_shows_says_where_it_is_stated(code):
    """Two codes of one problem differ: a Player that stopped is the Player's, a port that was not told
    which Player draws is the port's."""
    found = composed(dark=code, **PLAYING)
    assert found.status.cause_at == CAUSE_PLACES.get(code)
    assert (code in CAUSE_PLACES) == (found.key.problem is not None and code not in CAUSE_NOT_KNOWN)


def test_every_problem_code_cause_and_reason_says_where_it_is_stated_or_is_named_as_not_known():
    """Mutation probe: a member added to any of them without its place fails here."""
    assert set(CAUSE_PLACES) | NOT_A_PROBLEM | CAUSE_NOT_KNOWN == set(CAUSES)
    raised = {cause.code for cause in CAUSES.values() if cause.code is not None}
    by_facts = {ProblemCode.NO_REPORT, ProblemCode.PICTURE_NOT_ON_SCREEN, ProblemCode.PLANNING_ISSUE}
    assert raised | by_facts | set(STATED_BY) == set(ProblemCode)
    assert not raised & by_facts and not (raised | by_facts) & set(STATED_BY)
    assert {cause.code for cause in CAUSES.values() if cause.code is not None and cause.stated_by is StatedBy.NOBODY} == {
        ProblemCode.DARK_UNKNOWN}
    named = set(CAUSE_PLACES) | NOT_A_PROBLEM | CAUSE_NOT_KNOWN
    assert {PLAYER_REASON_CODES[reason] for reason in PlayerReason} <= named
    assert set(_PORT_CODES) == set(PortReason)
    assert {reason for reason, code in _PORT_CODES.items() if code not in named} == {PortReason.OFF_ON_PURPOSE}   # Resting


def test_the_photo_planning_codes_are_the_planners():
    assert PHOTO_PLANNING_CODES == set(_UNFILLED_CODES.values())


def test_a_word_with_no_problem_has_no_cause_and_a_node_or_a_scene_not_known_is_not_named():
    for changes in ({}, RESTING, INSTALLING, UNBOUND, {**NOT_ON_SCREEN, "wanted": False}):
        assert status(**changes).cause_at is None
    assert status(**APP_GONE, device_id=None).cause_at is None
    assert status(**UNPLUGGED, output_id=None).cause_at is None
    assert status(**UNFILLED).cause_at == CENTRAL                # no Scene known: Central says it


# --- Since when, the override -------------------------------------------------------------------

def test_since_stands_while_the_word_stands_whatever_its_cause_and_begins_again_with_another_word():
    """Bench finding: every report moved Can't tell's since. Mutation probe: keep it by the whole key."""
    showing = StatusKey(StatusWord.SHOWING, None, Row.SHOWING, None)
    assert status(kept=KeptStatus(showing, NOW - 4000)).since == NOW - 4000
    assert status().since == NOW
    changed = status(kept=KeptStatus(showing, NOW - 4000), **NOT_ON_SCREEN)
    assert changed.since == NOW
    # The same word for another cause has stood all the same: the cause changed, not how long it is dark.
    blacked = StatusKey(StatusWord.NOT_SHOWING, None, Row.CENTRAL_BLACKS, ProblemCode.CENTRAL_BLACKS)
    assert status(kept=KeptStatus(blacked, NOW - 4000), **NOT_ON_SCREEN).since == NOW - 4000
    unread = StatusKey(StatusWord.CANT_TELL, None, Row.NOTHING_KNOWN, ProblemCode.NO_REPORT)
    gone = status(kept=KeptStatus(unread, NOW - 77), **LINK_DOWN)
    assert (gone.because.row, gone.since) == (Row.PI_NOT_HEARD, NOW - 77)
    # The time of the cause is never the word's: the Frame has needed a look for 50 s, the library for 700.
    looked_at = StatusKey(StatusWord.NEEDS_A_LOOK, None, Row.SHOWING_WITH_TROUBLE, ProblemCode.NO_PHOTO_PLACED)
    assert status(kept=KeptStatus(looked_at, NOW - 50), sources=(LIBRARY,)).since == NOW - 50


def test_since_in_setup_is_its_steps():
    waiting = StatusKey(None, SetupStep.NEEDS_A_PI, Row.SETUP, None)
    assert status(kept=KeptStatus(waiting, NOW - 9), **UNBOUND).since == NOW - 9
    assert status(kept=KeptStatus(waiting, NOW - 9), readiness=Readiness.DISPLAY_CHANGED).since == NOW


def test_an_override_rides_on_the_status_and_a_paused_frame_is_showing():
    """Finding F3: a pause is an override on a Frame that reads Showing."""
    pause = Override(kind=OverrideKind.PAUSE, id="p-1", frame_ids=("hall",), until=NOW + 3600)
    found = status(override=pause)
    assert (found.word, found.override) == (StatusWord.SHOWING, pause)


# --- Slice 3: the everyday actions ----------------------------------------------------------------

def _photo_layer(key: str, start: float, end: float, asset: str) -> Layer:
    return Layer(assignment_id=key, run_id="run", output_id="HDMI-A-1", frame_id="hall", binding_generation=1,
                 start=start, end=end, media_origin=start, crop=CENTRED, variant=Variant(
                     asset_id=asset, recipe_id="e" * 64, sha256="a" * 64, size=10, media_type="image/jpeg",
                     width=1920, height=1080))


TURNS = (_photo_layer("a", NOW - 10, NOW + 20, "photo-a"), _photo_layer("b", NOW + 20, NOW + 50, "photo-b"))
ON_SCREEN = Showing(layers=TURNS, origins={layer.assignment_id: LayerOrigin(scene_id="s") for layer in TURNS})
# A Frame that is not answering, each by one layer's own word: its Node out of reach or not read yet,
# its Player not responding, starting up, stopped or not stated.
NOT_ANSWERING = (LINK_DOWN, {"hearing": NodeHearing(reach="cant_tell", enrolled_at=NOW - 9000)}, {"player": FROZEN},
                 {"player": STARTING_UP}, {"player": STOPPED}, {"player": None})


def test_can_follows_the_stay_rule():
    """Skip and Previous are in `can` exactly where central/everyday/policy.py `stays` lets the
    Frame move, and Never show while it shows a photo; nothing without what it shows (the status
    step's reading). A Frame is answering by its layers' own words (decision 0038): its Node online
    and its Player Running. No fix is ever in `can`. Mutation probe: offer Skip without asking `stays`."""
    assert status(showing=ON_SCREEN).can == (Action.NEVER_SHOW, Action.PAUSE, Action.SKIP)
    earlier = Showing(layers=TURNS, origins=ON_SCREEN.origins, history=(
        ShownPhoto("photo-a", "a", NOW - 9), ShownPhoto("photo-z", "z", NOW - 40)))
    assert Action.PREVIOUS in status(showing=earlier).can
    hand = Showing(layers=TURNS, origins={"a": LayerOrigin(scene_id="s", hand_placed=True)})
    assert Action.SKIP not in status(showing=hand).can and Action.NEVER_SHOW in status(showing=hand).can
    for changes in (*NOT_ANSWERING, RESTING, {"picture": Picture(showing=True, continuing_since=NOW - 30)}):
        assert Action.SKIP not in status(showing=ON_SCREEN, **changes).can, changes
    assert Action.SKIP in status(HUB_DOWN, showing=ON_SCREEN).can      # Skip needs no hub
    assert status().can == ()
    assert status(showing=ON_SCREEN, readiness=Readiness.POSITION_NEEDED).can == ()


def test_a_frame_names_the_photo_it_shows():
    """`photo` is the photo drawn now, what the console's Never show sends; none in setup, with
    nothing drawn, or without what it shows. Mutation probe: name the next turn's photo."""
    assert status(showing=ON_SCREEN).photo == "photo-a"
    assert status(showing=Showing()).photo is None
    assert status().photo is None
    assert status(showing=ON_SCREEN, readiness=Readiness.POSITION_NEEDED).photo is None


def test_a_walls_can_is_any_of_its_frames():
    moving = status(showing=ON_SCREEN)
    still = status(showing=Showing())
    assert wall_can((moving, still)) == (Action.SKIP,)
    assert wall_can((still,)) == ()


def test_asked_is_reported_while_its_cover_shows():
    fact = AskFact(action=AskedAction.SKIP, request_id="r", at=NOW - 1, until=NOW + 29)
    asked = status(showing=Showing(layers=TURNS, asked=fact)).asked
    assert (asked.action, asked.state) == (AskedAction.SKIP, AskState.REQUESTED)
    done = AskFact(action=AskedAction.SKIP, request_id="r", at=NOW - 1, until=NOW + 29, presented_at=NOW)
    assert status(showing=Showing(asked=done)).asked.state is AskState.DONE
    over = AskFact(action=AskedAction.SKIP, request_id="r", at=NOW - 60, until=NOW - 1)
    assert status(showing=Showing(asked=over)).asked is None


def test_the_playing_kinds_are_whys_content_kinds():
    assert set(typing.get_args(PlayingKind)) == set(typing.get_args(ContentKind))


# --- The house ------------------------------------------------------------------------------------

def frame(frame_id: str, house: HouseFacts = REACHABLE, **changes) -> FrameStatus:
    return frame_status(facts(frame_id=frame_id, **changes), house, NOW).status


NAMES = {"a": "Attic", "b": "Bedroom", "c": "Cellar"}


def test_the_house_word_is_the_worst_frame_word_and_all_good_when_each_shows_or_rests():
    assert WORST_FIRST[:4] == (StatusWord.NOT_SHOWING, StatusWord.CANT_TELL, StatusWord.NEEDS_A_LOOK,
                               StatusWord.GETTING_READY)
    good = (frame("a"), frame("b", **RESTING))
    assert house_status(good, REACHABLE, NOW, NAMES).word == "all-good"
    assert house_status((), REACHABLE, NOW, NAMES).word == "all-good"
    ladder = [(INSTALLING, StatusWord.GETTING_READY), (UNFILLED, StatusWord.NEEDS_A_LOOK),
              (NO_REPORT, StatusWord.CANT_TELL), (NOT_ON_SCREEN, StatusWord.NOT_SHOWING)]
    frames = list(good)
    for index, (changes, word) in enumerate(ladder):
        frames.append(frame(f"f{index}", **changes))
        assert house_status(tuple(frames), REACHABLE, NOW, NAMES).word == word
    assert house_status(tuple(reversed(frames)), REACHABLE, NOW, NAMES).word == StatusWord.NOT_SHOWING


def test_a_frame_in_setup_does_not_count_and_has_no_row_on_home():
    house = house_status((frame("a"), frame("b", **UNBOUND)), REACHABLE, NOW, NAMES)
    assert (house.word, house.problems, house.frames) == ("all-good", (), ())


def test_the_houses_problems_are_worst_first_then_the_longest():
    house = HouseFacts(hub=Hub("unreachable", NOW - 5), failing_steps=(NOW - 40,),
                       planning=(PlanningTrouble("intent_refused", None, NOW - 90),))
    assert [each.code for each in house_status((), house, NOW, NAMES).problems] == [
        ProblemCode.HUB_UNREACHABLE, ProblemCode.PLANNING_ISSUE, ProblemCode.SCHEDULER_FAILING]


def test_the_hub_down_is_one_house_problem_that_replaces_every_frame_it_explains():
    """One banner, not twelve rows. A Frame in setup is not explained: it had no word."""
    frames = tuple(frame(f"f{index:02d}", HUB_DOWN) for index in range(12)) + (frame("new", HUB_DOWN, **UNBOUND),)
    house = house_status(frames, HUB_DOWN, NOW, NAMES)
    assert house.word == StatusWord.CANT_TELL and house.frames == ()
    (problem,) = house.problems
    assert (problem.code, problem.since, problem.cause_at) == (ProblemCode.HUB_UNREACHABLE, NOW - 300, CENTRAL)
    assert problem.explains == tuple(f"f{index:02d}" for index in range(12))
    assert {each.cause_at for each in frames[:12]} == {CENTRAL}       # each Frame's own page leads there too


def test_no_library_connection_answering_is_one_house_problem_and_one_of_two_is_each_frames_own():
    frames = (frame("a", sources=(LIBRARY,)), frame("b", sources=(LIBRARY,)), frame("c", **NOT_ON_SCREEN))
    every = house_status(frames, HouseFacts(hub=Hub("reachable"), libraries=(LIBRARY,), library_count=1), NOW, NAMES)
    assert [(problem.code, problem.since, problem.explains) for problem in every.problems] == [
        (ProblemCode.NO_LIBRARY_ANSWERS, NOW - 700, ("a", "b"))]
    assert (every.word, every.frames) == (StatusWord.NOT_SHOWING, ("c",))
    one = house_status(frames, HouseFacts(hub=Hub("reachable"), libraries=(LIBRARY,), library_count=2), NOW, NAMES)
    assert (one.problems, one.frames) == ((), ("c", "a", "b"))


def test_a_failing_scheduler_and_a_planning_issue_naming_no_frame_are_house_problems():
    house = HouseFacts(hub=Hub("reachable"), failing_steps=(NOW - 9, NOW - 40),
                       planning=(PlanningTrouble("intent_refused", "evenings", NOW - 20),))
    found = house_status((frame("a"),), house, NOW, NAMES)
    assert found.word == StatusWord.NEEDS_A_LOOK
    assert [(problem.code, problem.since, problem.cause_at) for problem in found.problems] == [
        (ProblemCode.SCHEDULER_FAILING, NOW - 40, CENTRAL),
        (ProblemCode.PLANNING_ISSUE, NOW - 20, SCENE)]        # a Scene is named: it leads there
    # Two of the Planner's codes that make one problem at one place are one card, with the earliest since.
    two = HouseFacts(hub=Hub("reachable"), planning=(PlanningTrouble("plan_shortened", None, NOW - 5),
                                                     PlanningTrouble("lock_outside_projection", None, NOW - 30)))
    assert [(each.code, each.since, each.cause_at) for each in house_status((), two, NOW, NAMES).problems] == [
        (ProblemCode.PLANNING_ISSUE, NOW - 30, CENTRAL)]


def test_pause_is_in_can_by_the_pause_rule():
    """Pause is offered where central/everyday/policy.py `pause_refusal` would pause the Frame:
    never on a video (the owner's S8), nor on a Frame already paused, resting or silent; Skip
    stays away from a paused Frame. Mutation probe: offer Pause without asking `pause_refusal`."""
    film = _photo_layer("film", NOW - 10, NOW + 20, "film").model_copy(update={"variant": Variant(
        asset_id="film", recipe_id="e" * 64, sha256="a" * 64, size=10, media_type="video/mp4",
        width=1920, height=1080, duration=30.0)})
    assert Action.PAUSE not in status(showing=Showing(layers=(film,))).can
    pause = Override(kind=OverrideKind.PAUSE, id="p-1", frame_ids=("hall",), until=NOW + 3600)
    paused = status(showing=ON_SCREEN, override=pause, paused=True)
    assert Action.PAUSE not in paused.can and Action.SKIP not in paused.can
    for changes in (*NOT_ANSWERING, RESTING):
        assert Action.PAUSE not in status(showing=ON_SCREEN, **changes).can, changes


def test_a_paused_frame_reads_showing_with_its_pause():
    """Finding F3: a paused Frame holds a lit photo, so it reads Showing with its pause as its
    override, not Resting."""
    pause = Override(kind=OverrideKind.PAUSE, id="p-1", frame_ids=("hall",), by="person:matt",
                     started_at=NOW - 60, until=NOW + 3540)
    found = status(showing=ON_SCREEN, override=pause, paused=True)
    assert (found.word, found.override, found.override.by) == (StatusWord.SHOWING, pause, "person:matt")


def test_every_house_problem_speaks_a_word_for_the_house():
    assert set(HOUSE_PROBLEM_WORDS) == set(typing.get_args(typing.get_args(HouseProblemCode)[0]))


def test_the_frames_that_need_a_look_are_listed_worst_first_then_the_longest_then_by_name():
    def kept(frame_id, since, **changes):
        key = frame_status(facts(frame_id=frame_id, **changes), REACHABLE, NOW).key
        return frame_status(facts(frame_id=frame_id, **changes), REACHABLE, NOW, KeptStatus(key, since)).status
    frames = (kept("a", NOW - 9, **UNFILLED), kept("b", NOW - 1, **NOT_ON_SCREEN), kept("c", NOW - 5, **APP_GONE),
              kept("e", NOW - 1, **UNPLUGGED), kept("f", NOW - 9, **NO_REPORT), kept("good", NOW - 99),
              kept("resting", NOW - 99, **RESTING), kept("ready", NOW - 99, **INSTALLING), kept("new", NOW - 99, **UNBOUND))
    names = {**NAMES, "e": "Aviary"}
    assert house_status(frames, REACHABLE, NOW, names).frames == ("c", "e", "b", "f", "a")


def test_two_frames_on_one_node_name_one_place_and_a_hub_down_lists_no_frame():
    """Find the cause is one place for both; a house problem speaks for the Frames it explains."""
    pair = (frame("a", **APP_GONE), frame("b", **APP_GONE, output_id="HDMI-A-2"))
    assert pair[0].cause_at == pair[1].cause_at == at("player")
    assert house_status(pair, REACHABLE, NOW, NAMES).frames == ("a", "b")
    down = (frame("a", HUB_DOWN), frame("b", HUB_DOWN))
    house = house_status(down, HUB_DOWN, NOW, NAMES)
    assert (house.frames, house.problems[0].cause_at) == ((), CENTRAL)
    assert {each.cause_at.kind for each in down} == {"central"}
