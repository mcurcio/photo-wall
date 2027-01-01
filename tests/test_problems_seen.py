"""What is wrong now, as problems (decision 0050, central/fleet/problems_seen.py), pure: over the layers as
central/fleet/node_layers.py reads them.

Mutation probes: answer CLEAR for a Node nobody reads -> the unheard rows fail; let any alarm of its Node
explain a Frame -> the hot Node's row fails; read the Frames while their words are not kept -> that row fails."""
from __future__ import annotations

import pytest
from support.node_statements import display_state, node_state, player_state, port_out, port_state

from central.fleet.central_layer import (
    CentralFaultCode,
    CentralFaultView,
    CentralLayerView,
    CentralWord,
    FrameNamed,
)
from central.fleet.fleet_look import FleetLook, NodeLook
from central.fleet.needs_you import NODE_SEVERITY, NOTE_SEVERITY, NeedSeverity, needs_you
from central.fleet.node_bus_presence import BusLink
from central.fleet.node_layers import PortFrame, node_layers
from central.fleet.problem_words import (
    CENTRAL_WORDS,
    FRAME_WORDS,
    NODE_WORDS,
    title_now,
    went_back_words,
)
from central.fleet.problems_seen import CENTRAL, PICTURE, FrameSeen, problems_seen
from central.frame_status.model import ProblemCode, Row, StatusWord
from central.problems.model import ProblemKey, ProblemLayer, Verdict
from central.scheduler import JobName, SchedulerFacts, SchedulerStatus, StepHealth
from contracts.layers import DisplayWord, NodeFault, PlayerStopped, PlayerWord

HDMI_1, HDMI_2, PI = "HDMI-A-1", "HDMI-A-2", "device-1"
OK_STEP = StepHealth("ok", None, 5.0, None)
FAILING_STEP = StepHealth("failing", 1.0, 0.5, "x")
WORKING = CentralLayerView(state=CentralWord.WORKING, faults=(), jobs=())
HOT = node_state("c0ffee02", wrong=(NodeFault.TOO_HOT,))
STOPPED = player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED)
SHOWN = FrameSeen("hall", "Hall", StatusWord.SHOWING, Row.SHOWING, None, PI, HDMI_1)


def a_node(node=None, player=None, port=None, display=None, *, linked=True, hub="reachable", feeds=True, off=False,
           under_way=False, given="Mantel Pi") -> NodeLook:
    node, player = node or node_state("c0ffee02"), player or player_state()
    frames = {HDMI_1: PortFrame("hall", "Hall", off, None)} if feeds else {}
    layers = node_layers(BusLink(linked=linked, last_heard=5.0, hub=hub, reached=bool(linked)), (6.0, node), (7.0, player),
                         {HDMI_1: (8.0, port or port_state())}, {HDMI_1: (9.0, display or display_state())},
                         frames, (HDMI_1, HDMI_2), offered=None)
    return NodeLook(PI, "serial", "Hall Node" if given is None else given, given, layers, frames, needs_you(layers, frames, request_under_way=under_way), under_way)


def seen(*nodes, frames=(), central=WORKING, status=OK_STEP, scheduler=SchedulerStatus.OK):
    steps = {} if status is None else {JobName.STATUS: status}
    return problems_seen(FleetLook(nodes, central), frames, SchedulerFacts(scheduler, steps, 10.0))


def key(layer, code, part="", subject=PI) -> ProblemKey:
    return ProblemKey(ProblemLayer(layer), subject, part, code)


def dark(problem, word=StatusWord.NOT_SHOWING, row=Row.DARK, output=HDMI_1) -> FrameSeen:
    return FrameSeen("hall", "Hall", word, row, problem, PI, output)


PICTURE_KEY = key("frame", PICTURE, subject="hall")


def test_every_alarm_has_words():
    alarms = {("node", fault.value) for fault, severity in NODE_SEVERITY.items() if severity is NeedSeverity.ALARM}
    alarms |= {("player", note.value) for note, severity in NOTE_SEVERITY.items() if severity is NeedSeverity.ALARM}
    alarms |= {("node", "offline"), ("player", "stopped"), ("player", "not_responding"), ("port", "disconnected"),
               ("display", "off"), ("display", "another_input"), ("display", "not_responding")}
    assert set(NODE_WORDS) == alarms
    assert set(CENTRAL_WORDS) == {code.value for code in CentralFaultCode} - {"hub_not_set_up", "planning_left_out", "behind"}
    assert set(FRAME_WORDS) == {StatusWord.NOT_SHOWING, StatusWord.CANT_TELL, StatusWord.GETTING_READY}


