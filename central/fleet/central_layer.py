"""Central's own state on Hardware (decision 0038, step 6): whether Central itself works, in the words
of its own domain, beside the Nodes that state theirs. Pure. It restates nothing: the scheduler is
judged by central/scheduler.py `scheduler_status`, the hub by central/fleet/node_bus_presence.py, what
planning left out by the planning outcome (Central's own issues alone: central/planning_codes.py), and a
port without its instructions by the Node's own statements as central/fleet/node_layers.py reads them. A fault's code and its severity are this module's.

What Central cannot say of itself (it does not answer, or its database is gone) is not here: the
console reads that from no answer, or from /healthz. The photo library and Home Assistant have their
own pages. Home's Central problems are Home's (central/frame_status/policy.py).
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

from central.fleet.needs_you import NeedSeverity
from central.fleet.node_bus_presence import HubState
from central.fleet.node_layers import NodeLayersView, NoPictureView, PortFrame
from central.planning_codes import centrals_own
from central.planning_outcome import PlanningIssue, PlanningOutcomeView
from central.scheduler import JobName, SchedulerFacts, SchedulerStatus
from contracts.fault_order import FaultLayer
from contracts.layers import PlayerReason, PortReason
from contracts.models import Identifier, Instant, Model


class CentralWord(StrEnum):
    WORKING = "working"
    STARTING = "starting"
    AT_FAULT = "at_fault"


class CentralFaultCode(StrEnum):
    """What is wrong with Central, in the order it states them."""
    NOT_PLANNING = "not_planning"                # the scheduler is stale or stopped
    JOB_FAILING = "job_failing"                  # `job` names it
    BACKGROUND_STOPPED = "background_stopped"    # the worker
    NODES_UNREACHABLE = "nodes_unreachable"      # its hub does not answer
    HUB_NOT_SET_UP = "hub_not_set_up"            # no hub: shown, not counted
    PLANNING_LEFT_OUT = "planning_left_out"      # `scene_id` when an issue names one
    NO_INSTRUCTIONS = "no_instructions"          # `frames`: placed by Central, and their Node was not told
    BEHIND = "behind"                            # `frames`: they have carried on past the plan for too long


class FrameNamed(Model):
    id: Identifier
    name: str


class CentralFaultView(Model):
    """One fault. `severity` None: shown, and nobody is needed for it. `since` on Central's clock.
    `issues`: for `planning_left_out`, each of Central's own planning issues, for Details."""
    code: CentralFaultCode
    severity: NeedSeverity | None
    job: JobName | None = None
    scene_id: Identifier | None = None
    frames: tuple[FrameNamed, ...] = ()
    since: Instant | None = None
    issues: tuple[PlanningIssue, ...] = ()


class CentralJobView(Model):
    """One step of the scheduler (central/scheduler.py `StepHealth`), for Details."""
    name: JobName
    state: Literal["ok", "failing", "skipped"]
    last_success: Instant | None
    since: Instant | None
    reason: str | None


class CentralLayerView(Model):
    state: CentralWord
    faults: tuple[CentralFaultView, ...]
    jobs: tuple[CentralJobView, ...]


@dataclass(frozen=True, slots=True)
class CentralFacts:
    """`hub_since`: when the hub's reachability last changed. `nodes`: each Node's layers with the Frame
    on each of its ports, by port id."""
    scheduler: SchedulerFacts
    hub: HubState
    hub_since: float | None
    planning: PlanningOutcomeView
    nodes: Sequence[tuple[NodeLayersView, Mapping[str, PortFrame]]]


# The steps without which the show stops, and the one without which nobody knows whether it did (every
# Frame's kept word goes stale), and the one that keeps a bad release from staying; the others leave it running.
_ALARM_JOBS: Final = frozenset({JobName.RUNTIME, JobName.PLANNING, JobName.SETTLE, JobName.STATUS, JobName.VERSIONS})
_HUB_FAULTS: Final[Mapping[HubState, tuple[CentralFaultCode, NeedSeverity | None] | None]] = {
    "worker_stopped": (CentralFaultCode.BACKGROUND_STOPPED, NeedSeverity.ALARM),
    "unreachable": (CentralFaultCode.NODES_UNREACHABLE, NeedSeverity.ALARM),
    "no_hub": (CentralFaultCode.HUB_NOT_SET_UP, None),
    "reachable": None}
