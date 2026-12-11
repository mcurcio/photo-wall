"""A Frame's status rules (decision 0036), pure: `central/frame_status/policy.py` over hand-built
facts. No database, no clock but the `now` handed in.

One test per row of the decision table, in order: the row's own facts give the row, and with the
row above it also true the row above wins (where the two can hold together; rows 5, 6 and 7 split
one condition, the display wanted off, and each says which side it is). Then the cause table,
exhaustive over contracts/node_faults.py and `PlayerReason`; every problem's part; where
its cause is stated; "since when"; the house word; a house problem replacing the Frame problems it explains.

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
from central.fleet.node_bus_presence import NodeReach
from central.frame_status.model import (
    WORST_FIRST,
    Action,
    CentralCause,
    CheckNow,
    LibraryCause,
    LightsCause,
    NodeCause,
    Open,
    OpenPage,
    Override,
    OverrideKind,
    Part,
    ProblemCode,
    ProgressStep,
    RebootPi,
    RestartApp,
    Row,
    SceneCause,
    SetupStep,
    StatusWord,
)
from central.frame_status.policy import (
    CAUSES,
    CONTINUATION_LIMIT_SECONDS,
    DISPLAY_PROBLEMS,
    PHOTO_PLANNING_CODES,
    ROWS,
    STATED_BY,
    UNKNOWN_CAUSE,
    StatedBy,
    frame_status,
    house_status,
)
from central.frame_status.ports import (
    Dark,
    DisplayPower,
    FailingStep,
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
    UnfilledNow,
)
from central.frame_status.views import PlayingKind
from central.planner import _UNFILLED_CODES
from central.why.explain import is_resting
from central.why.model import ContentKind
from contracts.fault_order import _PORT_CODES, FaultLayer
from contracts.layers import PlayerReason, PlayerWord, PortConnection, PortReason, frame_showing
from contracts.liveness import SILENT_AFTER_SECONDS
from contracts.node_faults import FAULTS, PLAYER_REASON_CODES
from contracts.node_impeded import Impeded
from contracts.node_output import InForceKind, Power, PowerResult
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
SHOWING = Picture(showing=True, continuing_since=None, reported_at=NOW - 5)
BLACK = Picture(showing=False, continuing_since=None, reported_at=NOW - 5)
IMPEDED = FrameImpeded(by=Impeded(frame_id="hall", output_id="HDMI-A-1", grant_id="11111111-2222-4333-8444-555555555555",
                                  lights=("lamp",), words=CentralWords(line1="a", line2="b")))
LIBRARY = SourceTrouble("immich", "unreachable", since=NOW - 700, checked_at=NOW - 60)
SIX_PARTS = {"display", "pi", "photo app", "network", "central", "immich"}


def facts(**changes) -> FrameFacts:
    """A Frame that is set up, its Node online, its Player running, its port connected, wanted on and
    showing, with `changes` on top."""
    base = {"frame_id": "hall", "readiness": Readiness.READY, "device_id": PI, "output_id": PORT, "power": ON, "hearing": HEARD,
            "player": RUNNING, "port": PortConnection.CONNECTED, "picture": SHOWING, "reports_at": NOW - 5, "impediment": FrameClear(), "wanted": True}
    return FrameFacts(**{**base, **changes})


def status(house: HouseFacts = REACHABLE, kept: KeptStatus | None = None, **changes):
    return frame_status(facts(**changes), house, NOW, kept)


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
APP_GONE = {"player": STOPPED, "dark": Dark("app_absent", "2026-11-22T08:10:00Z")}
DID_NOT_ANSWER = {"power": DisplayPower(wanted=Power.OFF, because="night-off", resting=False,
                                        result=PowerResult.DID_NOT_ANSWER, due_on_at=NOW + 3600)}
BLACKED = {"impediment": IMPEDED}
UNPLUGGED = {"port": PortConnection.DISCONNECTED}
NOT_ON_SCREEN = {"picture": BLACK}
UNFILLED = {"unfilled": (UnfilledNow(NOW + 60, NOW + 120),)}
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
        assert (found.word, found.setup, found.because.row, found.problem, found.can) == (None, step, Row.SETUP, None, ())
    assert status().setup is None


def test_row_2_central_cannot_hear_is_cant_tell_and_row_1_wins_over_it():
    found = status(HUB_DOWN)
    assert (found.word, found.because.row, found.since) == (StatusWord.CANT_TELL, Row.CENTRAL_CANT_HEAR, NOW)
    assert (found.problem.part, found.problem.code, found.problem.since) == (
        Part.CENTRAL, ProblemCode.HUB_UNREACHABLE, NOW - 300)
    stopped = status(HouseFacts(hub=Hub("worker_stopped")))
    assert (stopped.problem.code, stopped.since) == (ProblemCode.WORKER_STOPPED, NOW)
    assert row(HouseFacts(hub=Hub("no_hub"))) is Row.SHOWING      # no hub at all is not a hub that is down
    assert row(HUB_DOWN, **UNBOUND) is Row.SETUP


def test_row_3_something_on_the_way_is_getting_ready_with_its_step_and_row_2_wins_over_it():
    found = status(**INSTALLING)
    assert (found.word, found.because.row, found.problem) == (StatusWord.GETTING_READY, Row.ON_THE_WAY, None)
    assert found.progress.step is ProgressStep.INSTALL_RESTARTING
    # Whether a reboot is in progress is its owner's rule (tests/test_pi_reboot_progress.py), taken as served.
    assert status(on_the_way=OnTheWay(rebooting=True)).progress.step is ProgressStep.REBOOTING
    assert row(on_the_way=OnTheWay(rebooting=False)) is Row.SHOWING
    assert row(HUB_DOWN, **INSTALLING) is Row.CENTRAL_CANT_HEAR


def test_row_3_a_player_starting_up_is_getting_ready_whatever_else_is_said():
    """A Restart, or the Node's own start: the port may be dark past its time, its cable may be out, and
    the last run's report may stand."""
    for changes in ({}, NOT_ON_SCREEN, NO_REPORT, BLACKED, RESTING, UNPLUGGED, {"dark": Dark("no_frame_placed", "t")}):
        found = status(player=STARTING_UP, **changes)
        assert (found.word, found.because.row, found.progress.step, found.problem) == (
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


def test_row_4_a_node_central_does_not_reach_is_cant_tell_part_pi_at_once_and_row_3_wins_over_it():
    found = status(**LINK_DOWN)
    assert (found.word, found.because.row) == (StatusWord.CANT_TELL, Row.PI_NOT_HEARD)
    assert (found.problem.part, found.problem.code) == (Part.PI, ProblemCode.PI_NOT_LINKED)
    assert found.since == found.problem.since == NOW
    assert found.problem.fix == Open(page=OpenPage.PI, id=PI)
    assert row(**LINK_DOWN, **INSTALLING) is Row.ON_THE_WAY
    just = NodeHearing(reach="offline", enrolled_at=NOW)
    assert row(hearing=just, player=None, port=None, **NO_REPORT) is Row.ON_THE_WAY


def test_row_4_is_never_a_node_nobody_looked_at():
    """Central never looked, or its own side is down: nothing is known of the Frame, and nobody says the
    Node cannot be reached. The Player's last report says nothing either."""
    unread = NodeHearing(reach="cant_tell", enrolled_at=NOW - 9000)
    found = status(hearing=unread, player=None, port=None)
    assert (found.word, found.because.row, found.problem.code) == (
        StatusWord.CANT_TELL, Row.NOTHING_KNOWN, ProblemCode.NO_REPORT)
    assert found.since == NOW         # not since a report that says nothing now
    assert row(hearing=None, player=None, port=None) is Row.NOTHING_KNOWN


def test_the_reach_is_the_one_presence_judges():
    assert typing.get_args(Reach) == typing.get_args(NodeReach)


def test_row_5_a_display_off_on_purpose_is_resting_and_row_4_wins_over_it():
    found = status(**RESTING)
    assert (found.word, found.because.row, found.problem) == (StatusWord.RESTING, Row.RESTING, None)
    assert (found.because.power, found.because.until) == ("night-off", NOW + 3600)
    # A cause that ends by itself is not something wrong: still Resting.
    assert row(**RESTING, dark=Dark(PLAYER_REASON_CODES[PlayerReason.WAITING_TO_START], "t")) is Row.RESTING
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
    assert (found.problem.part, found.problem.code, found.problem.fix) == (
        lit.problem.part, lit.problem.code, lit.problem.fix)
    assert row(**RESTING) is Row.RESTING


@pytest.mark.parametrize("result", [None, PowerResult.DID_NOT_ANSWER])
def test_row_6_a_display_that_is_gone_is_said_at_night_though_nothing_could_be_carried_out(result):
    """Before row 7: a display that is not there did not refuse to answer."""
    gone = DisplayPower(wanted=Power.OFF, because="night-off", resting=False, result=result, due_on_at=NOW + 3600)
    found = status(power=gone, **UNPLUGGED)
    assert (found.word, found.because.row, found.because.until, found.problem.part, found.problem.code) == (
        StatusWord.NEEDS_A_LOOK, Row.WONT_SHOW, NOW + 3600, Part.DISPLAY, ProblemCode.DISPLAY_DISCONNECTED)
    assert row(power=gone, port=PortConnection.CANT_TELL) is (Row.SHOWING if result is None else Row.DISPLAY_STAYED_ON)


@pytest.mark.parametrize("ready", [{"hearing": JUST_ENROLLED}, {"preparation": Preparation(17, 0, 0)}])
def test_what_ends_by_itself_never_spoils_resting(ready):
    assert row(**NOT_ON_SCREEN, **ready) is Row.NOT_ON_SCREEN
    assert row(**RESTING, **NOT_ON_SCREEN, **ready) is Row.RESTING


def test_row_7_a_display_that_stayed_on_needs_a_look_part_display_before_rows_8_to_10():
    found = status(**DID_NOT_ANSWER)
    assert (found.word, found.because.row) == (StatusWord.NEEDS_A_LOOK, Row.DISPLAY_STAYED_ON)
    assert (found.problem.part, found.problem.code) == (Part.DISPLAY, ProblemCode.DISPLAY_DID_NOT_ANSWER)
    other = DisplayPower(wanted=Power.OFF, because="hold", resting=False, result=PowerResult.ANOTHER_INPUT, due_on_at=None)
    assert status(power=other).problem.code is ProblemCode.DISPLAY_ANOTHER_INPUT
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
    assert (found.problem.part, found.problem.code, found.problem.fix) == (
        Part.PHOTO_APP, ProblemCode.APP_ABSENT, RestartApp(device_id=PI))
    assert (found.problem.evidence.detail, found.problem.evidence.pi_time) == ("app_absent", "2026-11-22T08:10:00Z")
    assert row(**APP_GONE, picture=SHOWING) is Row.DARK          # the verdict holds whatever the app still reports
    assert row(**{**APP_GONE, **DID_NOT_ANSWER}) is Row.DISPLAY_STAYED_ON


def test_row_8_takes_a_stopped_player_first_then_the_code_then_a_port_with_no_screen():
    """Acceptance 2: at the next read, whatever the last run reported and whatever the port says."""
    for dark, pi_time in ((None, None), (Dark("screen_not_told", "t"), None), (Dark("app_absent", "t"), "t")):
        for port in (None, *PortConnection):
            found = status(player=STOPPED, dark=dark, port=port)
            assert (found.because.row, found.problem.code, found.problem.fix) == (
                Row.DARK, ProblemCode.APP_ABSENT, RestartApp(device_id=PI))
            assert (found.problem.evidence.detail, found.problem.evidence.pi_time) == ("app_absent", pi_time)
    frozen = status(player=FROZEN, dark=Dark("app_unresponsive", "t"), **UNPLUGGED)
    assert frozen.problem.code is ProblemCode.APP_UNRESPONSIVE
    unplugged = status(**UNPLUGGED)
    assert (unplugged.word, unplugged.because.row) == (StatusWord.NOT_SHOWING, Row.DARK)
    assert (unplugged.problem.part, unplugged.problem.code, unplugged.problem.fix) == (
        Part.DISPLAY, ProblemCode.DISPLAY_DISCONNECTED, Open(page=OpenPage.FRAME, id="hall"))
    assert (unplugged.problem.evidence.layer, unplugged.problem.evidence.detail) == ("health-verdict", "disconnected")


def test_row_9_central_blacking_the_frame_is_not_showing_part_central_and_row_8_wins_over_it():
    found = status(**BLACKED)
    assert (found.word, found.because.row) == (StatusWord.NOT_SHOWING, Row.CENTRAL_BLACKS)
    assert (found.problem.part, found.problem.code) == (Part.CENTRAL, ProblemCode.CENTRAL_BLACKS)
    assert row(**BLACKED, **APP_GONE) is Row.DARK
    # An ended or a silent run cannot take its report back: what it last said counts only while it runs.
    assert row(**BLACKED, player=FROZEN) is Row.NOTHING_KNOWN
    assert row(**BLACKED, player=None) is Row.NOTHING_KNOWN


def test_row_10_a_picture_not_on_screen_is_not_showing_part_photo_app_and_row_9_wins_over_it():
    found = status(**NOT_ON_SCREEN)
    assert (found.word, found.because.row) == (StatusWord.NOT_SHOWING, Row.NOT_ON_SCREEN)
    assert (found.problem.part, found.problem.code, found.problem.fix) == (
        Part.PHOTO_APP, ProblemCode.PICTURE_NOT_ON_SCREEN, RestartApp(device_id=PI))
    assert row(**NOT_ON_SCREEN, **BLACKED) is Row.CENTRAL_BLACKS
    for player in (None, FROZEN, PlayerWord.CANT_TELL):
        assert row(**NOT_ON_SCREEN, player=player) is Row.NOTHING_KNOWN
        assert row(**NOT_ON_SCREEN, player=player, wanted=False) is Row.NOTHING_KNOWN


def test_row_10_a_player_that_just_enrolled_or_prepares_photos_is_getting_ready():
    starting = status(**NOT_ON_SCREEN, hearing=JUST_ENROLLED)
    assert (starting.word, starting.because.row, starting.problem, starting.progress.step) == (
        StatusWord.GETTING_READY, Row.NOT_ON_SCREEN, None, ProgressStep.STARTING)
    preparing = status(**NOT_ON_SCREEN, preparation=Preparation(planned=17, prepared=0, failed=0))
    assert (preparing.word, preparing.because.row, preparing.problem) == (StatusWord.GETTING_READY, Row.NOT_ON_SCREEN, None)
    assert (preparing.progress.step, preparing.progress.done, preparing.progress.total) == (
        ProgressStep.PREPARING_PHOTOS, 0, 17)
    failing = status(**NOT_ON_SCREEN, preparation=Preparation(planned=17, prepared=0, failed=1))
    assert failing.problem.code is ProblemCode.PICTURE_NOT_ON_SCREEN


def test_a_black_frame_nothing_is_to_play_on_is_resting_never_a_photo_app_failure():
    """No Scene targets the Frame now, or its Scene blacks it: the Player draws nothing and states
    no cause, on purpose. Dark on purpose is Resting; a verdict or Central's error still speaks first."""
    found = status(**NOT_ON_SCREEN, wanted=False)
    assert (found.word, found.because.row, found.problem, found.progress) == (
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
    assert (found.problem.part, found.problem.code) == (Part.CENTRAL, ProblemCode.NO_PHOTO_PLACED)
    planning = status(planning=(PlanningTrouble("no_photo_free", "evenings", NOW - 50),))
    assert (planning.problem.part, planning.problem.code, planning.problem.fix, planning.problem.since) == (
        Part.CENTRAL, ProblemCode.PLANNING_ISSUE, Open(page=OpenPage.SCENE, id="evenings"), NOW - 50)
    source = status(planning=(PlanningTrouble("source_empty", None, None),), scene_id="evenings")
    assert (source.problem.part, source.problem.code, source.problem.fix) == (
        Part.IMMICH, ProblemCode.SOURCE_TROUBLE, Open(page=OpenPage.SCENE, id="evenings"))
    unknown = status(planning=(PlanningTrouble("a_code_of_tomorrow", None, None),))
    assert unknown.problem.code is ProblemCode.PLANNING_ISSUE and unknown.problem.evidence.detail == "a_code_of_tomorrow"
    library = status(sources=(LIBRARY,))
    assert (library.problem.part, library.problem.code, library.problem.fix, library.problem.since) == (
        Part.IMMICH, ProblemCode.LIBRARY_NEEDS_A_LOOK, CheckNow(connection_ref="immich"), NOW - 700)
    long = Picture(showing=True, continuing_since=NOW - CONTINUATION_LIMIT_SECONDS - 1, reported_at=NOW - 5)
    continuing = status(picture=long)
    assert (continuing.problem.code, continuing.problem.since) == (
        ProblemCode.CONTINUING_PAST_LIMIT, NOW - CONTINUATION_LIMIT_SECONDS - 1)
    within = Picture(showing=True, continuing_since=NOW - CONTINUATION_LIMIT_SECONDS, reported_at=NOW - 5)
    assert row(picture=within) is Row.SHOWING
    # The same trouble on a Frame whose picture is not on screen: row 10 speaks.
    assert row(**UNFILLED, **NOT_ON_SCREEN) is Row.NOT_ON_SCREEN


def test_row_12_showing_for_centrals_generation_is_showing_and_row_11_wins_over_it():
    found = status()
    assert (found.word, found.because.row, found.problem, found.progress) == (StatusWord.SHOWING, Row.SHOWING, None, None)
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


def test_row_13_nothing_known_is_cant_tell_since_then_never_since_the_last_report_part_pi():
    found = status(**NO_REPORT)
    assert (found.word, found.because.row, found.since) == (StatusWord.CANT_TELL, Row.NOTHING_KNOWN, NOW)
    assert (found.problem.part, found.problem.code) == (Part.PI, ProblemCode.NO_REPORT)
    never = status(picture=None, reports_at=None)
    assert found.problem.evidence.at == NOW - 5
    assert (never.because.row, never.since) == (Row.NOTHING_KNOWN, NOW)
    assert row(picture=SHOWING) is Row.SHOWING
    # A Node that states no Player (an older release): what it reported says nothing of now.
    silent = status(player=None, port=None)
    assert (silent.because.row, silent.since, silent.problem.since, silent.problem.evidence.at) == (
        Row.NOTHING_KNOWN, NOW, NOW, NOW - 5)


# --- The cause table ----------------------------------------------------------------------------

def test_the_cause_table_has_a_row_for_every_fault_code_and_every_frame_black_cause():
    """A new code without a row fails here. Mutation probe: drop any row of CAUSES."""
    assert set(CAUSES) == set(FAULTS)
    assert {PLAYER_REASON_CODES[reason] for reason in PlayerReason} <= set(CAUSES)


EXPECTED = {
    **dict.fromkeys(("app_absent", "app_unresponsive", "app_resource_exhausted", "app_descriptor_limit"),
                    (StatusWord.NOT_SHOWING, Part.PHOTO_APP, RestartApp(device_id=PI))),
    **dict.fromkeys(("frame_no_renderer", "frame_cannot_draw"), (StatusWord.NOT_SHOWING, Part.PI, RebootPi(device_id=PI))),
    "software_renderer": (StatusWord.NEEDS_A_LOOK, Part.PI, RebootPi(device_id=PI)),
    **dict.fromkeys(("no_frame_placed", "frame_no_plan"),
                    (StatusWord.NOT_SHOWING, Part.CENTRAL, Open(page=OpenPage.FRAME, id="hall"))),
    "screen_not_told": (StatusWord.NOT_SHOWING, Part.PHOTO_APP, Open(page=OpenPage.PI, id=PI)),
    **dict.fromkeys(("frame_no_time", "frame_no_photo", "nothing_to_show"),
                    (StatusWord.NOT_SHOWING, Part.PI, Open(page=OpenPage.PI, id=PI))),
}


def test_decision_0036s_cause_table_row_by_row():
    assert set(EXPECTED) | {"frame_not_started", "frame_no_content"} == set(FAULTS)
    for code, (word, part, fix) in EXPECTED.items():
        found = status(dark=Dark(code, "t"))
        assert (found.word, found.problem.part, found.problem.fix) == (word, part, fix), code
        assert found.problem.evidence.detail == code
    started = status(dark=Dark("frame_not_started", "t"))
    assert (started.word, started.problem, started.progress.step) == (
        StatusWord.GETTING_READY, None, ProgressStep.WAITING_TO_START)


@pytest.mark.parametrize(("code", "problem"), [
    ("frame_no_photo", ProblemCode.PHOTO_NOT_ARRIVED), ("nothing_to_show", ProblemCode.DARK_UNKNOWN),
    ("screen_not_told", ProblemCode.APP_ABSENT)])
def test_a_cause_the_wall_names_is_said_also_while_photos_are_being_prepared(code, problem):
    """Acceptance 7: the card says it too, with the same time; "0 of 17" without an end hid it."""
    found = status(dark=Dark(code, "t"), preparation=Preparation(planned=17, prepared=0, failed=0))
    assert (found.word, found.problem.code, found.problem.evidence.pi_time) == (StatusWord.NOT_SHOWING, problem, "t")


def test_no_photo_placed_is_getting_ready_while_photos_are_being_prepared_else_needs_a_look():
    """U2's per-Frame progress: the step and its count."""
    code = "frame_no_content"
    being = status(dark=Dark(code, "t"), preparation=Preparation(planned=5, prepared=2, failed=0))
    assert (being.word, being.problem) == (StatusWord.GETTING_READY, None)
    assert (being.progress.step, being.progress.done, being.progress.total) == (ProgressStep.PREPARING_PHOTOS, 2, 5)
    for held in (None, Preparation(0, 0, 0), Preparation(5, 5, 0), Preparation(5, 2, 1)):
        found = status(dark=Dark(code, "t"), preparation=held, scene_id="evenings")
        assert (found.word, found.problem.code, found.problem.part, found.problem.fix) == (
            StatusWord.NEEDS_A_LOOK, ProblemCode.NO_PHOTOS, Part.CENTRAL, Open(page=OpenPage.SCENE, id="evenings"))
    assert status(dark=Dark(code, "t"), sources=(LIBRARY,)).problem.part is Part.IMMICH
    assert status(dark=Dark(code, "t"), planning=(PlanningTrouble("source_empty", None, None),)).problem.part is Part.IMMICH


def test_a_dark_code_the_table_lacks_is_still_not_showing():
    found = status(dark=Dark("a_code_of_tomorrow", "t"))
    assert (found.word, found.problem.part, found.problem.code) == (
        UNKNOWN_CAUSE.word, Part.PI, ProblemCode.DARK_UNKNOWN) == (StatusWord.NOT_SHOWING, Part.PI, ProblemCode.DARK_UNKNOWN)


def test_a_fix_on_the_pi_with_no_pi_known_opens_the_frame():
    assert status(**APP_GONE, device_id=None).problem.fix == Open(page=OpenPage.FRAME, id="hall")


EVERY_PROBLEM = [
    (HUB_DOWN, {}), (HouseFacts(hub=Hub("worker_stopped")), {}), (REACHABLE, LINK_DOWN), (REACHABLE, {**RESTING, **APP_GONE}),
    (REACHABLE, DID_NOT_ANSWER), (REACHABLE, BLACKED), (REACHABLE, NOT_ON_SCREEN), (REACHABLE, UNFILLED),
    (REACHABLE, {"sources": (LIBRARY,)}), (REACHABLE, UNPLUGGED), (REACHABLE, {**RESTING, **UNPLUGGED}), (REACHABLE, NO_REPORT),
    *((REACHABLE, {"dark": Dark(code, "t")}) for code in (*FAULTS, "a_code_of_tomorrow")),
]


def test_every_problem_names_one_of_the_six_parts_and_a_frame_and_comes_with_its_word():
    assert {part.value for part in Part} == SIX_PARTS
    assert {cause.part.value for cause in CAUSES.values() if cause.part is not None} <= SIX_PARTS
    for house, changes in EVERY_PROBLEM:
        found = status(house, **changes)
        with_problem = found.word in (StatusWord.NOT_SHOWING, StatusWord.CANT_TELL, StatusWord.NEEDS_A_LOOK)
        assert (found.problem is not None) == with_problem, changes
        assert (found.progress is not None) <= (found.word is StatusWord.GETTING_READY)
        if found.problem is not None:
            assert found.problem.part.value in SIX_PARTS and found.problem.frame_id == "hall"
            assert found.problem.part is not Part.NETWORK      # Central never claims the network (U6)


# --- Where a cause is stated --------------------------------------------------------------------

def at(part: str) -> NodeCause:
    return NodeCause(device_id=PI, part=part)


SCENE, CENTRAL = SceneCause(scene_id="evenings"), CentralCause()
PLAYING = {"scene_id": "evenings"}
CANT_TELL_PLAYER = {"player": PlayerWord.CANT_TELL}
# Every code with a problem, and where it is stated (docs: decision 0038, Find the cause).
CAUSE_PLACES = {
    "app_absent": at("player"), "app_unresponsive": at("player"), "app_resource_exhausted": at("player"),
    "app_descriptor_limit": at("player"), "software_renderer": at("player"), "frame_no_renderer": at("player"),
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
    (REACHABLE, {"picture": Picture(True, 0.0, NOW)}, ProblemCode.CONTINUING_PAST_LIMIT, CENTRAL),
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
    found = status(house, **{**PLAYING, **changes})
    assert (found.problem.code, found.cause_at, found.problem.cause_at) == (code, place, place)


@pytest.mark.parametrize("code", sorted(FAULTS))
def test_each_code_the_wall_shows_says_where_it_is_stated(code):
    """Two codes of one problem differ: a Player that stopped is the Player's, a port that was not told
    which Player draws is the port's."""
    found = status(dark=Dark(code, "t"), **PLAYING)
    assert found.cause_at == CAUSE_PLACES.get(code)
    assert (code in CAUSE_PLACES) == (found.problem is not None and code not in CAUSE_NOT_KNOWN)


def test_every_problem_code_cause_and_reason_says_where_it_is_stated_or_is_named_as_not_known():
    """Mutation probe: a member added to any of them without its place fails here."""
    assert set(CAUSE_PLACES) | NOT_A_PROBLEM | CAUSE_NOT_KNOWN == set(CAUSES) == set(FAULTS)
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


# --- Since when, the actions, the override ------------------------------------------------------

def test_since_stands_while_the_word_stands_whatever_its_cause_and_begins_again_with_another_word():
    """Bench finding: every report moved Can't tell's since. Mutation probe: keep it by the whole key."""
    showing = StatusKey(StatusWord.SHOWING, None, Row.SHOWING, None)
    assert status(kept=KeptStatus(showing, NOW - 4000)).since == NOW - 4000
    assert status().since == NOW
    changed = status(kept=KeptStatus(showing, NOW - 4000), **NOT_ON_SCREEN)
    assert (changed.since, changed.problem.since) == (NOW, NOW)
    # The same word for another cause has stood all the same: the cause changed, not how long it is dark.
    blacked = StatusKey(StatusWord.NOT_SHOWING, None, Row.CENTRAL_BLACKS, ProblemCode.CENTRAL_BLACKS)
    assert status(kept=KeptStatus(blacked, NOW - 4000), **NOT_ON_SCREEN).since == NOW - 4000
    unread = StatusKey(StatusWord.CANT_TELL, None, Row.NOTHING_KNOWN, ProblemCode.NO_REPORT)
    gone = status(kept=KeptStatus(unread, NOW - 77), **LINK_DOWN)
    assert (gone.because.row, gone.since) == (Row.PI_NOT_HEARD, NOW - 77)
    # A problem with a time of its own keeps it, beside the word's.
    looked_at = StatusKey(StatusWord.NEEDS_A_LOOK, None, Row.SHOWING_WITH_TROUBLE, ProblemCode.NO_PHOTO_PLACED)
    library = status(kept=KeptStatus(looked_at, NOW - 50), sources=(LIBRARY,))
    assert (library.since, library.problem.since) == (NOW - 50, NOW - 700)


def test_since_in_setup_is_its_steps():
    waiting = StatusKey(None, SetupStep.NEEDS_A_PI, Row.SETUP, None)
    assert status(kept=KeptStatus(waiting, NOW - 9), **UNBOUND).since == NOW - 9
    assert status(kept=KeptStatus(waiting, NOW - 9), readiness=Readiness.DISPLAY_CHANGED).since == NOW


def test_can_offers_the_node_s_actions_only_while_it_is_online():
    assert status().can == (Action.REBOOT_PI, Action.RESTART_APP)
    assert status(**APP_GONE).can == (Action.REBOOT_PI, Action.RESTART_APP)
    assert status(HUB_DOWN).can == ()
    for reach in ("offline", "cant_tell"):
        assert status(hearing=NodeHearing(reach=reach, enrolled_at=0)).can == ()
    assert status(device_id=None).can == ()
    assert status(readiness=Readiness.POSITION_NEEDED).can == ()


def test_a_card_never_offers_what_the_frames_menu_may_not():
    """A fix asked of the Pi (Restart app, Reboot the Pi) that `can` does not hold now, because no
    hub is configured or the Node is not online, is a link to the Pi instead."""
    for house, hearing in ((HouseFacts(hub=Hub("no_hub")), HEARD),
                           (REACHABLE, NodeHearing(reach="cant_tell", enrolled_at=0))):
        for changes in (APP_GONE, NOT_ON_SCREEN, {"dark": Dark("frame_cannot_draw", "t")}):
            found = status(house, hearing=hearing, **changes)
            assert (found.can, found.problem.fix) == ((), Open(page=OpenPage.PI, id=PI)), changes
    assert status(**APP_GONE).problem.fix == RestartApp(device_id=PI)


def test_an_override_rides_on_the_status_and_a_paused_frame_is_showing():
    """Finding F3: a pause is an override on a Frame that reads Showing; nothing produces one yet."""
    pause = Override(kind=OverrideKind.PAUSE, id="p-1", frame_ids=("hall",), until=NOW + 3600)
    found = status(override=pause)
    assert (found.word, found.override) == (StatusWord.SHOWING, pause)


def test_the_playing_kinds_are_whys_content_kinds():
    assert set(typing.get_args(PlayingKind)) == set(typing.get_args(ContentKind))


# --- The house ------------------------------------------------------------------------------------

def frame(frame_id: str, house: HouseFacts = REACHABLE, **changes):
    return frame_status(facts(frame_id=frame_id, **changes), house, NOW)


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


def test_a_frame_in_setup_does_not_count_and_has_no_problem_on_home():
    house = house_status((frame("a"), frame("b", **UNBOUND)), REACHABLE, NOW, NAMES)
    assert (house.word, house.problems) == ("all-good", ())


def test_homes_problems_are_worst_first():
    frames = (frame("a", **UNFILLED), frame("b", **NOT_ON_SCREEN), frame("c", **NO_REPORT), frame("d"))
    assert [problem.frame_id for problem in house_status(frames, REACHABLE, NOW, NAMES).problems] == ["b", "c", "a"]


def test_the_hub_down_is_one_house_problem_that_replaces_every_frame_problem_it_explains():
    """One banner, not twelve cards. A Frame in setup is not explained: it had no problem."""
    frames = tuple(frame(f"f{index:02d}", HUB_DOWN) for index in range(12)) + (frame("new", HUB_DOWN, **UNBOUND),)
    house = house_status(frames, HUB_DOWN, NOW, NAMES)
    assert house.word == StatusWord.CANT_TELL and len(house.problems) == 1
    (problem,) = house.problems
    assert (problem.frame_id, problem.part, problem.code, problem.since) == (
        None, Part.CENTRAL, ProblemCode.HUB_UNREACHABLE, NOW - 300)
    assert problem.explains == tuple(f"f{index:02d}" for index in range(12))
    assert all(each.problem is not None for each in frames[:12])       # each Frame still says it on its own page


def test_no_library_connection_answering_is_one_house_problem_and_one_of_two_is_each_frames_own():
    frames = (frame("a", sources=(LIBRARY,)), frame("b", sources=(LIBRARY,)), frame("c", **NOT_ON_SCREEN))
    every = house_status(frames, HouseFacts(hub=Hub("reachable"), libraries=(LIBRARY,), library_count=1), NOW, NAMES)
    # Worst first across the house's and the Frames' own: Not showing before the house's Needs a look.
    assert [(problem.frame_id, problem.code) for problem in every.problems] == [
        ("c", ProblemCode.PICTURE_NOT_ON_SCREEN), (None, ProblemCode.NO_LIBRARY_ANSWERS)]
    assert every.problems[1].explains == ("a", "b") and every.problems[1].part is Part.IMMICH
    assert every.word == StatusWord.NOT_SHOWING
    one = house_status(frames, HouseFacts(hub=Hub("reachable"), libraries=(LIBRARY,), library_count=2), NOW, NAMES)
    assert [problem.frame_id for problem in one.problems] == ["c", "a", "b"]


def test_a_failing_scheduler_and_a_planning_issue_naming_no_frame_are_house_problems():
    house = HouseFacts(hub=Hub("reachable"), failing_steps=(FailingStep("planning", NOW - 40), FailingStep("status", NOW - 9)),
                       planning=(PlanningTrouble("intent_refused", "evenings", NOW - 20),))
    found = house_status((frame("a"),), house, NOW, NAMES)
    assert found.word == StatusWord.NEEDS_A_LOOK
    assert [(problem.frame_id, problem.code, problem.part, problem.since, problem.evidence.detail) for problem in found.problems] == [
        (None, ProblemCode.SCHEDULER_FAILING, Part.CENTRAL, NOW - 40, "planning,status"),
        (None, ProblemCode.PLANNING_ISSUE, Part.CENTRAL, NOW - 20, "intent_refused")]
    assert all(problem.part.value in SIX_PARTS for problem in found.problems)
    assert [problem.cause_at for problem in found.problems] == [CENTRAL, SCENE]        # a Scene is named: it leads there
    unnamed = HouseFacts(hub=Hub("reachable"), planning=(PlanningTrouble("source_empty", None, NOW),))
    assert house_status((), unnamed, NOW, NAMES).problems[0].cause_at == CENTRAL


def test_the_frames_that_need_a_look_are_listed_worst_first_then_the_longest_then_by_name():
    def kept(frame_id, since, **changes):
        found = frame(frame_id, **changes)
        key = StatusKey(found.word, found.setup, found.because.row, None if found.problem is None else found.problem.code)
        return frame_status(facts(frame_id=frame_id, **changes), REACHABLE, NOW, KeptStatus(key, since))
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