def test_a_hot_node_is_a_problem_that_names_its_frames():
    look = seen(a_node(HOT), frames=[SHOWN])
    [finding] = look.wrong.values()
    assert (finding.key, finding.title) == (key("node", "too_hot"), "Node Mantel Pi (Hall) is too hot")
    # One nobody named is called by its Frame already.
    [unnamed] = seen(a_node(HOT, given=None), frames=[SHOWN]).wrong.values()
    assert unnamed.title == "Hall Node is too hot"


def test_a_node_and_a_frame_of_one_name_are_told_apart_and_the_name_is_said_once():
    """Decision 0064."""
    frame = FrameSeen("hall", "Mantel", StatusWord.NOT_SHOWING, Row.DARK, ProblemCode.APP_ABSENT, None, None)
    [wrong] = seen(frames=[frame]).wrong.values()
    assert wrong.title.startswith("Frame Mantel ")
    assert went_back_words("Mantel", "v9", ("Mantel",))[0] == "Node Mantel went back to its earlier version"


@pytest.mark.parametrize(("layer", "code", "kept", "now"), [
    ("node", "too_hot", "Node 28d0c1 is too hot", "Node Mantel is too hot"),
    ("node", "too_hot", "Mantel Pi (Sofa, Old name) is too hot", "Node Mantel (Sofa) is too hot"),
    ("node", "too_hot", "Node Old (Mantel) is too hot", "Node Mantel is too hot"),
    ("node", "went_back", "Hall Node went back to its earlier version", "Node Mantel went back to its earlier version"),
    ("frame", "picture", "Hall is not showing a picture", "Frame Mantel is not showing a picture"),
    ("node", "too_hot", "Hall Node said something else once", "Hall Node said something else once")])
def test_a_kept_problem_is_titled_by_the_names_of_now(layer, code, kept, now):
    assert title_now(kept, layer, code, "Mantel", ("Mantel", "Sofa")) == now


@pytest.mark.parametrize(("name", "kept", "frames"), [
    ("Mantel", "Node Mantel (Hall (left)) is too hot", ("Hall (left)",)),
    ("Mantel", "Node Mantel (Living, left, Sofa) is too hot", ("Living, left", "Living", "Sofa")),
    ("Mantel (Hall)", "Node Mantel (Hall) is too hot", ("Hall",)),
    ("Mantel (Hall)", "Node Mantel (Hall) (Sofa) is too hot", ("Hall", "Sofa"))])
def test_a_title_nobody_renamed_stays_whatever_the_names_hold(name, kept, frames):
    """Mutation probe: split the Frames at ", " -> the comma row fails."""
    assert title_now(kept, "node", "too_hot", name, frames) == kept


def test_a_notice_is_none():
    assert seen(a_node(node_state("c0ffee02", wrong=(NodeFault.LOW_POWER, NodeFault.CLOCK_NOT_SET)))).wrong == {}


@pytest.mark.parametrize(("node", "expected"), [
    (a_node(), Verdict.CLEAR),
    (a_node(linked=False), Verdict.NOT_KNOWN),                       # offline: it may still be hot
    (a_node(linked=None, hub="unreachable"), Verdict.NOT_KNOWN),
    (a_node(linked=None, hub="worker_stopped"), Verdict.NOT_KNOWN),
    (a_node(under_way=True), Verdict.NOT_KNOWN),
    (None, Verdict.GONE)])
def test_heat_that_is_not_stated_is_over_only_when_the_node_says_so(node, expected):
    look = seen(*(() if node is None else (node,)))
    assert look.otherwise(key("node", "too_hot")) is expected


def test_offline_ends_when_it_is_heard_and_is_gone_once_it_feeds_nothing():
    offline = key("node", "offline")
    assert offline in seen(a_node(linked=False)).wrong
    assert seen(a_node()).otherwise(offline) is Verdict.CLEAR
    assert seen(a_node(linked=False, feeds=False)).otherwise(offline) is Verdict.GONE
    assert seen(a_node(linked=False, under_way=True)).otherwise(offline) is Verdict.NOT_KNOWN


@pytest.mark.parametrize(("node", "expected"), [
    (a_node(), Verdict.CLEAR), (a_node(off=True, display=display_state(word=DisplayWord.OFF)), Verdict.NOT_KNOWN),
    (a_node(display=display_state(word=DisplayWord.CANT_TELL)), Verdict.NOT_KNOWN), (a_node(feeds=False), Verdict.GONE)])