# What the Node says draws nothing on a Frame's port because Central told it nothing.
_NOT_TOLD: Final = frozenset({(FaultLayer.PORT, PortReason.NO_FRAME_PLACED), (FaultLayer.FRAME, PlayerReason.NO_PLAN)})


def central_layer(facts: CentralFacts, *, continuation_limit: float) -> CentralLayerView:
    """PURE. `continuation_limit`: how long a Frame may play Central's continuation before it counts as
    behind (central/frame_status/policy.py CONTINUATION_LIMIT_SECONDS, the one Home uses)."""
    faults = (*_scheduler(facts.scheduler), *_hub(facts), *_planning(facts.planning),
              *_instructions(facts, continuation_limit))
    if any(fault.severity is not None for fault in faults):
        state = CentralWord.AT_FAULT
    elif facts.scheduler.status is SchedulerStatus.STARTING:
        state = CentralWord.STARTING
    else:
        state = CentralWord.WORKING
    steps = facts.scheduler.steps
    return CentralLayerView(state=state, faults=faults, jobs=tuple(
        CentralJobView(name=name, state=steps[name].status, last_success=steps[name].last_success,
                       since=steps[name].since, reason=steps[name].reason) for name in JobName if name in steps))


def _scheduler(scheduler: SchedulerFacts) -> Iterator[CentralFaultView]:
    if scheduler.status in (SchedulerStatus.STALE, SchedulerStatus.STOPPED):
        yield CentralFaultView(code=CentralFaultCode.NOT_PLANNING, severity=NeedSeverity.ALARM)
    for name in JobName:
        step = scheduler.steps.get(name)
        if step is not None and step.status == "failing":
            yield CentralFaultView(code=CentralFaultCode.JOB_FAILING, job=name, since=step.since,
                                   severity=NeedSeverity.ALARM if name in _ALARM_JOBS else NeedSeverity.NOTICE)


def _hub(facts: CentralFacts) -> Iterator[CentralFaultView]:
    found = _HUB_FAULTS[facts.hub]
    if found is not None:
        code, severity = found
        yield CentralFaultView(code=code, severity=severity,
                               since=facts.hub_since if facts.hub == "unreachable" else None)


def _planning(outcome: PlanningOutcomeView) -> Iterator[CentralFaultView]:
    """Only what Central could not work out of itself (central/planning_codes.py `centrals_own`): a Scene's
    photo or Source trouble is the Scene's to state, and Central still works."""
    own = [issue for issue in outcome.issues if centrals_own(issue.code)]
    if own or outcome.dropped:
        yield CentralFaultView(code=CentralFaultCode.PLANNING_LEFT_OUT, severity=NeedSeverity.NOTICE, since=outcome.since,
                               scene_id=next((issue.scene_id for issue in own if issue.scene_id), None), issues=tuple(own))


def _instructions(facts: CentralFacts, continuation_limit: float) -> Iterator[CentralFaultView]:
    """Only what a reached Node says: what another last said may be long over."""
    untold: list[PortFrame] = []
    behind: list[tuple[PortFrame, float]] = []
    for layers, frames in facts.nodes:
        if layers.node.reach != "online":
            continue
        for port in layers.ports:
            frame = frames.get(port.output_id)
            if frame is None:
                continue
            if _not_told(port.no_picture):
                untold.append(frame)
            continuing = None if frame.report is None else frame.report.continuing_since
            if continuing is not None and facts.scheduler.now - continuing > continuation_limit:
                behind.append((frame, continuing))
    if untold:
        yield CentralFaultView(code=CentralFaultCode.NO_INSTRUCTIONS, severity=NeedSeverity.ALARM, frames=_named(untold))
    if behind:
        yield CentralFaultView(code=CentralFaultCode.BEHIND, severity=NeedSeverity.NOTICE,
                               frames=_named([frame for frame, _ in behind]), since=min(since for _, since in behind))


def _not_told(no_picture: NoPictureView | None) -> bool:
    return no_picture is not None and no_picture.overdue and (no_picture.layer, no_picture.reason) in _NOT_TOLD


def _named(frames: Sequence[PortFrame]) -> tuple[FrameNamed, ...]:
    return tuple(FrameNamed(id=frame.frame_id, name=frame.name)
                 for frame in sorted(frames, key=lambda frame: (frame.name, frame.frame_id)))


__all__ = ["CentralFacts", "CentralFaultCode", "CentralFaultView", "CentralJobView", "CentralLayerView", "CentralWord",
           "FrameNamed", "central_layer"]
