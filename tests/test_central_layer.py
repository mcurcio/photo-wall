"""Central's own state on Hardware (decision 0038 step 6, central/fleet/central_layer.py), and the one judge
of its scheduler (central/scheduler.py `scheduler_status`), pure: one test per code, several at once, and
starting.

Mutation probes: read `behind` of a Node that is not reached -> the offline row fails; name a Frame whose
port is not overdue -> the cold start's row fails; count the hub that is not set up -> Working reads At fault.
"""
from __future__ import annotations

import pytest
from support.node_statements import (
    black_port,
    frame_report,
    node_state,
    player_state,
    port_state,
)

from central.fleet.central_layer import (
    CentralFacts,
    CentralFaultCode,
    CentralLayerView,
    CentralWord,
    central_layer,
)
from central.fleet.node_bus_presence import BusLink
from central.fleet.node_layers import PortFrame, node_layers
from central.planning_codes import SCENE_PLANNING_CODES
from central.planning_outcome import PlanningIssue, PlanningOutcomeView
from central.scheduler import (
    SCHEDULER_MAX_AGE,
    JobName,
    LoopFacts,
    SchedulerFacts,
    SchedulerHealth,
    SchedulerStatus,
    StepHealth,
    scheduler_status,
)
from contracts.layers import PlayerReason, PortReason

NOW, LIMIT = 10_000.0, 3600.0
PORT = "HDMI-A-1"
OK_STEP = StepHealth(status="ok", since=None, last_success=NOW - 5, reason=None)
FAILING = StepHealth(status="failing", since=NOW - 60, last_success=NOW - 90, reason="ValueError at central/x.py:1")
NOT_YET = {"picture_due_since": None, "nothing_since": None}


def node(name: str, port=None, *, reached: bool = True, **report):
    """A Node whose HDMI 1 feeds the Frame `name`: its layers and its Frames, by port."""
    frames = {PORT: PortFrame(name.lower(), name, False, frame_report(name.lower(), **report))}
    return node_layers(BusLink(linked=True, last_heard=5.0, hub="reachable", reached=reached), (6.0, node_state("c0ffee02")),
                       (7.0, player_state()), {PORT: (8.0, port or port_state())}, {}, frames, (PORT,), offered=None), frames


def central(status: SchedulerStatus = SchedulerStatus.OK, *nodes, steps=None, hub="reachable", hub_since=None,
            planning=None) -> CentralLayerView:
    return central_layer(CentralFacts(scheduler=SchedulerFacts(status, steps or {}, NOW), hub=hub, hub_since=hub_since,
                                      planning=planning or PlanningOutcomeView(), nodes=nodes), continuation_limit=LIMIT)


def faults(view: CentralLayerView) -> list[dict]:
    """Each fault as served, without the fields it leaves empty."""
    return [{key: value for key, value in fault.model_dump(mode="json").items() if key == "severity" or value not in (None, [])}
            for fault in view.faults]


def test_central_that_works_has_no_fault_and_shows_its_jobs():
    view = central(SchedulerStatus.OK, node("Hall"), steps={JobName.PLANNING: OK_STEP, JobName.RUNTIME: OK_STEP})
    assert (view.state, view.faults) == (CentralWord.WORKING, ())
    assert [(job.name, job.state, job.last_success) for job in view.jobs] == [
        ("runtime", "ok", NOW - 5), ("planning", "ok", NOW - 5)]
    assert central(SchedulerStatus.DISABLED).state is CentralWord.WORKING


def test_a_central_that_has_just_started_is_starting_and_not_at_fault():
    assert (central(SchedulerStatus.STARTING).state, central(SchedulerStatus.STARTING).faults) == (CentralWord.STARTING, ())
    assert central(SchedulerStatus.STARTING, hub="worker_stopped").state is CentralWord.AT_FAULT


@pytest.mark.parametrize("status", [SchedulerStatus.STALE, SchedulerStatus.STOPPED])
def test_a_scheduler_that_does_not_tick_plans_nothing(status):
    view = central(status)
    assert (view.state, faults(view)) == (CentralWord.AT_FAULT, [{"code": "not_planning", "severity": "alarm"}])


@pytest.mark.parametrize("job", list(JobName))
def test_a_failing_job_is_named_and_those_the_show_needs_or_is_known_by_alarm(job):
    view = central(SchedulerStatus.DEGRADED, steps={job: FAILING})
    severity = "alarm" if job in ("runtime", "planning", "settle", "status", "versions") else "notice"
    assert faults(view) == [{"code": "job_failing", "severity": severity, "job": job.value, "since": NOW - 60}]
    assert view.state is CentralWord.AT_FAULT and view.jobs[0].reason == "ValueError at central/x.py:1"


@pytest.mark.parametrize(("hub", "fault", "state"), [
    ("worker_stopped", {"code": "background_stopped", "severity": "alarm"}, "at_fault"),
    ("unreachable", {"code": "nodes_unreachable", "severity": "alarm", "since": 77.0}, "at_fault"),
    ("no_hub", {"code": "hub_not_set_up", "severity": None}, "working"),       # shown, and nobody is needed
])
def test_what_stands_between_central_and_the_nodes(hub, fault, state):
    view = central(hub=hub, hub_since=77.0)
    assert (faults(view), view.state) == ([fault], state)