def test_a_display_off_on_purpose_is_not_over(node, expected):
    assert key("display", "another_input", HDMI_1) in seen(a_node(display=display_state(word=DisplayWord.ANOTHER_INPUT))).wrong
    assert seen(node).otherwise(key("display", "another_input", HDMI_1)) is expected


@pytest.mark.parametrize(("frame", "node", "explained"), [
    (dark(ProblemCode.PHOTO_NOT_ARRIVED), a_node(HOT), False),              # heat explains no missing photo
    (dark(ProblemCode.APP_ABSENT), a_node(player=STOPPED), True),
    (dark(ProblemCode.APP_ABSENT), a_node(HOT), False),
    (dark(ProblemCode.DISPLAY_DISCONNECTED), a_node(port=port_out()), True),
    (dark(ProblemCode.DISPLAY_DISCONNECTED, output=HDMI_2), a_node(port=port_out()), False),     # the other port's
    (dark(ProblemCode.PI_NOT_LINKED, StatusWord.CANT_TELL, Row.PI_NOT_HEARD), a_node(linked=False), True),
    (dark(ProblemCode.NO_REPORT, StatusWord.CANT_TELL, Row.NOTHING_KNOWN), a_node(), False),
    (dark(ProblemCode.DARK_UNKNOWN), a_node(player=STOPPED), False)])
def test_only_the_part_that_keeps_the_picture_away_explains_a_frame(frame, node, explained):
    look = seen(node, frames=[frame])
    assert look.wrong[PICTURE_KEY].explained is explained


def test_central_explains_only_the_frames_it_names():
    def central(*names):
        return CentralLayerView(state=CentralWord.AT_FAULT, jobs=(), faults=(CentralFaultView(
            code=CentralFaultCode.NO_INSTRUCTIONS, severity=NeedSeverity.ALARM,
            frames=tuple(FrameNamed(id=name, name=name.title()) for name in names)),))
    frame = dark(ProblemCode.NO_INSTRUCTION)
    assert seen(a_node(), frames=[frame], central=central("hall")).wrong[PICTURE_KEY].explained
    assert not seen(a_node(), frames=[frame], central=central("den")).wrong[PICTURE_KEY].explained


@pytest.mark.parametrize(("frame", "expected"), [
    (SHOWN, Verdict.CLEAR),
    (dark(None, StatusWord.RESTING, Row.RESTING), Verdict.NOT_KNOWN),       # Night off is no recovery
    (dark(ProblemCode.APP_ABSENT, StatusWord.NEEDS_A_LOOK, Row.WONT_SHOW), Verdict.NOT_KNOWN),
    (dark(None, None, Row.SETUP), Verdict.GONE), (None, Verdict.GONE)])
def test_what_a_frame_that_is_not_dark_comes_to(frame, expected):
    look = seen(a_node(), frames=[] if frame is None else [frame])
    assert look.wrong == {} and look.otherwise(PICTURE_KEY) is expected


def test_a_player_that_only_ever_starts_is_a_problem_and_an_install_or_a_long_video_is_not():
    starting = dark(None, StatusWord.GETTING_READY, Row.ON_THE_WAY)
    assert PICTURE_KEY in seen(a_node(), frames=[starting]).wrong
    assert seen(a_node(under_way=True), frames=[starting]).wrong == {}
    assert seen(a_node(), frames=[dark(None, StatusWord.GETTING_READY, Row.NOT_ON_SCREEN)]).wrong == {}


@pytest.mark.parametrize(("status", "scheduler"), [
    (None, SchedulerStatus.STARTING), (FAILING_STEP, SchedulerStatus.DEGRADED), (OK_STEP, SchedulerStatus.STALE),
    (OK_STEP, SchedulerStatus.STOPPED)])
def test_words_nobody_keeps_now_say_nothing(status, scheduler):
    look = seen(a_node(), frames=[dark(ProblemCode.APP_ABSENT)], status=status, scheduler=scheduler)
    assert look.wrong == {} and look.otherwise(PICTURE_KEY) is Verdict.NOT_KNOWN


def test_centrals_own_alarm_is_a_problem_and_is_not_over_while_it_starts():
    fault = CentralFaultView(code=CentralFaultCode.JOB_FAILING, severity=NeedSeverity.ALARM, job=JobName.PLANNING)
    failing = key("central", "job_failing", "planning", CENTRAL)
    assert failing in seen(central=CentralLayerView(state=CentralWord.AT_FAULT, faults=(fault,), jobs=())).wrong
    assert seen().otherwise(failing) is Verdict.CLEAR
    assert seen(central=CentralLayerView(state=CentralWord.STARTING, faults=(), jobs=())).otherwise(failing) is Verdict.NOT_KNOWN