@pytest.mark.parametrize(("outcome", "scene"), [
    (PlanningOutcomeView(issues=(PlanningIssue(code="frame_unbound", target="frame:hall"),
                                 PlanningIssue(code="source_empty", scene_id="mornings"),
                                 PlanningIssue(code="intent_refused", scene_id="evenings")), since=50.0),
     {"scene_id": "evenings"}),
    (PlanningOutcomeView(issues=(PlanningIssue(code="plan_shortened"),), since=50.0), {}),
    (PlanningOutcomeView(dropped=2, since=50.0), {}),
])
def test_what_planning_left_out_is_one_fault_with_the_first_scene_an_issue_names(outcome, scene):
    own = [issue.model_dump(mode="json") for issue in outcome.issues if issue.code not in SCENE_PLANNING_CODES]
    assert faults(central(planning=outcome)) == [{"code": "planning_left_out", "severity": "notice", "since": 50.0, **scene,
                                                  **({"issues": own} if own else {})}]


@pytest.mark.parametrize("code", sorted(SCENE_PLANNING_CODES))
def test_a_scene_s_photo_or_source_trouble_leaves_central_working(code):
    """The Scene's Photos step and the Source's card state it (central/planning_codes.py): Central works."""
    view = central(planning=PlanningOutcomeView(issues=(PlanningIssue(code=code, scene_id="evenings"),), since=50.0))
    assert (view.state, faults(view)) == (CentralWord.WORKING, [])


def test_frames_their_node_was_not_told_of_are_named_once_the_wall_says_so():
    told_late = node("Hall", black_port(**NOT_YET), showing=False, not_drawn=PlayerReason.NO_PLAN)
    no_photo = node("Porch", black_port(), showing=False, not_drawn=PlayerReason.PHOTO_NOT_ARRIVED)
    gone = node("Attic", black_port(), reached=False, showing=False, not_drawn=PlayerReason.NO_PLAN)
    assert central(SchedulerStatus.OK, told_late, no_photo, gone).faults == ()
    view = central(SchedulerStatus.OK, node("Study", black_port(), showing=False, not_drawn=PlayerReason.NO_PLAN), no_photo,
                   node("Kitchen", black_port(why_nothing=PortReason.NO_FRAME_PLACED), showing=False))
    assert faults(view) == [{"code": "no_instructions", "severity": "alarm",
                             "frames": [{"id": "kitchen", "name": "Kitchen"}, {"id": "study", "name": "Study"}]}]


def test_frames_that_carried_on_past_the_plan_for_longer_than_the_limit_are_behind():
    at_the_limit = node("Porch", continuing_since=NOW - LIMIT)
    gone = node("Attic", reached=False, continuing_since=0.0)
    assert central(SchedulerStatus.OK, at_the_limit, gone).faults == ()
    view = central(SchedulerStatus.OK, node("Hall", continuing_since=NOW - LIMIT - 1), at_the_limit,
                   node("Den", continuing_since=NOW - LIMIT - 400))
    assert faults(view) == [{"code": "behind", "severity": "notice", "since": NOW - LIMIT - 400,
                             "frames": [{"id": "den", "name": "Den"}, {"id": "hall", "name": "Hall"}]}]


def test_several_at_once_stand_in_the_order_of_the_codes():
    view = central(SchedulerStatus.STALE, node("Hall", continuing_since=0.0),
                   node("Study", black_port(), showing=False, not_drawn=PlayerReason.NO_PLAN),
                   steps={JobName.MEASUREMENT: FAILING, JobName.RUNTIME: FAILING}, hub="unreachable", hub_since=77.0,
                   planning=PlanningOutcomeView(dropped=1))
    codes = [fault.code for fault in view.faults]
    assert codes == ["not_planning", "job_failing", "job_failing", "nodes_unreachable", "planning_left_out",
                     "no_instructions", "behind"]
    assert codes == sorted(codes, key=list(CentralFaultCode).index) and view.state is CentralWord.AT_FAULT


TICKED = SchedulerHealth(steps={JobName.RUNTIME: OK_STEP}, last_tick_monotonic=100.0, due_monotonic=160.0)


@pytest.mark.parametrize(("loop", "health", "monotonic", "status"), [
    (LoopFacts(False, False, False), SchedulerHealth(), 0.0, "disabled"),
    (LoopFacts(True, True, False), SchedulerHealth(), 0.0, "starting"),
    (LoopFacts(True, False, True), SchedulerHealth(), 0.0, "stopped"),
    (LoopFacts(True, False, False), TICKED, 100.0, "stopped"),
    (LoopFacts(True, True, False), TICKED, 160.0 + SCHEDULER_MAX_AGE, "ok"),          # it rests until its next tick is due
    (LoopFacts(True, True, False), TICKED, 161.0 + SCHEDULER_MAX_AGE, "stale"),
    (LoopFacts(True, True, False), TICKED, 99.0, "stale"),
    (LoopFacts(True, True, False), TICKED, None, "stale"),
    (LoopFacts(True, True, False), SchedulerHealth(steps={JobName.STATUS: FAILING}, last_tick_monotonic=100.0), 101.0, "degraded"),
    (LoopFacts(True, True, False), SchedulerHealth(steps={JobName.STATUS: FAILING}, last_tick_monotonic=100.0), 111.0, "stale"),
])
def test_the_one_judge_of_the_scheduler(loop, health, monotonic, status):
    assert scheduler_status(loop, health, monotonic) == status
