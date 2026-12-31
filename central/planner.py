"""Pure bounded rolling media selection; no acquisition or execution authority.

Each contribution's photos are the union of its Sources' whole pools (roadmap 4, C11): no
window and no candidate cap. A pool that has never completed a check still plays what it has
(C7: the last pool keeps playing while Immich is down). Follow-up S3: the Planner reads only the
top of each Scene's line from those pools, fresh every pass (`SceneLines`, `_read_lines`); every
photo stays reachable, as the line ranks it.

Decision 0036, As built: slice 3: the wall actions in force (`project(actions=...)`, read by
coordination under its lock) are applied before the walk (`_apply_wall_actions`): a layer Central
offered never changes under its id; an action withdraws it and what replaces it carries
`central/wall_actions/policy.py` `successor_id`.

Roadmap 5a (run ledger .claude/runs/photo-5a.md, slice W1): every Frame is planned together over
the plan horizon (an hour from coordination) by the wall assignment
(central/wall_plan/assignment.py); only its slots inside the preparation horizon become layers,
the rest is the tentative `Projection.plan`. Owner, 2026-10-11: "I suggest an algorithm that
computes all frame+photo assignments well in advance".
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import Field

from central.catalog import Candidate
from central.house_time.calculator import house_date
from central.house_time.model import HouseTime
from central.installation_models import FrameOutput
from central.planner_paced import Fill, PacedPlan, StandingPicture, is_paced, lay_out
from central.planner_resting import Covered, Rested, RestFacts, rejoining, rest
from central.planning_codes import CentralPlanningCode, PlanningCode, ScenePlanningCode
from central.runtime import (
    DEFAULT_PREFIX,
    PROGRAM_PREFIX,
    Intent,
    Runtime,
    RuntimeBudgetExceeded,
    RunView,
)
from central.wall_actions.model import Pause, Skip, WallActions
from central.wall_actions.policy import cut_anchor, listed_by_hand, pause_until, successor_id
from central.wall_plan.assignment import (
    FixedShowing,
    PlanWindow,
    Reservation,
    Slot,
    UnfilledReason,
    WallLimits,
    WallPlan,
    candidate_shape_fit,
    fit_of,
    fits_slot,
    frame_clock_uncertainty,
    layer_after_end,
    plan_wall,
    shape_bounds,
    still_bounds,
    useful_for,
    variant_usable,
)
from central.wall_plan.continuation import (
    ContinuationSegment,
    FrameExtent,
    ListedPhoto,
    continuation_lists,
)
from central.wall_plan.fit import Fits, FitTarget, fit_target
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.order import (
    LineAnswer,
    LineMember,
    LineQuery,
    SceneLine,
    SceneLines,
    ScenePass,
    ShapeBounds,
    SourceLine,
    WallHistory,
    last_shown_at,
    recent_assets,
    scene_passes,
)
from central.wall_plan.pace import PACED
from central.wall_plan.selection import crop_limit_of
from central.wall_plan.spares import SpareCandidate, SpareSource, enough_fitting, spare_allowance
from central.wall_plan.video_turns import AFTER_VIDEO, JOIN, Turn, after_video_id, turn_after
from contracts.continuation import resting_id
from contracts.models import (
    AfterEnd,
    Continuation,
    EndsEarly,
    Identifier,
    Instant,
    Layer,
    Model,
    OutputBinding,
    PhotoCrop,
    RestingShow,
    UnfilledSpan,
    stack_order,
    video_seconds,
)
from contracts.on_screen import Extent

LOG = logging.getLogger(__name__)


class PlanningError(ValueError):
    """The caller's input is inconsistent (a Frame bound twice, a pool keyed by another Source, a
    non-finite time). Raised within one Intent's `add`, it refuses that Intent alone
    (`intent_refused`); no budget raises it: a budget shortens the plan (`plan_shortened`)."""


# Roadmap 5a: how far ahead the wall plan reaches, every Frame together (owner, 2026-10-11: "an
# algorithm that computes all frame+photo assignments well in advance"; the plan horizon's 1 h
# default confirmed on the r2 gate page). Coordination's `plan_seconds` defaults to it.
PLAN_SECONDS = 3600.0


class PlannerLimits(Model):
    """The Planner's work budgets. Each one shortens or truncates what a pass returns, never
    refuses it: Runtime transitions (`max_events`) and layers inside the preparation horizon
    (`max_assignments`) cut the plan at one instant (`plan_shortened`); diagnostics past
    `max_diagnostics` are counted (`Projection.diagnostics_dropped`). Nothing here bounds how long
    a Scene's cycle is, how far ahead the wall plans, or how many Players, bindings or Sources it
    has: the Scene and the coordination limits own those."""

    max_events: int = Field(default=10000, ge=1)
    max_assignments: int = Field(default=4096, ge=1)
    max_acquisitions: int = Field(default=256, ge=1)
    max_diagnostics: int = Field(default=8192, ge=1)
    # Roadmap 5a: measurement requests per projection (central/wall_plan/assignment.py).
    max_measurements: int = Field(default=64, ge=0)
    # Follow-up S3: a Scene's line is read `hydrate_factor` members per slot at a time.
    hydrate_factor: int = Field(default=4, ge=1, le=64)
    # A stand-in (central/wall_plan/assignment.py `Placed.stand_in`) is offered only for a slot
    # starting within this many seconds of the pass; further out its slot waits for the photo
    # asked for (`photo_on_its_way`). Coordination sets it to two renewal steps (`over`).
    stand_in_lead_seconds: float = Field(default=60, gt=0, allow_inf_nan=False)

    @classmethod
    def over(cls, plan_seconds: float, horizon_seconds: float,
             renewal_seconds: float) -> PlannerLimits:
        """The budgets of a wall plan reading `plan_seconds` ahead, re-planned every
        `horizon_seconds` (roadmap 5a): the Runtime's transition budget was sized for one
        preparation horizon, so the plan gets it that many times over. A pass runs at every
        renewal step (`renewal_seconds`) while a Player has layers, so a slot two steps away is
        planned again at least once before it is one step away: a stand-in offered then leaves its
        Player a whole step to secure a photo already prepared."""
        return cls(max_events=cls().max_events * math.ceil(plan_seconds / horizon_seconds),
                   stand_in_lead_seconds=2 * renewal_seconds)


class AcquisitionRequest(Model):
    asset_id: str
    assignment_ids: tuple[str, ...]
    earliest_start: float


class MeasureRequest(Model):
    """Roadmap 5a: measure this photo's key content (the media worker's measurement task)."""

    asset_id: Identifier


class AssignmentSelection(Model):
    assignment_id: str
    asset_id: str | None = None
    locked: bool = False
    # Roadmap 5a (slice W1 sets them on every new media selection): its Scene and that Scene's
    # pass, which coordination records with the offer (central/wall_plan/ports.py ShownHistory).
    scene_id: str | None = None
    pass_number: int | None = Field(default=None, ge=1)


PlannedState = Literal["locked", "offered", "tentative", "unfilled"]


class PlannedPhoto(Model):
    """Roadmap 5a: one slot of the wall plan over the plan horizon. "locked": an offered or
    secured layer; "offered": a new layer in this projection; "tentative": beyond the preparation
    horizon, not yet a layer; "unfilled": no photo (`reason` says why)."""

    assignment_id: Identifier
    frame_id: Identifier
    start: Instant
    end: Instant
    state: PlannedState
    asset_id: Identifier | None = None
    crop: PhotoCrop | None = None
    reason: str | None = None


class Diagnostic(Model):
    code: PlanningCode      # closed: central/planning_codes.py, which also says who states it
    target: str | None = None
    assignment_id: str | None = None
    source_ref: str | None = None
    # The Run and Scene of the Intent it is about; `reason` says why for `intent_refused` (the
    # refusal's message) and `plan_shortened` (which budget cut the plan).
    run_id: str | None = None
    scene_id: str | None = None
    reason: str | None = None


class CueMember(Model):
    """One showing inside the preparation horizon that the Planner placed (or left unfilled, or
    on an unbound Frame) and that opens its Run (its layer awaits a grant, decision 0032), for
    coordination's cues (`Coordinator._groups`): a cue is the showings of one root starting to
    show at one instant. A refused or cut showing is never a member, so no cue waits on a layer
    that will not be offered."""

    assignment_id: str
    root_id: str
    target: str
    shows_from: float
    interval_end: float


class PlayerProposal(Model):
    player_id: str
    layers: tuple[Layer, ...]
    # Media Intents inside the preparation horizon that ended the pass with no layer.
    unfilled: tuple[UnfilledSpan, ...] = ()
    # Decision 0032 (slice B): each Run's continuation on each of this Player's Outputs past its
    # layers (central/wall_plan/continuation.py `continuation_lists`).
    continuations: tuple[Continuation, ...] = ()
    # Decision 0056: the photos each Output may list as spares now: (output id, asset id).
    may_spare: frozenset[tuple[str, str]] = frozenset()
    # Decision 0058: the shows nobody sees there, each Output's bottom to top.
    resting: tuple[RestingShow, ...] = ()


class Projection(Model):
    now: float
    horizon_end: float
    valid_until: float
    players: tuple[PlayerProposal, ...]
    acquisitions: tuple[AcquisitionRequest, ...]
    diagnostics: tuple[Diagnostic, ...]
    selections: tuple[AssignmentSelection, ...]
    # Roadmap 5a: the measurements this plan needs, and the whole wall plan (slice W1).
    measurements: tuple[MeasureRequest, ...] = ()
    plan: tuple[PlannedPhoto, ...] = ()
    # Diagnostics past `PlannerLimits.max_diagnostics`, counted, not kept.
    diagnostics_dropped: int = 0
    # The instant a budget cut the plan at (`plan_shortened`), None when whole: nothing but a
    # lock starts to show at or after it, and `valid_until` does not reach past it.
    cut: float | None = None
    # The showings coordination's cues group (`CueMember`): the one timeline walk is this one.
    cues: tuple[CueMember, ...] = ()

    def for_player(self, player_id: str) -> PlayerProposal | None:
        return next((player for player in self.players if player.player_id == player_id), None)


def eligible(candidate: Candidate, target: FitTarget, crop_limit: float,
             settings: FitSettings) -> bool:
    """Hard original-media policy, also applied to every authored alternative: the photo fit
    rule's size-only part (central/wall_plan/assignment.py `candidate_shape_fit` is None) on the
    Frame `target` at `crop_limit` with `settings`, at the candidate's readable size (by shape
    alone while it is not measured). Key content is judged by the wall assignment once
    measured."""
    return candidate_shape_fit(candidate, target, crop_limit, settings) is None


# What Central may revise on a layer it has already offered (each offered layer is a lock:
# its content and interval are fixed, as a Player secures it once it holds its bytes; so a
# stand-in is offered only near its start, `_settle_slot`): the arbitration; the fade-out, which a Finish or a
# follower revises (`runtime._may_hold_to_the_end`); and the after-state, which is not content
# (a Run's after-states are fixed by its Scene; migration 071 left in-flight endings'
# offered layers at "leave_as_is" while their Scene says "keep_nothing"); and whether it awaits a
# grant (decision 0032: a lock offered before that release has none, and reads False).
REVISABLE = frozenset({"priority", "root_order", "admission_order", "fade_out", "after_end",
                       "awaits_grant"})


def same_execution(first: Layer, second: Layer) -> bool:
    """The same execution of an assignment, up to what Central may revise (`REVISABLE`)."""
    return first.model_dump(exclude=REVISABLE) == second.model_dump(exclude=REVISABLE)


def assignment_id(intent: Intent) -> str:
    identity = json.dumps(
        [intent.run_id, intent.target, intent.phase, intent.interval_start, intent.interval_end],
        separators=(",", ":"), allow_nan=False,
    )
    return "assignment-" + hashlib.sha256(identity.encode()).hexdigest()[:32]


def _finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PlanningError(f"{name} must be a finite number")
    return float(value)


def _in_window(intent: Intent, window: PlanWindow) -> bool:
    """An Intent the plan horizon holds: on a Frame, showing before the plan's end, not over."""
    return (intent.kind != "actuator" and intent.shows_from < window.plan_end
            and intent.interval_end > window.now)


def _cut_instant(starts: Sequence[float], budget: int) -> float | None:
    """The one instant a plan holding more than `budget` showings is cut at: the start of the
    first showing past the budget, in start order (every showing starting at or after it is
    dropped, so each Frame's plan ends at the same instant). None within the budget."""
    if len(starts) <= budget:
        return None
    return sorted(starts)[budget]


Standing = Literal["usable", "preparing", "failed_to_prepare", "no_compatible_variant"]


def candidate_standing(candidate: Candidate, target: FitTarget, settings: FitSettings) -> Standing:
    """What planning does with one candidate eligible for a Frame, as to its prepared copy: a
    recorded preparation failure drops it; with no copy yet, a slot inside the preparation
    horizon requests one and a later slot may take it tentatively; a copy the Frame cannot draw
    (central/wall_plan/assignment.py `variant_usable`) is never taken. The operator candidates
    route serves it as is."""
    if candidate.preparation_failure:
        return "failed_to_prepare"
    if candidate.variant is None:
        return "preparing"
    return "usable" if variant_usable(candidate, target, settings) else "no_compatible_variant"


def _ends_early(item: _Pending, candidate: Candidate) -> EndsEarly:
    """What a video on the slot shows past its end (decision 0054): the Scene's choice, where its step
    lasts longer than it does."""
    pace = item.intent.pace
    duration = candidate.variant.duration if candidate.variant is not None else None
    if (duration is None or not is_paced(item.intent) or pace.kind != "one_video_leads"
            or pace.leader != "longest" or item.fields["end"] - item.fields["start"]
            <= video_seconds(duration, item.intent.lead_seconds) + JOIN):
        return "hold_last"
    return pace.ends_early


def _after_end(intent: Intent, *, still: bool) -> AfterEnd:
    """The layer's after-state: the authored one, except that only a still is kept
    (central/wall_plan/assignment.py `layer_after_end`)."""
    return layer_after_end(intent.after_end, "image" if still else "video")


# The diagnostic each unfilled slot inside the preparation horizon raises; a photo on its way
# raises none (central/planning_codes.py: no code for what the Planner does by design).
_UNFILLED_CODES: dict[UnfilledReason, ScenePlanningCode] = {
    "no_photo_fits": ScenePlanningCode.NO_ELIGIBLE_CANDIDATES,
    "no_photo_free": ScenePlanningCode.NO_PHOTO_FREE,
    "authored_no_eligible_alternative": ScenePlanningCode.AUTHORED_NO_ELIGIBLE_ALTERNATIVE,
}


# --- The wall actions (decision 0036, As built: slice 3) -------------------------------------------

_AFTER_PAUSE = ":after"   # the cause suffix of what follows a pause on its Frame (`_apply_pause`)


@dataclass(frozen=True, slots=True)
class _Successor:
    """What replaces withdrawn showings on one Frame from `start` to `end`: a cut (a Skip's, or the
    turn a pause ends in) planned as a slot under `identity`, or (`lock`) one already offered,
    kept as offered while its Run still plays there."""

    identity: str
    intent: Intent                   # the turn it replaces, its span moved to [start, end)
    avoid: frozenset[str] = frozenset()
    prefer: str | None = None
    lock: Layer | None = None


@dataclass(frozen=True, slots=True)
class _Held:
    """A pause's held layer on one Frame (its id `successor_id(anchor, pause)`), and its photo."""

    layer: Layer
    asset_id: str
    anchor_id: str


@dataclass(slots=True)
class _Applied:
    """What the wall actions in force change in one pass (`_apply_wall_actions`): showings set aside
    (`aside`, by their own ids), showings re-identified (`renamed`), the successors and held layers
    that replace them, the photos each hand-placed showing avoids (`avoid`, Never show for a Run
    admitted after the listing), the photos each showing's line passes over (`pass_over`, a Skip's
    on its Frame's next turn), the photos held off every other Frame meanwhile (`reserved`),
    and `never`, every listed photo's asset id."""

    aside: set[str] = field(default_factory=set)
    renamed: dict[str, str] = field(default_factory=dict)
    successors: list[_Successor] = field(default_factory=list)
    held: list[_Held] = field(default_factory=list)
    avoid: dict[str, frozenset[str]] = field(default_factory=dict)
    pass_over: dict[str, frozenset[str]] = field(default_factory=dict)
    reserved: list[Reservation] = field(default_factory=list)
    never: frozenset[str] = frozenset()
    paused: dict[str, list[tuple[float, float]]] = field(default_factory=dict)  # each Frame's pauses, from when to when
    # Decision 0043 (`_apply_videos`): offered layers kept whole that no turn of this pass names (a
    # video whose own turn is over, or the picture after one).
    kept: list[Layer] = field(default_factory=list)
    followed: set[str] = field(default_factory=set)     # the videos a picture of their Run follows


def show_now_starts(runs: Iterable[RunView], target: str) -> tuple[float, ...]:
    """When each Show now Run covering `target` (`frame:<id>`) started, sorted: a root Run admitted
    by a person (neither a Program's window nor the Default Scene: central/why/explain.py's kinds
    rule). What ends a pause there (`central/wall_actions/policy.py` `pause_until`)."""
    starts = set()
    for run in runs:
        activation = run.activation_id or run.run_id
        if (run.parent_id is None and target in run.participants
                and not activation.startswith((PROGRAM_PREFIX, DEFAULT_PREFIX))):
            starts.add(run.started_at)
    return tuple(sorted(starts))


def _moved(intent: Intent, start: float, end: float) -> Intent:
    """`intent` moved to [start, end), shown from `start` (no lead), each fade at most half of it."""
    half = (end - start) / 2
    return intent.model_copy(update={
        "interval_start": start, "shows_from": start, "interval_end": end,
        "fade_in_seconds": min(intent.fade_in_seconds, half),
        "fade_out_seconds": min(intent.fade_out_seconds, half)})


class _Frames:
    """Each Frame's showings of this pass, by target, in turn order: the reads every action takes."""

    def __init__(self, showings: Sequence[Intent]) -> None:
        self.on: dict[str, list[Intent]] = {}
        for intent in sorted(showings, key=lambda i: (i.interval_start, assignment_id(i))):
            self.on.setdefault(intent.target, []).append(intent)

    def turn_at(self, target: str, at: float) -> Intent | None:
        """The media turn shown on `target` at `at` (the greatest precedence covering it)."""
        covering = [i for i in self.on.get(target, ()) if i.kind == "media"
                    and i.interval_start <= at < i.interval_end]
        return max(covering, key=lambda i: i.precedence, default=None)

    def next_turn(self, intent: Intent) -> Intent | None:
        """The same Run's next turn on the same Frame."""
        return next((i for i in self.on.get(intent.target, ()) if i.run_id == intent.run_id
                     and i.interval_start >= intent.interval_end), None)

    def overlapping(self, target: str, start: float, end: float, *,
                    run_id: str | None = None) -> list[Intent]:
        return [i for i in self.on.get(target, ()) if i.interval_start < end
                and i.interval_end > start and (run_id is None or i.run_id == run_id)]


def _apply_wall_actions(actions: WallActions, showings: Sequence[Intent], runs: Sequence[RunView],
                        locks: Mapping[str, Layer], offered: frozenset[str], history: WallHistory,
                        now: float, guard: Callable[[str], float]) -> _Applied:
    """The wall actions in force as changes to this pass (`_Applied`). Pauses first: on a paused
    Frame a pause holds the photo and every skip inside it is moot. `guard(frame_id)` is the Frame's
    hand-over guard (central/wall_plan/assignment.py's rule). Pure."""
    applied = _Applied(never=frozenset(actions.never))
    frames = _Frames(showings)
    paused = applied.paused
    for pause in actions.pauses:
        for held in pause.held:
            span = _apply_pause(applied, frames, pause, held, runs, now)
            paused.setdefault(held.frame_id, []).append(span)
    by_frame: dict[str, list[Skip]] = {}
    for skip in actions.skips:
        if not any(start <= skip.at < until for start, until in paused.get(skip.frame_id, ())):
            by_frame.setdefault(skip.frame_id, []).append(skip)
    for frame_id, skips in sorted(by_frame.items()):
        _apply_skips(applied, frames, sorted(skips, key=lambda s: (s.at, str(s.skip_id))),
                     locks, offered, now, guard(frame_id))
    if actions.never:
        _apply_never(applied, actions, frames, runs, locks, history, now)
    return applied


def _apply_pause(applied: _Applied, frames: _Frames, pause: Pause, held, runs: Sequence[RunView],
                 now: float) -> tuple[float, float]:
    """One Frame of a pause: its held layer while the pause holds (`pause_until` after `now`);
    every showing there from `started_at` to that instant set aside; the turn it ends in cut from
    then (`cut_anchor`), and each later showing of the pause's span re-identified, so nothing Central
    offered before the pause comes back with other content. Answers the span it holds."""
    target = "frame:" + held.frame_id
    cause = str(pause.pause_id)
    until = pause_until(pause, held.frame_id, show_now_starts(runs, target))
    if until > now:
        layer = Layer.model_validate({
            **held.layer.model_dump(), "assignment_id": successor_id(held.layer.assignment_id, cause),
            "start": pause.started_at, "end": pause.ends_at, "fade_in": 0.0,
            "fade_out": min(held.layer.fade_out, pause.ends_at - pause.started_at),
            "awaits_grant": False})
        applied.held.append(_Held(layer=layer, asset_id=held.asset_id,
                                  anchor_id=held.layer.assignment_id))
    after = cause + _AFTER_PAUSE
    extended: dict[str, float] = {}   # each Run whose cut turn reaches past its next turn: to where
    for intent in frames.overlapping(target, pause.started_at, max(pause.ends_at, until)):
        own = assignment_id(intent)
        if intent.interval_start < until or intent.interval_start < extended.get(intent.run_id, -math.inf):
            applied.aside.add(own)
            if intent.interval_end > until and intent.interval_start < until:
                nxt = frames.next_turn(intent)
                end = cut_anchor(intent.interval_end, None if nxt is None else nxt.interval_end,
                                 until, intent.interval_end - intent.interval_start)
                if end > intent.interval_end:
                    extended[intent.run_id] = end
                applied.successors.append(_Successor(identity=successor_id(own, after),
                                                     intent=_moved(intent, until, end)))
        else:
            applied.renamed[own] = successor_id(own, after)
    # The next turn a cut took past the pause's span, of the cut turn's own Run alone: another Run's
    # showings there (a Show now started after the pause) are its own.
    for run_id, extended_to in extended.items():
        for intent in frames.overlapping(target, until, extended_to, run_id=run_id):
            applied.aside.add(assignment_id(intent))
            applied.renamed.pop(assignment_id(intent), None)
    return pause.started_at, until


def _apply_skips(applied: _Applied, frames: _Frames, skips: Sequence[Skip],
                 locks: Mapping[str, Layer], offered: frozenset[str], now: float,
                 guard: float) -> None:
    """One Frame's skips, by `at`: each a successor from `at` to its cut's end (`cut_anchor`), or the
    one already offered (`lock`), over every showing of its Run there, which are set aside; its
    photo `avoid`ed there and held off every other Frame until the successor ends. A later skip
    inside an earlier successor withdraws it, reaches at least to its end and avoids its photos too.
    The turn after each successor passes over its photos (`_after_successor`)."""
    kept: list[tuple[_Successor, Skip]] = []
    for skip in skips:
        target = "frame:" + skip.frame_id
        identity = successor_id(skip.skipped, str(skip.skip_id))
        lock = locks.get(identity)
        if lock is not None and lock.frame_id == skip.frame_id:
            start, end, run_id, template = lock.start, lock.end, lock.run_id, None
        else:
            lock, anchor = None, frames.turn_at(target, skip.at)
            if anchor is None and skip.skipped in offered:
                # Its turn ended before this first pass after it; what it withdraws still plays.
                anchor = frames.turn_at(target, now)
            if anchor is None:
                continue
            nxt = frames.next_turn(anchor)
            start, run_id, template = skip.at, anchor.run_id, anchor
            end = cut_anchor(anchor.interval_end, None if nxt is None else nxt.interval_end, skip.at,
                             anchor.interval_end - anchor.interval_start)
        avoid = frozenset({skip.avoid})
        if kept and start < kept[-1][0].intent.interval_end:
            earlier, _ = kept.pop()
            avoid |= earlier.avoid
            # A video's end is its own, not a turn's (decision 0043): what follows it is planned anew.
            if lock is None and not (earlier.lock is not None and _is_video(earlier.lock)):
                end = max(end, earlier.intent.interval_end)
        if end <= now or end <= start:
            continue
        covered = frames.overlapping(target, start, end, run_id=run_id)
        if not covered:
            continue   # its Run no longer plays on the Frame
        kept.append((_Successor(
            identity=identity, intent=_moved(template or covered[0], start, end),
            avoid=avoid, prefer=skip.prefer, lock=lock), skip))
        applied.reserved.append(Reservation(
            frame_id=skip.frame_id, asset_id=skip.avoid,
            extent=Extent(start=min(start, now) - guard, end=end + guard)))
    # A successor a later skip withdrew stays withdrawn once that skip's own is over: a video's end is
    # its own (decision 0043), so it can lie past the end of what replaced it.
    withdrawn = {skip.skipped for skip in skips}
    kept = [each for each in kept if each[0].identity not in withdrawn]
    for successor, _ in kept:
        applied.aside.update(assignment_id(intent) for intent in frames.overlapping(
            successor.intent.target, successor.intent.interval_start, successor.intent.interval_end,
            run_id=successor.intent.run_id))
    if not skips:
        return
    # A turn re-planned after a successor keeps its newest offered id, the successor over or not.
    replaced = applied.aside | set(applied.renamed)     # by a pause, or by these skips' successors
    causes = [str(skip.skip_id) for skip in skips]
    before: dict[str, str] = {}     # each re-planned turn's offered id before its newest
    for intent in frames.on.get("frame:" + skips[0].frame_id, ()):
        own = assignment_id(intent)
        if own not in replaced and len(chain := _offered_chain(own, causes, locks)) > 1:
            applied.renamed[own] = chain[-1]
            before[own] = chain[-2]
    for successor, skip in kept:
        applied.successors.append(successor)
        if successor.lock is None or not _is_video(successor.lock):
            _after_successor(applied, frames, successor, str(skip.skip_id), locks, now, replaced, before)
        # else the picture after a video passed them over when it was placed (assignment `_after_video`).


def _offered_chain(own: str, causes: Sequence[str], locks: Mapping[str, Layer]) -> list[str]:
    """The ids a turn was offered under, from `own`: each the successor id a skip re-planned the one
    before under (`_after_successor`), the last its id now."""
    chain = [own]
    for _ in causes:
        offered = next((renamed for cause in causes
                        if (renamed := successor_id(chain[-1], cause)) in locks), None)
        if offered is None:
            break
        chain.append(offered)
    return chain


def _after_successor(applied: _Applied, frames: _Frames, successor: _Successor, cause: str,
                     locks: Mapping[str, Layer], now: float, replaced: set[str],
                     before: Mapping[str, str]) -> None:
    """The same Run's next turn on the Frame after a Skip's successor passes over the skipped photos
    (central/wall_plan/assignment.py `Slot.pass_over`: taken only when nothing else fits and is
    free, so the Frame is never blank for them). Offered holding
    one of them and not started, its layer is withdrawn and the turn re-planned under
    `successor_id(its offered id, cause)`, as Never show withdraws an unstarted lock; a lock of
    another photo is kept, and so is one this skip re-planned already (`before` names the id it was
    re-planned from): it passed over these photos, so one it holds is the fallback, never withdrawn
    again at the next pass. A hand-placed turn keeps its photo, and a turn another action already
    replaces (`replaced`) is that action's."""
    following = frames.next_turn(successor.intent)
    if following is None or following.asset_refs:
        return
    own = assignment_id(following)
    if own in replaced:
        return
    applied.pass_over[own] = applied.pass_over.get(own, frozenset()) | successor.avoid
    offered = applied.renamed.get(own, own)
    lock = locks.get(offered)
    if lock is None or lock.presentation != "media" or lock.variant is None:
        return
    if own in before and successor_id(before[own], cause) == offered:
        return
    if lock.start > now and lock.variant.asset_id in successor.avoid:
        applied.renamed[own] = successor_id(offered, cause)


def _apply_never(applied: _Applied, actions: WallActions, frames: _Frames,
                 runs: Sequence[RunView], locks: Mapping[str, Layer], history: WallHistory,
                 now: float) -> None:
    """The Never show list: an offered layer of a listed photo that has not started and was not
    placed by hand is withdrawn, its showing re-identified under the entry (and kept so while that
    successor stands); a hand-placed showing of a Run admitted after the listing avoids the photo."""
    admitted = {run.run_id: run.started_at for run in runs if run.parent_id is None}
    selected = {showing.assignment_id: showing.asset_id for showing in history.selected}
    for intents in frames.on.values():
        for intent in intents:
            own = assignment_id(intent)
            if own in applied.aside or own in applied.renamed:
                continue
            if intent.asset_refs:
                started = admitted.get(intent.root_id)
                listed = listed_by_hand(intent.asset_refs, actions.never, started)
                if listed:
                    applied.avoid[own] = listed
                continue
            lock = locks.get(own)
            if lock is None and intent.shows_from <= now:
                # The listed layer was a video, over before its turn is: its replacement stands.
                renamed = next((again for entry in actions.never.values() if (again := successor_id(
                    own, str(entry.entry_id))) in locks), None)
                if renamed is not None:
                    applied.renamed[own] = renamed
            if lock is None or lock.presentation != "media":
                continue
            photo = selected.get(own) or (lock.variant.asset_id if lock.variant else None)
            entry = actions.never.get(photo) if photo is not None else None
            if entry is None:
                continue
            renamed = successor_id(own, str(entry.entry_id))
            if lock.start > now or renamed in locks:
                applied.renamed[own] = renamed


# --- Videos already offered (decision 0043) --------------------------------------------------------

def _is_video(layer: Layer) -> bool:
    return layer.variant is not None and layer.variant.duration is not None


def _sequence(intent: Intent) -> str:
    """The turns a video may run into: its Run's body, or its Run's ending, never one into the other."""
    return intent.run_id if intent.phase == "body" else f"{intent.run_id}:{intent.phase}"


@dataclass(frozen=True, slots=True)
class _Played:
    """A picture Central already offered: one still in force, or one that is over."""

    identity: str
    start: float
    end: float


def _apply_videos(applied: _Applied, showings: Sequence[Intent], runs: Sequence[RunView],
                  locks: Mapping[str, Layer], offered: frozenset[str], history: WallHistory,
                  actions: WallActions, now: float) -> None:
    """What the videos Central offered change in this pass, after the wall actions (decision 0043).

    What was offered is the fact: an offered layer is never set aside here, the picture after a video
    is found again by its id, and only turns not offered yet are set aside or added
    (central/wall_plan/video_turns.py). A video whose own turn is over, and the picture after one, are
    kept while on screen and in their Player's latest offer (`offered`), past their Run's end too,
    unless the Run was cancelled, its Scene's ending has covered them or a wall action withdrew them.
    A turn whose picture is over (`history`) is never planned again: its id names that picture. Pure."""
    phases = {run.run_id: run.phase for run in runs}
    withdrawn = {skip.skipped for skip in actions.skips}
    for pause in actions.pauses:
        for held in pause.held:
            own = held.layer.assignment_id
            withdrawn |= {own, successor_id(own, str(pause.pause_id))}
    endings: dict[tuple[str, str], Intent] = {}
    turns: dict[tuple[str, str], list[Intent]] = {}
    for intent in sorted(showings, key=lambda i: i.interval_start):
        if intent.phase == "outro":
            endings.setdefault((intent.run_id, intent.target), intent)
        if intent.kind == "media":
            turns.setdefault((_sequence(intent), intent.target), []).append(intent)
    layers: dict[tuple[str, str], list[Layer]] = {}
    for layer in locks.values():
        if layer.presentation != "media" or layer.end <= now or layer.assignment_id not in offered:
            continue
        target = f"frame:{layer.frame_id}"
        ending = endings.get((layer.run_id, target))
        in_ending = ending is not None and layer.start >= ending.shows_from - JOIN
        layers.setdefault((_sequence(ending) if ending is not None and in_ending else layer.run_id,
                           target), []).append(layer)
    over = {row.assignment_id: _Played(row.assignment_id, row.start, row.end)
            for row in (*history.shown, *history.selected) if row.end <= now}
    for key in sorted(turns.keys() | layers.keys()):
        on_frame = _VideoTurns(applied, key, turns.get(key, []), layers.get(key, []), locks,
                               over, actions.never, now)
        ending = endings.get(key)
        covered = ending is not None and ending.shows_from + ending.fade_in_seconds <= now
        on_frame.follow(withdrawn, lambda layer: (
            not covered and phases.get(layer.run_id, "cancelled") != "cancelled"))


class _VideoTurns:
    """`_apply_videos` for one Run's body or ending on one Frame."""

    def __init__(self, applied: _Applied, key: tuple[str, str], turns: list[Intent],
                 layers: list[Layer], locks: Mapping[str, Layer], over: Mapping[str, _Played],
                 never: Mapping, now: float) -> None:
        self.locks = locks
        self.applied, self.turns, self.over, self.never, self.now = applied, turns, over, never, now
        self.layers = {layer.assignment_id: layer for layer in sorted(layers, key=lambda i: i.start)}
        self.last = max((turn.interval_end for turn in turns), default=-math.inf)
        # Each turn's id in this pass, by its own; a turn a wall action set aside has none.
        self.ids = {own: applied.renamed.get(own, own) for turn in turns
                    if (own := assignment_id(turn)) not in applied.aside}
        self.successors = {successor.identity: successor for successor in applied.successors
                           if (_sequence(successor.intent), successor.intent.target) == key}
        self.done: set[str] = set()
        self.gone: set[str] = set()

    def follow(self, withdrawn: set[str], plays_on: Callable[[Layer], bool]) -> None:
        """Every video in force, and what is on screen after one, with what follows each; none that a
        wall action withdrew (`withdrawn`), nor the picture that was to follow it."""
        ends = [turn.interval_end for turn in self.turns if turn.interval_end > self.now][:3]
        self.gone = withdrawn | {after_video_id(video, end) for video in withdrawn
                            for end in (*ends, *(layer.end for layer in self.layers.values()))}
        planned: dict[str, Intent] = {
            self.ids[own]: turn for turn in self.turns if (own := assignment_id(turn)) in self.ids}
        planned |= {identity: successor.intent for identity, successor in self.successors.items()}
        found: list[tuple[_Played, Intent | None]] = []
        for identity, layer in self.layers.items():
            if identity in planned:
                if _is_video(layer):
                    # A successor already offered is known by its layer alone: its turn is not kept.
                    found.append((_played(layer), None if identity in self.successors
                                  else planned[identity]))
            elif (layer.start <= self.now and identity not in self.gone and plays_on(layer)
                  and (_is_video(layer) or identity.startswith(AFTER_VIDEO))):
                self._keep(layer)
                self._set_aside(-math.inf, layer.end)
                for earlier, successor in list(self.successors.items()):
                    if earlier not in self.layers and successor.intent.interval_start < layer.start:
                        self._drop(earlier, successor.intent)       # it is over: this one follows it
                found.append((_played(layer), None))
        for identity, turn in planned.items():
            if identity in self.over and identity not in self.layers:
                self._drop(identity, turn)
                found.append((self.over[identity], turn))
        for played, turn in sorted(found, key=lambda each: each[0].start):
            self._chain(played, turn)

    def _keep(self, layer: Layer) -> None:
        """Keep an offered layer whole; it is no Run's first turn any more, so it awaits no grant."""
        self.applied.kept.append(layer.model_copy(update={"awaits_grant": False}))

    def _drop(self, identity: str, turn: Intent) -> None:
        if (successor := self.successors.pop(identity, None)) is not None:
            self.applied.successors.remove(successor)
            return
        own = assignment_id(turn)
        self.applied.aside.add(own)
        self.applied.renamed.pop(own, None)

    def _set_aside(self, start: float, end: float, own: Intent | None = None) -> None:
        """No picture not offered yet takes a turn inside [start, end), `own` excepted."""
        for turn in self.turns:
            if (turn is not own and turn.interval_start < end - JOIN and turn.interval_end > start + JOIN
                    and self.ids.get(assignment_id(turn)) not in self.layers):
                self._drop("", turn)

    def _chain(self, played: _Played, own: Intent | None) -> None:
        """What follows `played`, whose turn is `own` (None: not known any more), and what follows
        that, to the first picture not offered yet or that ends as a turn does."""
        while played.identity not in self.done:
            self.done.add(played.identity)
            # The turns it can end in: its own, then those no offered picture holds.
            open_turns = sorted([turn for turn in self.turns if turn is not own
                                 and self.ids.get(assignment_id(turn)) not in self.layers
                                 and (own is None or turn.interval_start >= own.interval_end - JOIN)]
                                + ([own] if own is not None else []), key=lambda t: t.interval_start)
            follower, end, identity = self._offered_after(played) or (None, None, "")
            if follower is None and any(played.end + JOIN < layer.start <= self.now
                                        for layer in self.layers.values()):
                return               # what followed it is over and was not reported seen: a later one is on
            if end is None:
                after = turn_after(played.end, [Turn(str(at), turn.interval_start, turn.interval_end)
                                                for at, turn in enumerate(open_turns)],
                                   open_turns[0].turn_seconds if open_turns else 0)
                if after is not None:
                    end, rejoined = after.end, open_turns[int(after.rejoins.turn_id)]
                    identity = self._name(played.identity, end)
            else:
                rejoined = next((turn for turn in self.turns if turn.interval_end >= end - JOIN),
                                self.turns[-1] if self.turns else None)
            if end is not None and identity in self.gone:
                return               # withdrawn while the video's last seconds play: its successor follows
            began = own.interval_start if own is not None else played.end - JOIN
            self._set_aside(began, played.end if end is None else end, own)
            if end is None:
                return
            self.applied.followed.add(played.identity)
            if rejoined is None:      # its Run has no turn left: the picture on screen is its last
                return
            lead = min(rejoined.lead_seconds, (played.end - played.start) / 2)
            turn = rejoining(rejoined, played.end, end, lead)
            if follower is not None:
                if follower.assignment_id not in self.done and all(
                        kept.assignment_id != follower.assignment_id for kept in self.applied.kept):
                    self._keep(follower)
                played, own = _played(follower), turn
                continue
            if (gone := self.over.get(identity)) is not None:
                played, own = gone, turn
                continue
            self.applied.successors.append(_Successor(identity=identity, intent=turn))
            return

    def _name(self, video_id: str, end: float) -> str:
        """The id a new picture after a video is planned under: the first no picture was offered
        under yet (one withdrawn by Never show keeps its id)."""
        name = after_video_id(video_id, end)
        if name not in self.locks:
            return name
        entries = sorted(self.never.values(), key=lambda entry: (entry.listed_at, str(entry.entry_id)))
        return next((again for entry in entries if (again := after_video_id(
            video_id, end, str(entry.entry_id))) not in self.locks), name)

    def _offered_after(self, played: _Played) -> tuple[Layer | None, float, str] | None:
        """The offered picture after `played`, when its turn ends (a video there has its own end) and
        its id. One not started is found by its id, which holds that end: when its Run now ends
        sooner, no turn ends there, and the last one is planned anew. None for the layer: its photo
        was listed (Never show) before it started, and the id is its replacement's."""
        ends = [turn.interval_end for turn in self.turns if turn.interval_end > played.end + JOIN][:3]
        for identity, layer in self.layers.items():
            if not (identity.startswith(AFTER_VIDEO) and played.start < layer.start <= played.end + JOIN):
                continue
            for end in ends:
                if identity == after_video_id(played.identity, end) or any(
                        identity == after_video_id(played.identity, end, str(entry.entry_id))
                        for entry in self.never.values()):
                    listed = (self.never.get(layer.variant.asset_id)
                              if layer.variant is not None and layer.start > self.now else None)
                    if listed is None:
                        return layer, end, identity
                    return None, end, after_video_id(played.identity, end, str(listed.entry_id))
            if layer.start <= self.now:
                return layer, layer.end, identity
        return None


def _played(layer: Layer) -> _Played:
    return _Played(layer.assignment_id, layer.start, layer.end)


@dataclass(frozen=True, slots=True)
class _Pending:
    """A media slot waiting for the wall assignment, with what its layer needs."""

    intent: Intent
    player_id: str
    fields: dict
    slot: Slot


class _ProjectionBuilder:
    def __init__(
        self,
        *,
        bindings_by_player: Mapping[str, Sequence[OutputBinding]],
        sources: Mapping[str, SourceLine],
        lines: SceneLines,
        authored: Mapping[str, Candidate],
        locks: Mapping[str, Layer],
        limits: PlannerLimits,
        settings: FitSettings,
        frame_outputs: Mapping[str, FrameOutput],
        house: HouseTime,
        actions: _Applied | None = None,
        paced: PacedPlan | None = None,
        spare_source: SpareSource | None = None,
        rested: Rested | None = None,
    ) -> None:
        self.house = house          # On this day's date (roadmap 2b)
        # Decision 0036, slice 3: what the wall actions change this pass; `fixed_photos` the
        # photo of each layer they keep whole (a held layer, an offered successor).
        self.actions = actions or _Applied()
        self.paced = paced or PacedPlan()      # decision 0054 (central/planner_paced.py)
        self.spare_source = spare_source or SpareSource()      # decision 0056
        self.rested = rested or Rested()       # decision 0058 (central/planner_resting.py)
        self.rests: dict[str, Covered] = {}         # by the slot its resting picture is chosen in
        self.resting: dict[str, list[tuple[Covered, Layer]]] = {}      # by Player
        self.may_spare: dict[str, set[tuple[str, str]]] = {}
        self.fitting: dict[tuple, int] = {}         # this pass's counts (`_fitting`)
        self.fixed_photos: dict[str, str] = {}
        self.offered_fixed: list[PlannedPhoto] = []
        self.limits, self.sources, self.lines, self.authored, self.locks = (
            limits, sources, lines, authored, locks)
        self.failure_checks: list[tuple[Intent, str, str]] = []
        self.read_by_key: dict[str, dict[str, Candidate]] = {}
        self.settings, self.frame_outputs = settings, frame_outputs
        self.frames: dict[str, tuple[str, OutputBinding]] = {}
        self.layers: dict[str, list[Layer]] = {player: [] for player in bindings_by_player}
        self.diagnostics: dict[tuple, Diagnostic] = {}
        self.diagnostics_dropped = 0
        self.selections: list[AssignmentSelection] = []
        self.seen: set[str] = set()
        self.used_locks: dict[str, Layer] = {}
        self.fixed: list[FixedShowing] = []
        self.pending: list[_Pending] = []
        self.pool_refs: dict[str, tuple[str, ...]] = {}
        self.now = -math.inf
        self.cut: float | None = None
        self.cues: dict[str, CueMember] = {}
        # Decision 0043: every showing planned, by id, each video at its own end.
        self.turns: dict[str, Intent] = {}
        self.wanted: dict[str, tuple[str, UnfilledSpan]] = {}   # media Intents inside the horizon
        self.awaited: set[str] = set()     # slots left unfilled with a photo on its way
        # Decision 0032, set by `plan`: the walk's committed extents and each offered media
        # layer's photo, for the continuation lists.
        self.on_screen: tuple = ()
        self.photo_of: dict[str, str] = {}
        self._validate_inputs(bindings_by_player)

    def _validate_inputs(self, bindings: Mapping[str, Sequence[OutputBinding]]) -> None:
        for source, line in self.sources.items():
            if line.source_ref != source:
                raise PlanningError("source pool key does not match its immutable source reference")
        for key, layer in self.locks.items():
            if key != layer.assignment_id:
                raise PlanningError("locked assignment key mismatch")
        for player, outputs in bindings.items():
            local_outputs = set()
            for binding in outputs:
                target = f"frame:{binding.frame_id}"
                if target in self.frames:
                    raise PlanningError("a Frame may have only one current binding")
                if binding.output_id in local_outputs:
                    raise PlanningError("duplicate Output within a Player")
                local_outputs.add(binding.output_id)
                self.frames[target] = (player, binding)

    def diagnose(
        self, code: PlanningCode, *, intent: Intent | None = None,
        assignment: str | None = None, source: str | None = None, reason: str | None = None,
    ) -> None:
        """Record one diagnostic, once per (code, Intent, assignment, Source, reason); past
        `max_diagnostics` it is counted, not kept."""
        key = (code, intent.run_id if intent else None, intent.target if intent else None,
               assignment, source, reason)
        if key in self.diagnostics:
            return
        if len(self.diagnostics) >= self.limits.max_diagnostics:
            self.diagnostics_dropped += 1
            return
        self.diagnostics[key] = Diagnostic(
            code=code, target=intent.target if intent else None, assignment_id=assignment,
            source_ref=source, run_id=intent.run_id if intent else None,
            scene_id=intent.scene_id if intent else None, reason=reason,
        )

    def cut_at(self, instant: float, reason: str) -> None:
        """The one cut rule: a budget shortens the plan at `instant` (`plan_shortened`, `reason`
        the budget). Every showing starting to show at or after the earliest cut is left out,
        except a lock (already offered content, never withdrawn by a budget), and the plan is
        valid no further than the cut (`result`)."""
        self.cut = instant if self.cut is None else min(self.cut, instant)
        self.diagnose(CentralPlanningCode.PLAN_SHORTENED, reason=reason)

    def past_cut(self, start: float, identity: str) -> bool:
        """Whether a showing starting to show at `start` is left out by the cut (`cut_at`)."""
        return self.cut is not None and start >= self.cut and identity not in self.locks

    def refuse(self, intent: Intent, error: Exception, identity: str | None = None) -> None:
        """One showing (or one Scene's showings) the Planner could not plan: `intent_refused`
        naming its Scene and Run, and no cue waits on it."""
        if identity is not None:
            self.cues.pop(identity, None)
        self.diagnose(CentralPlanningCode.INTENT_REFUSED, intent=intent, reason=_refusal(error))

    def _source_diagnostics(self, intent: Intent, identity: str) -> None:
        for source in intent.source_refs if not intent.asset_refs else ():
            line = self.sources.get(source)
            if line is None:
                self.diagnose(ScenePlanningCode.SOURCE_MISSING, intent=intent, assignment=identity,
                              source=source)
            elif line.empty:
                self.diagnose(ScenePlanningCode.SOURCE_EMPTY if line.ready
                              else ScenePlanningCode.SOURCE_NOT_READY,
                              intent=intent, assignment=identity, source=source)
            else:   # judged over the photos this pass reads (`_failure_diagnostics`)
                self.failure_checks.append((intent, identity, source))

    @staticmethod
    def _layer_fields(intent: Intent, binding: OutputBinding, identity: str) -> dict:
        return dict(
            assignment_id=identity, run_id=intent.run_id,
            output_id=binding.output_id, frame_id=binding.frame_id,
            binding_generation=binding.generation,
            # The layer lasts while its photo can be seen: from when it starts to show (a
            # cross-fade's lead included, central/runtime.py `_transition_at`) to its cut; a
            # video starts as it appears.
            start=intent.shows_from, end=intent.interval_end,
            media_origin=intent.shows_from,
            priority=intent.priority, root_order=intent.root_order,
            admission_order=intent.admission_order,
            opacity=intent.base_opacity,
            fade_in=intent.fade_in_seconds, fade_out=intent.fade_out_seconds,
            # Decision 0032: a grant only for a change, the Run's first turn on the wall.
            awaits_grant=intent.cycle_index == 0,
        )

    def identity_of(self, intent: Intent) -> str | None:
        """The id a showing is planned under this pass: its own, or the one a wall action gave it
        (`_Applied.renamed`); None when an action set it aside."""
        own = assignment_id(intent)
        if own in self.actions.aside:
            return None
        return self.actions.renamed.get(own, own)

    def add(self, intent: Intent, window: PlanWindow, successor: _Successor | None = None) -> None:
        """One Intent of the plan horizon: a lock or a black layer is fixed (a layer when it
        starts inside the preparation horizon); a media Intent becomes a wall-plan slot. Each
        starts when its photo starts to show (`Intent.shows_from`). One placed inside the
        preparation horizon (or a lock) whose layer awaits a grant (its Run's first turn,
        decision 0032) is a cue member; one that raises adds nothing. A wall action's `successor`
        is planned the same way under its own id, never awaiting a grant and never a cue member;
        a showing an action set aside or re-identified is not placed under its own id, so the next
        offer withdraws that layer."""
        if not _in_window(intent, window):
            return
        identity = successor.identity if successor is not None else self.identity_of(intent)
        if identity is None or identity in self.seen:
            return
        self.seen.add(identity)
        intent = self._as_offered(intent, identity)
        self.turns[identity] = intent
        self._want(intent, window, identity)
        self._place(intent, window, identity, successor)
        if successor is None and (
                intent.shows_from < window.preparation_end or identity in self.locks):
            self._cue(intent, identity)

    def _as_offered(self, intent: Intent, identity: str) -> Intent:
        """`intent` with the end its offered video has (decision 0043), which no longer fades out
        when a cross-fade follows it; any other showing as it is."""
        lock = self.locks.get(identity)
        if lock is None or not _is_video(lock) or intent.kind != "media":
            return intent
        followed = intent.lead_seconds > 0 and (
            identity in self.actions.followed or lock.end < intent.interval_end - JOIN)
        fade_out = 0.0 if followed else min(intent.fade_out_seconds,
                                            max(0.0, lock.end - lock.start - lock.fade_in))
        return intent.model_copy(update={"interval_end": lock.end, "fade_out_seconds": fade_out})

    def _want(self, intent: Intent, window: PlanWindow, identity: str) -> None:
        """Record an Intent inside the preparation horizon on a bound Frame, before anything can
        refuse it: `_unfilled` makes every one that ends the pass with no layer a span, so no
        refusal path can forget one. A black Intent always ends with its layer, so never one."""
        owner = self.frames.get(intent.target)
        if owner is not None and intent.shows_from < window.preparation_end:
            self.wanted[identity] = (owner[0], UnfilledSpan(
                output_id=owner[1].output_id, start=intent.shows_from, end=intent.interval_end))

    def _unfilled(self, player: str, layers: Sequence[Layer]) -> tuple[UnfilledSpan, ...]:
        """`player`'s wanted showings that have no layer and are not past the cut, one span each,
        `on_its_way` where a photo was asked for its slot (`awaited`)."""
        placed = {layer.assignment_id for layer in layers}
        spans = [span.model_copy(update={"on_its_way": identity in self.awaited})
                 for identity, (owner, span) in self.wanted.items()
                 if owner == player and identity not in placed
                 and not self.past_cut(span.start, identity)]
        return tuple(sorted(spans, key=lambda span: (span.output_id, span.start)))

    def _place(self, intent: Intent, window: PlanWindow, identity: str,
               successor: _Successor | None = None) -> None:
        inside = intent.shows_from < window.preparation_end
        owner = self.frames.get(intent.target)
        if owner is None:
            if inside:
                self.diagnose(CentralPlanningCode.FRAME_UNBOUND, intent=intent, assignment=identity)
            return
        player, binding = owner
        fields = self._layer_fields(intent, binding, identity)
        if successor is not None:
            fields["awaits_grant"] = False
        if intent.kind == "media" and inside:
            self._source_diagnostics(intent, identity)
        locked = self.locks.get(identity)
        if locked is not None:
            expected_kind = "black" if intent.kind == "black" else "media"
            if any(
                getattr(locked, field) != value
                for field, value in fields.items() if field not in REVISABLE
            ) or locked.presentation != expected_kind:
                self.diagnose(CentralPlanningCode.LOCK_STALE_AUTHORITY, intent=intent,
                              assignment=identity)
                return
            revised = {**fields, "after_end": _after_end(
                intent, still=locked.variant is not None and locked.variant.media_type != "video/mp4")}
            layer = Layer.model_validate({
                **locked.model_dump(), **{field: revised[field] for field in REVISABLE},
            })
            self.used_locks[identity] = layer
            self.layers[player].append(layer)
            self.selections.append(AssignmentSelection(assignment_id=identity, locked=True))
            return
        if intent.kind == "black":
            after_end = _after_end(intent, still=False)
            showing = FixedShowing(
                slot_id=identity, frame_id=binding.frame_id, asset_id=None,
                start=intent.shows_from, end=intent.interval_end,
                fade_in=intent.fade_in_seconds, after_end=after_end)
            layer = Layer(**fields, presentation="black", after_end=after_end) if inside else None
            self.fixed.append(showing)
            if layer is not None:
                self.layers[player].append(layer)
            return
        authored = bool(intent.asset_refs)
        pool = "" if authored else json.dumps(list(intent.source_refs), separators=(",", ":"))
        pending = _Pending(intent=intent, player_id=player, fields=fields, slot=Slot(
            slot_id=identity, frame_id=binding.frame_id, scene_id=intent.scene_id,
            start=intent.shows_from, end=intent.interval_end,
            fade_in=intent.fade_in_seconds, after_end=intent.after_end,
            target=self._target(binding.frame_id),
            crop_limit=crop_limit_of(intent.selection, self.settings),
            pool=pool, authored=intent.asset_refs,
            avoid=successor.avoid if successor is not None else self.actions.avoid.get(
                assignment_id(intent), frozenset()),
            pass_over=frozenset() if successor is not None else self.actions.pass_over.get(
                assignment_id(intent), frozenset()),
            prefer=(successor.prefer if successor is not None
                    else self.rested.prefer.get(assignment_id(intent))),
            run=_sequence(intent), lead=intent.lead_seconds, turn=intent.interval_start,
            seconds=intent.turn_seconds, fade_out=intent.fade_out_seconds,
            plays_until=intent.plays_until))
        if not authored:
            self.pool_refs[pool] = intent.source_refs
        self.pending.append(pending)

    def fix(self, layer: Layer, asset_id: str | None, window: PlanWindow, *,
            selection: AssignmentSelection | None = None) -> None:
        """A layer a wall action keeps whole (a pause's held layer, a successor already offered):
        on its Frame's Player while that Frame is bound as the layer names it, a fixed showing of
        its photo, and its selection (`locked` once offered)."""
        owner = self.frames.get(f"frame:{layer.frame_id}")
        if (owner is None or owner[1].output_id != layer.output_id
                or owner[1].generation != layer.binding_generation or layer.end <= window.now
                or layer.assignment_id in self.seen or self.past_cut(layer.start, layer.assignment_id)):
            return
        self.seen.add(layer.assignment_id)
        self.layers[owner[0]].append(layer)
        if asset_id is not None:
            self.fixed_photos[layer.assignment_id] = asset_id
        if layer.assignment_id in self.locks:
            self.used_locks[layer.assignment_id] = layer   # its fixed showing is the locks'
            self.selections.append(AssignmentSelection(assignment_id=layer.assignment_id, locked=True))
            return
        self.fixed.append(FixedShowing(slot_id=layer.assignment_id, frame_id=layer.frame_id,
                                       asset_id=asset_id, start=layer.start, end=layer.end,
                                       fade_in=layer.fade_in, after_end=layer.after_end))
        self.selections.append(selection or AssignmentSelection(
            assignment_id=layer.assignment_id, asset_id=asset_id))
        self.offered_fixed.append(PlannedPhoto(
            assignment_id=layer.assignment_id, frame_id=layer.frame_id, start=layer.start,
            end=layer.end, state="offered", asset_id=asset_id, crop=layer.crop))

    def stand(self, standing: StandingPicture, history: WallHistory, window: PlanWindow) -> None:
        """A paced Run's picture that stays as it was offered (decision 0054): fixed, a cue member
        while its grant is due, and one of its Run's showings, for the continuations."""
        layer, intent = standing.layer, standing.intent
        self.fix(layer, self.lock_photo(layer, history), window)
        if intent is None or layer.assignment_id not in self.used_locks:
            return
        self.turns[layer.assignment_id] = intent
        self._cue(intent, layer.assignment_id)

    def fill(self, fill: Fill, window: PlanWindow) -> None:
        """A paced Run's picture to choose (decision 0054), planned as any showing is."""
        intent, identity = fill.intent, fill.identity
        if not _in_window(intent, window) or identity in self.seen or self.past_cut(
                intent.shows_from, identity):
            return
        self.seen.add(identity)
        self.turns[identity] = intent
        self._want(intent, window, identity)
        placed = len(self.pending)
        self._place(intent, window, identity)
        self.pending[placed:] = [replace(item, slot=item.slot.model_copy(update={
            "before": fill.before, "avoid": fill.avoid, "prefer": fill.prefer,
            "pass_over": fill.pass_over})) for item in self.pending[placed:]]
        if intent.shows_from < window.preparation_end:
            self._cue(intent, identity)

    def _cue(self, intent: Intent, identity: str) -> None:
        if intent.cycle_index == 0:
            self.cues[identity] = CueMember(
                assignment_id=identity, root_id=intent.root_id, target=intent.target,
                shows_from=intent.shows_from, interval_end=intent.interval_end)

    def _target(self, frame_id: str) -> FitTarget | None:
        """The slot target of a Frame: `fit_target` of its Frame output; None when it has none
        (or is absent from `frame_outputs`), so its slot takes no photo."""
        output = self.frame_outputs.get(frame_id)
        return None if output is None else fit_target(output)

    def _pool_keys(self, pool: str) -> frozenset[str]:
        """The photo library pool keys a slot pool's Sources name (a Source with none adds none)."""
        return self._keys_of(self.pool_refs.get(pool, ()))

    def _keys_of(self, source_refs: Sequence[str]) -> frozenset[str]:
        return frozenset(line.pool_key for ref in source_refs
                         if (line := self.sources.get(ref)) is not None
                         and line.pool_key is not None)

    def _read_lines(self, history: WallHistory, now: float) -> tuple[
            dict[str, Candidate], dict[str, frozenset[str]], dict[str, SceneLine]]:
        """Follow-up S3 (design rule 3: the Planner reads only what the plan needs, fresh, every
        pass). Each Scene with Scene-line slots reads the top of its line (`SceneLines.line`):
        its slots x `limits.hydrate_factor` members, the batch doubled while it holds fewer
        useful members (`useful_for`) than the line has slots, up to the whole line; and, when this pass could
        end in this plan (every member it has not picked is read, and no more of them are
        pickable than it has slots), the top of the next pass too. Returns every candidate a slot
        may take (the members read, then the authored ones), each slot pool's members read (and
        Previous's photo when the pool holds it, `_preferred_held`), and one line per Scene. Pickable: the members read that could fill one of its slots (the
        hand-placed ones excepted, which no line takes)."""
        reserved = {ref for item in self.pending for ref in item.slot.authored}
        passes = scene_passes(history)
        shown_at = last_shown_at(history)
        today = house_date(self.house, now)
        by_scene: dict[str, list[_Pending]] = {}
        for item in self.pending:
            if item.slot.pool:
                by_scene.setdefault(item.slot.scene_id, []).append(item)
        candidates: dict[str, Candidate] = {}
        members: dict[str, set[str]] = {pool: set() for pool in self.pool_refs}
        lines: dict[str, SceneLine] = {}
        refused: set[str] = set()
        for scene_id, items in sorted(by_scene.items()):
            # The Scene is the unit of isolation: one whose line cannot be read leaves its own
            # slots out (`intent_refused`), never another Scene's.
            try:
                known, keys_of, line = self._read_line(
                    scene_id, items, max(len(items), self.paced.photos.get(scene_id, 0)), reserved, passes, shown_at, now, today)
                held = self._preferred_held(items, known, keys_of)
            except Exception as error:   # noqa: BLE001 - the bulkhead names it per Scene
                refused.add(scene_id)
                for item in items:
                    self.refuse(item.intent, error, item.slot.slot_id)
                continue
            for asset_id, member in known.items():
                candidates.setdefault(asset_id, member.candidate)
                for pool, keys in keys_of.items():
                    if member.pools & keys:
                        members[pool].add(asset_id)
                for key in member.pools:
                    self.read_by_key.setdefault(key, {})[asset_id] = member.candidate
            for asset_id, held_by in held.items():
                for pool, keys in keys_of.items():
                    if held_by & keys:
                        members[pool].add(asset_id)
            lines[scene_id] = line
        self.pending = [item for item in self.pending
                        if not (item.slot.pool and item.slot.scene_id in refused)]
        for item in self.pending:
            for ref in (*item.slot.authored, *((item.slot.prefer,) if item.slot.prefer else ())):
                if ref in self.authored:
                    candidates.setdefault(ref, self.authored[ref])
        return candidates, {pool: frozenset(ids) for pool, ids in members.items()}, lines

    def _preferred_held(self, items: list[_Pending], known: Mapping[str, LineMember],
                        keys_of: Mapping[str, frozenset[str]]) -> dict[str, frozenset[str]]:
        """Previous's photos (`Slot.prefer`) one Scene's line read did not return, each with the
        Scene's pool keys that hold it (`SceneLines.holding`): the wall assignment takes a slot's
        preferred photo only from the slot's own pool, never another Scene's. Read only when a
        slot names one."""
        wanted = frozenset(item.slot.prefer for item in items
                           if item.slot.prefer is not None and item.slot.prefer not in known)
        keys = frozenset().union(*keys_of.values())
        if not wanted or not keys:
            return {}
        return self.lines.holding(keys, wanted)

    def _read_line(self, scene_id: str, items: list[_Pending], wanted: int, reserved: set[str],
                   passes: Mapping[str, ScenePass], shown_at, now: float, today,
                   ) -> tuple[dict[str, LineMember], dict[str, frozenset[str]], SceneLine]:
        """One Scene's read of its line (`_read_lines`) for `wanted` slots (a paced Run's are not all
        laid yet, decision 0054): the members it read, each slot pool's
        keys, and its `SceneLine`. Nothing of the builder changes here, so a Scene whose read
        raises leaves no trace but its refusal."""
        selection = items[0].intent.selection
        classes: dict[tuple, Slot] = {}
        for item in items:
            classes.setdefault((item.slot.pool, item.slot.target, item.slot.crop_limit),
                               item.slot)
        keys_of = {slot.pool: self._pool_keys(slot.pool) for slot in classes.values()}
        pool_keys = tuple(sorted(set().union(*keys_of.values())))
        scene_pass = passes.get(scene_id, ScenePass(scene_id=scene_id))
        recent = recent_assets(shown_at, selection.no_repeat_days, now=now)
        shape = shape_bounds(tuple(classes.values()))

        def read(pass_number: int, picked_at: dict[str, float], limit: int) -> LineAnswer:
            if not pool_keys:
                return LineAnswer()
            return self.lines.line(LineQuery(
                pool_keys=pool_keys, scene_id=scene_id, pass_number=pass_number,
                order=selection.order, after=scene_pass.last_shown, now=now, picked_at=picked_at,
                recent=recent,
                shape=shape, limit=limit, house=self.house,
                never=tuple(sorted(self.actions.never))))

        def serves(member: LineMember, test) -> bool:
            return member.candidate.asset_id not in reserved and any(
                member.pools & keys_of[slot.pool] and test(member.candidate, slot,
                                                           self.settings)
                for slot in classes.values())

        limit = wanted * self.limits.hydrate_factor
        answer = read(scene_pass.pass_number, scene_pass.picked_at, limit)
        # Read deeper while the batch holds fewer useful photos than the line has slots
        # (and the line goes on): a sparse batch would otherwise fill every slot by
        # repeating the few it found, where a whole-pool read rotates through the fitting
        # photos further down the line.
        while (len(answer.members) == limit
               and sum(serves(member, useful_for) for member in answer.members) < wanted):
            limit *= 2
            answer = read(scene_pass.pass_number, scene_pass.picked_at, limit)
        whole = len(answer.members) < limit
        complete = whole or answer.members[-1].candidate.asset_id in scene_pass.picked
        known = {member.candidate.asset_id: member for member in answer.members}
        pickable = {asset_id for asset_id, member in known.items()
                    if serves(member, fits_slot)}
        if not whole and complete and len(pickable - scene_pass.picked) <= wanted:
            for member in read(scene_pass.pass_number + 1, {}, limit).members:
                if member.candidate.asset_id not in known:
                    known[member.candidate.asset_id] = member
                    if serves(member, fits_slot):
                        pickable.add(member.candidate.asset_id)
        line = SceneLine(
            scene_id, selection, tuple(member.candidate for member in known.values()),
            scene_pass, shown_at, now=now, today=today, pickable=frozenset(pickable),
            whole=whole, complete=complete, mark=answer.after, house=self.house)
        return known, keys_of, line

    def _failure_diagnostics(self) -> None:
        """`asset_preparation_failed` for a Source whose photos read this pass include one
        whose preparation failed."""
        for intent, identity, source in self.failure_checks:
            line = self.sources[source]
            read = self.read_by_key.get(line.pool_key or "", {})
            if any(candidate.preparation_failure for candidate in read.values()):
                self.diagnose(ScenePlanningCode.ASSET_PREPARATION_FAILED, intent=intent,
                              assignment=identity,
                              source=source)

    def _fit_slot_budget(self, budget: int) -> None:
        """Content first (owner, 2026-10-11: "always ensuring that frames have content"): a
        wall whose hour of slots exceeds the wall plan's slot budget is planned over a shorter
        span, never refused. The slots are cut at the start of the first slot past the budget,
        inside the preparation horizon or after it, so every Frame's plan ends at one instant,
        and the diagnostic `plan_shortened` (reason "slots") says so (`cut_at`: the black
        showings past the cut go too, a lock stays)."""
        if len(self.pending) <= budget:
            return
        self._cut_slots(_cut_instant([item.slot.start for item in self.pending], budget))

    def _cut_slots(self, instant: float) -> None:
        self.cut_at(instant, "slots")
        self.pending = [item for item in self.pending
                        if not self.past_cut(item.slot.start, item.slot.slot_id)]
        self.fixed = [showing for showing in self.fixed
                      if not self.past_cut(showing.start, showing.slot_id)]
        self.layers = {player: [layer for layer in layers
                                if not self.past_cut(layer.start, layer.assignment_id)]
                       for player, layers in self.layers.items()}
        self.cues = {identity: cue for identity, cue in self.cues.items()
                     if not self.past_cut(cue.shows_from, identity)}

    def lock_photo(self, layer: Layer, history: WallHistory) -> str | None:
        """The photo an offered layer shows: its selection in the history, else its prepared copy's."""
        return next((showing.asset_id for showing in history.selected
                     if showing.assignment_id == layer.assignment_id),
                    layer.variant.asset_id if layer.variant is not None else None)

    def _lock_photos(self, history: WallHistory) -> dict[str, str]:
        """Which photo each lock shows: its selection in the history, else (a lock offered
        before 5a, whose selection was never recorded) the photo revision its prepared copy is
        named by (`Variant.asset_id`, follow-up T), so a lock's photo is known whether or not
        this pass read it (follow-up S3)."""
        selected = {showing.assignment_id: showing.asset_id for showing in history.selected}
        for identity, lock in self.locks.items():
            layer = self.used_locks.get(identity, lock)
            if identity not in selected and layer.variant is not None:
                selected[identity] = layer.variant.asset_id
        return {**selected, **self.fixed_photos}

    def plan(self, window: PlanWindow, history: WallHistory, max_clock_uncertainty: float,
             reserved: Sequence[Reservation] = (),
             frame_uncertainty: Mapping[str, float] | None = None,
             ) -> tuple[list[PlannedPhoto], list[AcquisitionRequest], list[MeasureRequest]]:
        """The wall assignment over the window; its slots inside the preparation horizon become
        layers and selections."""
        wall_limits = WallLimits(max_measurements=self.limits.max_measurements,
                                 max_preparations=self.limits.max_acquisitions)
        self._fit_slot_budget(wall_limits.max_slots)
        self._ask_for_rests(window, wall_limits.max_slots)
        candidates, pools, lines = self._read_lines(history, window.now)
        self._failure_diagnostics()
        selected = self._lock_photos(history)
        for identity, lock in self.locks.items():
            layer = self.used_locks.get(identity, lock)
            self.fixed.append(FixedShowing(
                slot_id=identity, frame_id=layer.frame_id,
                asset_id=selected.get(identity) if layer.presentation == "media" else None,
                start=layer.start, end=layer.end, fade_in=layer.fade_in,
                after_end=layer.after_end))
        self._before_offered()
        current_pass = {scene_id: line.pass_number for scene_id, line in lines.items()}
        wall = plan_wall(tuple(item.slot for item in self.pending), tuple(self.fixed),
                         history.kept, candidates, lines, pools, window=window,
                         max_clock_uncertainty=max_clock_uncertainty, limits=wall_limits,
                         settings=self.settings, reserved=(*reserved, *self.actions.reserved),
                         frame_uncertainty=frame_uncertainty, never=self.actions.never,
                         paced=self.paced.lines)
        self._take_rests(wall, candidates)
        if wall.cut is not None:
            self._cut_slots(wall.cut)
        self._take_videos(wall, window)
        self.on_screen = wall.on_screen
        self.photo_of = {identity: asset_id for identity, asset_id in selected.items()
                         if identity in self.used_locks}
        self.photo_of.update(self.fixed_photos)
        placed = {placement.slot_id: placement for placement in wall.placed}
        unfilled = {gap.slot_id: gap.reason for gap in wall.unfilled}
        planned: list[PlannedPhoto] = []
        for item in self.pending:
            # Each slot is its own unit: one whose layer cannot be built is refused alone.
            try:
                photo, layer, selection = self._settle_slot(
                    item, window, placed, unfilled, candidates, current_pass)
            except Exception as error:   # noqa: BLE001 - the bulkhead names it per slot
                self.refuse(item.intent, error, item.slot.slot_id)
                continue
            planned.append(photo)
            if layer is not None:
                self.layers[item.player_id].append(layer)
                self.selections.append(selection)
                self.photo_of[layer.assignment_id] = photo.asset_id
        for identity, layer in self.used_locks.items():
            if layer.presentation == "media":
                planned.append(PlannedPhoto(
                    assignment_id=identity, frame_id=layer.frame_id, start=layer.start,
                    end=layer.end, state="locked", asset_id=selected.get(identity),
                    crop=layer.crop))
        planned.extend(self.offered_fixed)
        planned.sort(key=lambda photo: (photo.start, photo.frame_id, photo.assignment_id))
        acquisitions = [AcquisitionRequest(asset_id=need.asset_id,
                                           assignment_ids=tuple(sorted(need.slot_ids)),
                                           earliest_start=need.earliest_start)
                        for need in sorted(wall.prepare, key=lambda need: need.asset_id)]
        measurements = [MeasureRequest(asset_id=asset_id) for asset_id in wall.measure]
        return planned, acquisitions, measurements

    def _before_offered(self) -> None:
        """Each slot told when its Run's next picture already offered on its Frame takes its turn
        (decision 0043: a video does not run into one)."""
        starts: dict[tuple[str, str], list[float]] = {}
        for identity in self.used_locks:
            if (intent := self.turns.get(identity)) is not None:
                starts.setdefault((intent.run_id, intent.target), []).append(intent.interval_start)
        self.pending = [item if is_paced(item.intent) else
                        replace(item, slot=item.slot.model_copy(update={"before": min(
            (at for at in starts.get((item.intent.run_id, item.intent.target), ())
             if at > item.intent.interval_start), default=None)})) for item in self.pending]

    def _take_videos(self, wall: WallPlan, window: PlanWindow) -> None:
        """The turns the walk's videos changed (decision 0043): those set aside are no longer
        planned, each video ends at its own end, and each slot made after one is planned as the
        turn it rejoins, under its own id."""
        items = {item.slot.slot_id: item for item in self.pending}
        for slot in wall.made:
            rejoined = items.get(slot.rejoins)
            if rejoined is None or self.past_cut(slot.start, slot.slot_id):
                continue
            intent = rejoined.intent.model_copy(update={
                "interval_start": slot.turn, "shows_from": slot.start, "interval_end": slot.end,
                "cycle_index": max(1, rejoined.intent.cycle_index), "after_end": slot.after_end,
                "fade_in_seconds": slot.fade_in, "fade_out_seconds": slot.fade_out})
            binding = self.frames[intent.target][1]
            items[slot.slot_id] = _Pending(
                intent=intent, player_id=rejoined.player_id, slot=slot,
                fields=self._layer_fields(intent, binding, slot.slot_id))
            self.turns[slot.slot_id] = intent
            self._want(intent, window, slot.slot_id)
        for identity in wall.aside:
            for known in (items, self.turns, self.wanted, self.cues):
                known.pop(identity, None)
        for placed in wall.placed:
            item = items.get(placed.slot_id)
            if item is None or placed.end is None:
                continue
            fade_in = item.fields["fade_in"] if placed.fade_in is None else placed.fade_in
            update = {"interval_end": placed.end, "fade_in_seconds": fade_in,
                      "fade_out_seconds": placed.fade_out}
            self.turns[placed.slot_id] = item.intent.model_copy(update=update)
            items[placed.slot_id] = replace(item, fields={
                **item.fields, "end": placed.end, "fade_in": fade_in, "fade_out": placed.fade_out},
                slot=item.slot.model_copy(update={"end": placed.end}))
            if (cue := self.cues.get(placed.slot_id)) is not None:
                self.cues[placed.slot_id] = cue.model_copy(update={"interval_end": placed.end})
        for gap in wall.unfilled:           # a paced one ends as its step does (decision 0054)
            item = items.get(gap.slot_id)
            if item is None or gap.end is None:
                continue
            self.turns[gap.slot_id] = item.intent.model_copy(update={"interval_end": gap.end})
            items[gap.slot_id] = replace(item, slot=item.slot.model_copy(update={"end": gap.end}))
            if (want := self.wanted.get(gap.slot_id)) is not None:
                self.wanted[gap.slot_id] = (want[0], want[1].model_copy(update={"end": gap.end}))
        self.pending = list(items.values())

    def _settle_slot(self, item: _Pending, window: PlanWindow, placed: Mapping, unfilled: Mapping,
                     candidates: Mapping[str, Candidate], current_pass: Mapping[str, int],
                     ) -> tuple[PlannedPhoto, Layer | None, AssignmentSelection | None]:
        """One slot after the wall assignment: its planned photo, and its layer and selection
        when it was placed inside the preparation horizon."""
        slot, intent = item.slot, item.intent
        inside = slot.start < window.preparation_end
        entry = dict(assignment_id=slot.slot_id, frame_id=slot.frame_id,
                     start=slot.start, end=slot.end)
        placement = placed.get(slot.slot_id)
        if (placement is not None and placement.stand_in and inside
                and slot.start >= window.now + self.limits.stand_in_lead_seconds):
            # A repeat held back while the photo asked for its slot is on its way: a later pass,
            # woken when that photo lands (central/infra/planning_wakes.py), places it, and one
            # inside the lead offers the stand-in, so the Frame is never left without content.
            placement = None
            unfilled = {slot.slot_id: "photo_on_its_way"}
        if placement is None:
            reason = unfilled[slot.slot_id]
            if reason == "photo_on_its_way":
                self.awaited.add(slot.slot_id)
            elif inside:
                self.diagnose(_UNFILLED_CODES[reason], intent=intent, assignment=slot.slot_id)
            return PlannedPhoto(**entry, state="unfilled", reason=reason), None, None
        candidate = candidates[placement.asset_id]
        photo = PlannedPhoto(**entry, state="offered" if inside else "tentative",
                             asset_id=placement.asset_id, crop=placement.crop)
        if not inside:
            return photo, None, None
        if slot.end <= window.now:      # a video in a turn that is not: what follows it is on now
            self.wanted.pop(slot.slot_id, None)
            return photo.model_copy(update={"state": "tentative"}), None, None
        layer = Layer(
            **item.fields, presentation="media", variant=candidate.variant,
            crop=placement.crop, after_end=_after_end(intent, still=candidate.kind == "image"),
            ends_early=_ends_early(item, candidate))
        selection = AssignmentSelection(
            assignment_id=slot.slot_id, asset_id=placement.asset_id, scene_id=slot.scene_id,
            pass_number=placement.pass_number or current_pass.get(slot.scene_id, 1))
        return photo, layer, selection

    def _segments(self, intents: Sequence[Intent], known_until: float,
                  ) -> list[ContinuationSegment]:
        """Decision 0032, the segments' one home: for each bound Frame and each Run with an
        offered media layer on it, the Run's first turn on that Frame past every layer and
        unfilled span its Output holds that no Intent of a Run of greater precedence covers;
        its pace, lead and fades; and `until`, the first later instant the Run has no Intent on
        the Frame or a Run of greater precedence starts to show there (None when neither falls
        before `known_until`, the timeline's end). The Run's offered media layers on the Frame,
        in start order, are its candidates. On one Output, a segment starting inside an earlier
        one's span is dropped, and one whose lead would reach into it starts at its end."""
        by_target: dict[str, list[Intent]] = {}
        for intent in intents:
            by_target.setdefault(intent.target, []).append(intent)
        segments: list[ContinuationSegment] = []
        for target, (player, binding) in sorted(self.frames.items()):
            on_frame = sorted(by_target.get(target, ()), key=lambda i: i.interval_start)
            layers = [layer for layer in self.layers[player]
                      if layer.output_id == binding.output_id]
            spans = [span for span in self._unfilled(player, self.layers[player])
                     if span.output_id == binding.output_id]
            boundary = max([layer.end for layer in layers] + [span.end for span in spans],
                           default=-math.inf)
            found: list[ContinuationSegment] = []
            for run_id in sorted({layer.run_id for layer in layers
                                  if layer.presentation == "media"}):
                whole = self._whole_steps(run_id, binding.frame_id, layers)
                candidates = tuple(
                    ListedPhoto(assignment_id=layer.assignment_id,
                                asset_id=self.photo_of[layer.assignment_id],
                                kept=layer.after_end == "keep_this_photo")
                    for layer in sorted(layers, key=lambda layer: layer.start)
                    if layer.run_id == run_id and layer.presentation == "media"
                    and layer.assignment_id in self.photo_of
                    and (not whole or layer.assignment_id in whole))
                segment = _segment(run_id, on_frame, boundary, known_until)
                if segment is None or not candidates:
                    continue
                first, until = segment
                if until is None and (ends := self.rested.ends.get((run_id, binding.frame_id))) is not None:
                    until = ends      # its known end, also past the timeline (decision 0058)
                lead = first.interval_start - first.shows_from
                # The Scene's pace: this turn itself may be the shorter one after a video.
                seconds = first.turn_seconds or first.interval_end - first.interval_start
                if lead > seconds:
                    continue
                found.append(ContinuationSegment(
                    player_id=player, frame_id=binding.frame_id, output_id=binding.output_id,
                    run_id=run_id, start=first.interval_start, seconds=seconds, lead=lead,
                    fade_in=first.fade_in_seconds, fade_out=first.fade_out_seconds,
                    until=until, keeps_steps=bool(whole), candidates=candidates))
            segments.extend(_in_turn(found))
        return segments

    def _whole_steps(self, run_id: str, frame_id: str, layers: Sequence[Layer]) -> frozenset[str]:
        """One video leads (decision 0054): the Run's pictures on the Frame that filled a whole step,
        so that Frames repeating them keep together: none an action or a pause's end began, nor one a
        pause holds. Empty at every other pace."""
        line = self.paced.lines.get((run_id, frame_id))
        if line is None or not line.in_steps:
            return frozenset()
        cuts = self.paced.cuts[(run_id, frame_id)]
        return frozenset(layer.assignment_id for layer in layers
                         if layer.run_id == run_id and layer.assignment_id.startswith(PACED)
                         and not any(abs(layer.start - cut) <= JOIN for cut in cuts))

    def _continuations(self, intents: Sequence[Intent], known_until: float,
                       max_clock_uncertainty: float,
                       frame_uncertainty: Mapping[str, float] | None,
                       planned: Sequence[PlannedPhoto],
                       ) -> tuple[dict[str, tuple[Continuation, ...]], dict[str, tuple[RestingShow, ...]]]:
        """Each Player's continuations and resting shows (central/wall_plan/continuation.py
        `continuation_lists`), kept off the walk's extents and every other Frame's list."""
        extents: dict[str, list[FrameExtent]] = {}
        for entry in self.on_screen:
            extents.setdefault(entry.asset_id, []).append(
                FrameExtent(frame_id=entry.frame_id, extent=entry.extent))
        guard = {binding.frame_id: 2 * frame_clock_uncertainty(
            binding.frame_id, max_clock_uncertainty, frame_uncertainty)
            for _, binding in self.frames.values()}
        lists = continuation_lists(
            self._with_spares([*self._segments(intents, known_until), *self._rest_segments()], planned),
            extents=extents, guard=guard)
        beneath = {(each.output_id, each.run_id): each for each in lists.beneath}
        return lists.players, {player: tuple(
            _resting_show(covered, picture, beneath[picture.output_id, picture.run_id])
            for covered, picture in sorted(shows, key=lambda each: (
                each[1].output_id, *stack_order(each[1])))) for player, shows in self.resting.items()}

    # --- Shows nobody sees (decision 0058) ---

    def _ask_for_rests(self, window: PlanWindow, max_slots: int) -> None:
        """A slot for the picture each covered Run rests on: after everything the wall shows in the
        preparation horizon and before the rest of its hour, so it takes nothing from what is about to be
        seen, and to the plan's end, so no other Frame is given it afterwards. None where a hand-placed
        list or a Source is too small to keep one aside (`_can_spare_one`), which is asked only until
        the Run rests: from then on its picture is the one kept."""
        for covered in self.rested.covered:
            intent, (run_id, frame_id) = covered.turn, covered.key
            owner = self.frames.get(intent.target)
            target = self._target(frame_id)
            if owner is None or target is None or len(self.pending) >= max_slots:
                continue
            pool = "" if covered.asset_refs else json.dumps(list(intent.source_refs), separators=(",", ":"))
            slot = Slot(
                slot_id=_rest_slot_id(run_id, frame_id), frame_id=frame_id, scene_id=intent.scene_id,
                start=math.nextafter(window.preparation_end, -math.inf), end=window.plan_end, fade_in=0,
                after_end="leave_as_is", target=target,
                crop_limit=crop_limit_of(intent.selection, self.settings), pool=pool,
                authored=covered.asset_refs, prefer=covered.prefer)
            if pool:
                self.pool_refs[pool] = intent.source_refs
            self.rests[slot.slot_id] = covered
            self.pending.append(_Pending(intent=intent, player_id=owner[0], slot=slot, fields=dict(
                assignment_id=slot.slot_id, run_id=run_id, output_id=owner[1].output_id,
                frame_id=frame_id, binding_generation=owner[1].generation, priority=intent.priority,
                root_order=intent.root_order, admission_order=intent.admission_order,
                opacity=intent.base_opacity)))
        kept = {item.slot.slot_id for item in self.pending
                if item.slot.slot_id in self.rests and (
                    self.rests[item.slot.slot_id].held or self._can_spare_one(item))}
        self.rests = {slot_id: covered for slot_id, covered in self.rests.items() if slot_id in kept}
        self.pending = [item for item in self.pending
                        if item.slot.slot_id in kept or not item.slot.slot_id.startswith(_REST_SLOT)]

    def _can_spare_one(self, item: _Pending) -> bool:
        """Whether its Sources hold two pictures that fit for each Frame they are seen on, and one for each
        where they rest: with fewer, one kept aside would leave a Frame that is seen without a next one."""
        if not item.slot.pool:
            return True
        keys = self._pool_keys(item.slot.pool)
        covered = {each.key for each in self.rested.covered}
        drawing = {(other.intent.run_id, other.slot.frame_id) for other in self.pending
                   if other.slot.pool and self._pool_keys(other.slot.pool) & keys}
        wanted = 2 * len({frame for _, frame in drawing - covered}) + len(drawing & covered)
        try:
            return bool(keys) and self._fitting(keys, shape_bounds((item.slot,)), wanted) >= wanted
        except Exception as error:   # noqa: BLE001 - the Run is planned as if it were seen
            LOG.warning("no resting picture for Frame %s: %s", item.slot.frame_id, type(error).__name__)
            return False

    def _take_rests(self, wall: WallPlan, candidates: Mapping[str, Candidate]) -> None:
        """The resting pictures the walk chose, as layers timed from their uncovering; their slots
        are no part of the plan."""
        placed = {placement.slot_id: placement for placement in wall.placed}
        for item in self.pending:
            covered = self.rests.get(item.slot.slot_id)
            placement = placed.get(item.slot.slot_id)
            if covered is None or placement is None:
                continue
            candidate, intent = candidates[placement.asset_id], covered.turn
            if candidate.variant is None:
                continue
            seconds = (video_seconds(candidate.variant.duration, 0) if candidate.variant.duration is not None
                       else intent.turn_seconds or intent.interval_end - intent.interval_start)
            try:
                layer = Layer(**{**item.fields, "assignment_id": resting_id(
                    item.fields["output_id"], intent.run_id, candidate.variant)},
                    start=0, end=seconds, media_origin=0, fade_in=0,
                    fade_out=min(intent.fade_out_seconds, seconds), presentation="media",
                    variant=candidate.variant, crop=placement.crop,
                    after_end=_after_end(intent, still=candidate.kind == "image"))
            except ValueError as error:
                self.refuse(intent, error)
                continue
            self.resting.setdefault(item.player_id, []).append((covered, layer))
        self.pending = [item for item in self.pending if item.slot.slot_id not in self.rests]

    def _rest_segments(self) -> list[ContinuationSegment]:
        """Each resting show as the continuation it is once uncovered, for its spares."""
        found = []
        for player, shows in sorted(self.resting.items()):
            for covered, picture in shows:
                intent = covered.turn
                seconds = intent.turn_seconds or intent.interval_end - intent.interval_start
                lead = min(intent.lead_seconds, seconds)
                fade_in = min(intent.fade_in_seconds, seconds + lead)
                found.append(ContinuationSegment(
                    player_id=player, frame_id=picture.frame_id, output_id=picture.output_id,
                    run_id=picture.run_id, start=self.now, seconds=seconds, lead=lead, fade_in=fade_in,
                    fade_out=min(intent.fade_out_seconds, seconds + lead - fade_in),
                    until=covered.until, beneath=True, candidates=(ListedPhoto(
                        assignment_id=picture.assignment_id, asset_id=picture.variant.asset_id),)))
        return found

    def _with_spares(self, segments: Sequence[ContinuationSegment],
                     planned: Sequence[PlannedPhoto]) -> list[ContinuationSegment]:
        """Decision 0056: each segment with the photos its Frame showed last in its Scene that it may
        still show, and how many of them it may list (central/wall_plan/spares.py). None for hand-placed
        photos, nor for one that keeps its steps' lengths."""
        if not self.spare_source.shown:
            return list(segments)
        turns = {(intent.run_id, intent.target): intent for intent in (
            *(covered.turn for covered in self.rested.covered), *self.turns.values())
            if intent.kind == "media"}
        views = [turns.get((segment.run_id, f"frame:{segment.frame_id}")) for segment in segments]
        pools = [self._keys_of(view.source_refs) if view is not None else frozenset() for view in views]
        on_wall = len({photo.asset_id for photo in planned if photo.asset_id is not None})
        found = []
        for segment, view, keys in zip(segments, views, pools, strict=True):
            if view is not None and keys and not view.asset_refs and not segment.keeps_steps:
                frames = len({other.frame_id for other, others in zip(segments, pools, strict=True)
                              if others & keys})
                # The continuation is whole without its spares: a read that fails leaves them out alone.
                try:
                    segment = self._spares_of(segment, view, keys, frames, on_wall)
                except Exception as error:   # noqa: BLE001 - the plan itself stands
                    LOG.warning("spare photos left out for Frame %s: %s", segment.frame_id,
                                type(error).__name__)
            found.append(segment)
        return found

    def _spares_of(self, segment: ContinuationSegment, view: Intent, keys: frozenset[str],
                   frames: int, on_wall: int) -> ContinuationSegment:
        shown = self.spare_source.shown.get((segment.frame_id, view.scene_id), ())
        target = self._target(segment.frame_id)
        if not shown or target is None:
            return segment
        crop_limit = crop_limit_of(view.selection, self.settings)
        held = self.lines.holding(keys, frozenset(shown))
        spares = tuple(spare for asset_id in shown
                       if asset_id in held and asset_id not in self.actions.never
                       and (spare := self._spare(asset_id, target, crop_limit, view)) is not None)
        if not spares:
            return segment
        fitting = self._fitting(keys, still_bounds(target, crop_limit), enough_fitting(on_wall, frames))
        limit = spare_allowance(fitting, on_wall, frames)
        if limit:
            self.may_spare.setdefault(segment.player_id, set()).update(
                (segment.output_id, spare.candidate.asset_id) for spare in spares)
        return segment.model_copy(update={"spares": spares, "spare_limit": limit})

    def _fitting(self, keys: frozenset[str], shape: ShapeBounds, limit: int) -> int:
        """`SceneLines.fitting`, read once a pass for the Frames of one shape on the same Sources."""
        asked = (keys, shape, limit)
        if asked not in self.fitting:
            self.fitting[asked] = self.lines.fitting(keys, shape, limit=limit)
        return self.fitting[asked]

    def _spare(self, asset_id: str, target: FitTarget, crop_limit: float,
               view: Intent) -> SpareCandidate | None:
        """The photo as a spare on a Frame: a still with a usable copy that fits there now, else None."""
        candidate = self.spare_source.candidates.get(asset_id)
        if (candidate is None or candidate.kind != "image" or candidate.variant is None
                or not variant_usable(candidate, target, self.settings)):
            return None
        verdict = fit_of(candidate, target, crop_limit, self.settings)
        if not isinstance(verdict, Fits):
            return None
        return SpareCandidate(candidate=candidate, crop=verdict.crop, after_end=_after_end(view, still=True))

    def result(self, window: PlanWindow, history: WallHistory,
               max_clock_uncertainty: float, *,
               known_until: float = math.inf, reserved: Sequence[Reservation] = (),
               frame_uncertainty: Mapping[str, float] | None = None) -> Projection:
        now, horizon_end = window.now, window.preparation_end
        self.now = now
        planned, acquisitions, measurements = self.plan(
            window, history, max_clock_uncertainty, reserved, frame_uncertainty)
        continuations, resting = self._continuations(tuple(self.turns.values()), known_until, max_clock_uncertainty,
                                            frame_uncertainty, planned)
        players = tuple(PlayerProposal(
            player_id=player,
            layers=tuple(sorted(layers, key=lambda layer: (
                *stack_order(layer), layer.output_id, layer.assignment_id))),
            unfilled=self._unfilled(player, layers),
            continuations=continuations.get(player, ()),
            may_spare=frozenset(self.may_spare.get(player, ())),
            resting=resting.get(player, ()),
        ) for player, layers in sorted(self.layers.items()))
        # A layer is offered whole, so the plan stays valid to the end of its longest layer; a
        # cut plan holds nothing new past its cut, so it is valid no further than the cut.
        reach = horizon_end if self.cut is None else min(horizon_end, self.cut)
        extent = max([reach, *(layer.end for p in players for layer in p.layers)])
        return Projection(
            now=now, horizon_end=horizon_end, valid_until=extent, players=players,
            acquisitions=tuple(acquisitions),
            diagnostics=tuple(self.diagnostics.values()),
            selections=tuple(self.selections),
            measurements=tuple(measurements),
            plan=tuple(planned),
            diagnostics_dropped=self.diagnostics_dropped,
            cut=self.cut,
            cues=tuple(sorted(self.cues.values(), key=lambda cue: cue.assignment_id)),
        )


def project(
    runtime: Runtime,
    now: float,
    *,
    bindings_by_player: Mapping[str, Sequence[OutputBinding]],
    lines: SceneLines,
    authored_candidates: Mapping[str, Candidate],
    locked_assignments: Mapping[str, Layer],
    history: WallHistory,
    horizon_seconds: float = 300,
    plan_seconds: float = PLAN_SECONDS,
    max_clock_uncertainty: float = 0.1,
    limits: PlannerLimits = PlannerLimits(),
    settings: FitSettings,
    frame_outputs: Mapping[str, FrameOutput],
    reserved: Sequence[Reservation] = (),
    frame_uncertainty: Mapping[str, float] | None = None,
    actions: WallActions = WallActions(),
    offered: frozenset[str] | None = None,
    quiet: frozenset[str] = frozenset(),
    spares: SpareSource = SpareSource(),
    rests: RestFacts = RestFacts(),
) -> Projection:
    """Build complete-cycle proposals without changing any supplied state.

    `offered` (decision 0043): the layers of each Player's latest offer, by id; None: every lock. A
    video, or the picture after one, plays on past the turn that placed it only while it is in it.

    `quiet` (decision 0054): the Frames of Pis Central does not hear from, which set no step's length.

    `spares` (decision 0056): what the Frames whose Player reads spares showed last, for the
    continuations alone; it changes no layer.

    `rests` (decision 0058): the resting pictures the Players were offered and hold. A Run nobody sees
    on a Frame has no turns there while its Player holds one (central/planner_resting.py).

    `actions` (decision 0036, slice 3): a lock withdrawn by a skip, a pause or a listing is not
    kept; its successor carries `successor_id(anchor_id, cause)` (cause: the skip's, pause's or
    entry's id as text; what follows a pause on its Frame, the pause's id and ":after"); a pause's
    held layers are fixed showings for [started_at, pause_until); each Intent on a paused Frame inside
    that span is set aside (`_apply_wall_actions`).

    Decision 0032 (slice B): `reserved` and `frame_uncertainty` pass to the wall plan
    (central/wall_plan/assignment.py `plan_wall`); each layer's `awaits_grant` is its Intent's
    `cycle_index == 0`, and only such layers are cue members; each Player's proposal carries its
    continuations (`PlayerProposal.continuations`).

    Roadmap 5a (slice W1): the wall plan covers `plan_seconds` (never less than
    `horizon_seconds`) from `now`, every Frame together; layers are proposed only for slots
    starting before now + `horizon_seconds` (the preparation horizon). `history` is the shown
    history and the locks' photos (central/infra/shown_history_store.py); `max_clock_uncertainty`
    sets the on-screen extents' guard (contracts/on_screen.py). Follow-ups B1: every slot is
    judged with `settings` (the photo fit settings) against `fit_target(frame_outputs[frame_id])`
    (frame box run fb-8: a Frame without a Frame output, or absent from it, has no shape, so its
    slots take no photo and keep the Frame's last still, else the fallback); a Scene without its
    own crop limit follows `settings.crop_limit`. Follow-up S3: `lines` answers the runtime's
    Source revisions and the top of each Scene's line (`_ProjectionBuilder._read_lines`); nothing
    reads a whole pool.

    A pass never refuses the wall for one Scene: each Intent's `add`, each Scene's line read
    (`_read_line`) and each placed slot's layer (`_settle_slot`) is its own unit, and one that
    raises is left out alone, with the diagnostic `intent_refused` naming its Scene and Run. A
    budget shortens the plan at one instant (`cut_at`; `plan_shortened`, its `reason` the
    budget: "runtime_events", "assignments" or "slots"), never cutting a lock. Only inconsistent
    caller input (`_validate_inputs`, a non-finite time) raises, and a Runtime that cannot settle
    even `now` within its budget (`RuntimeBudgetExceeded`: an empty plan would withdraw every
    offered layer)."""
    now = _finite(now, "now")
    horizon_seconds = _finite(horizon_seconds, "horizon_seconds")
    if horizon_seconds <= 0:
        raise PlanningError("horizon_seconds must be positive")
    plan_span = _finite(plan_seconds, "plan_seconds")
    if plan_span <= 0:
        raise PlanningError("plan_seconds must be positive")
    plan_span = max(plan_span, horizon_seconds)
    max_clock_uncertainty = _finite(max_clock_uncertainty, "max_clock_uncertainty")
    if max_clock_uncertainty < 0:
        raise PlanningError("max_clock_uncertainty must not be negative")
    window = PlanWindow(now=now, preparation_end=_finite(now + horizon_seconds, "horizon end"),
                        plan_end=_finite(now + plan_span, "plan end"))
    # A turn starting up to the longest cross-fade lead past the plan's end may start to show
    # inside it. Past the transition budget the timeline stops at its last whole boundary: the
    # plan is cut there (`cut_at`), holding only what starts to show before it.
    end = window.plan_end + runtime.longest_lead()
    timeline = runtime.timeline(now, end, max_events=limits.max_events)
    if not timeline.views:
        # Not even now fits the budget: an empty plan would withdraw every Frame's offered
        # layers, so this pass fails and the offers stand.
        raise RuntimeBudgetExceeded("the Runtime cannot settle now within its transition budget")
    if offered is None:
        offered = frozenset(locked_assignments)
    every_lock = locked_assignments
    rested = rest(
        (intent for view in timeline.views for intent in view.contributions), facts=rests,
        locks=locked_assignments, offered=offered, history=history, actions=actions,
        identify=assignment_id, ends={run.run_id: run.ends_at for run in timeline.views[0].runs
                                      if run.ends_at is not None},
        now=now, prepared_until=window.preparation_end, known_until=timeline.until,
        paused=[held.layer.model_copy(update={
            "start": pause.started_at, "end": until, "fade_out": min(
                held.layer.fade_out, until - pause.started_at)})
            for pause in actions.pauses for held in pause.held
            if (until := pause_until(pause, held.frame_id, show_now_starts(
                timeline.views[0].runs, "frame:" + held.frame_id))) > now])
    intents = rested.intents
    locked_assignments = {identity: layer for identity, layer in locked_assignments.items()
                          if identity not in rested.gone}
    # A paced Run's turns are laid out apart (decision 0054, below); what it offered is known by id.
    in_turns = [intent for intent in intents if not is_paced(intent)]
    # Each showing once (an Intent recurs in every view it spans), for the continuations.
    showings = list({assignment_id(intent): intent for intent in reversed(in_turns)
                     if intent.kind != "actuator"}.values())
    every_run = [run for view in timeline.views for run in view.runs]
    laid = {identity: layer for identity, layer in locked_assignments.items()
            if not identity.startswith(PACED)}
    applied = _apply_wall_actions(
        actions.model_copy(update={"skips": tuple(
            skip for skip in actions.skips if not skip.skipped.startswith(PACED))}),
        showings, every_run, laid, offered, history, now,
        lambda frame_id: 2 * frame_clock_uncertainty(frame_id, max_clock_uncertainty,
                                                     frame_uncertainty))
    _apply_videos(applied, showings, timeline.views[0].runs, laid,
                  offered, history, actions, now)
    bound = {binding.frame_id: (binding.output_id, binding.generation)
             for bindings in bindings_by_player.values() for binding in bindings}
    paced = lay_out(
        intents, timeline.views[0].runs, locks=locked_assignments, offered=offered, history=history,
        actions=actions, paused=applied.paused, quiet=quiet,
        bound=lambda layer: bound.get(layer.frame_id) == (layer.output_id, layer.binding_generation),
        now=now, plan_end=window.plan_end, known_until=timeline.until,
        rests=rested.paced)
    builder = _ProjectionBuilder(
        bindings_by_player=bindings_by_player,
        sources=lines.sources(runtime.planning_source_refs()), lines=lines,
        authored=authored_candidates, locks=locked_assignments, limits=limits,
        settings=settings, frame_outputs=frame_outputs, house=runtime.house, actions=applied,
        paced=paced, spare_source=spares, rested=rested,
    )
    if timeline.until < end:
        builder.cut_at(timeline.until, "runtime_events")
    # Layers inside the preparation horizon past `max_assignments`: cut at one instant.
    inside = {assignment_id(intent): intent.shows_from for intent in intents
              if _in_window(intent, window) and intent.shows_from < window.preparation_end}
    cutoff = _cut_instant(list(inside.values()), limits.max_assignments)
    if cutoff is not None:
        builder.cut_at(cutoff, "assignments")
    for held in applied.held:   # a pause's held layers first: nothing beneath them is planned
        builder.fix(held.layer, held.asset_id, window, selection=_held_selection(held, history))
    for layer in applied.kept:
        builder.fix(layer, builder.lock_photo(layer, history), window)
    for standing in paced.standing:
        builder.stand(standing, history, window)
    for fill in paced.fills:
        try:
            builder.fill(fill, window)
        except Exception as error:   # noqa: BLE001 - the per-Intent bulkhead
            builder.refuse(fill.intent, error, fill.identity)
    for successor in applied.successors:
        try:
            if successor.lock is not None:
                builder.fix(successor.lock, builder.lock_photo(successor.lock, history), window)
            elif not builder.past_cut(successor.intent.shows_from, successor.identity):
                builder.add(successor.intent, window, successor)
        except Exception as error:   # noqa: BLE001 - the per-Intent bulkhead
            builder.refuse(successor.intent, error, successor.identity)
    for intent in in_turns:
        identity = builder.identity_of(intent) or assignment_id(intent)
        if builder.past_cut(intent.shows_from, identity):
            continue
        try:
            builder.add(intent, window)
        except Exception as error:   # noqa: BLE001 - the per-Intent bulkhead
            builder.refuse(intent, error, identity)
    known_until = timeline.until if builder.cut is None else min(timeline.until, builder.cut)
    result = builder.result(window, history, max_clock_uncertainty,
                            known_until=known_until, reserved=reserved,
                            frame_uncertainty=frame_uncertainty)
    resting = {covered.key for shows in builder.resting.values() for covered, _ in shows}
    if lost := {covered.key for covered in rested.covered if covered.held} - resting:
        # Its picture can be shown no longer and no other could be kept: planned as if it were seen, or
        # nothing would stand beneath what covers it.
        return project(
            runtime, now, bindings_by_player=bindings_by_player, lines=lines,
            authored_candidates=authored_candidates, locked_assignments=every_lock, history=history,
            horizon_seconds=horizon_seconds, plan_seconds=plan_seconds,
            max_clock_uncertainty=max_clock_uncertainty, limits=limits, settings=settings,
            frame_outputs=frame_outputs, reserved=reserved, frame_uncertainty=frame_uncertainty,
            actions=actions, offered=offered, quiet=quiet, spares=spares,
            rests=replace(rests, held=rests.held - lost))
    return result


def _held_selection(held: _Held, history: WallHistory) -> AssignmentSelection | None:
    """A held layer's selection: its photo, with the Scene and pass of the layer it holds when the
    history still names them (else none: the layer's photo is its pause's record)."""
    showing = next((each for each in (*history.selected, *history.shown)
                    if each.assignment_id == held.anchor_id), None)
    if showing is None:
        return None
    return AssignmentSelection(assignment_id=held.layer.assignment_id, asset_id=held.asset_id,
                               scene_id=showing.scene_id, pass_number=showing.pass_number)


_REST_SLOT = "rest-slot-"


def _rest_slot_id(run_id: str, frame_id: str) -> str:
    """The slot a covered Run's resting picture is chosen in; never an assignment's id."""
    return _REST_SLOT + hashlib.sha256(json.dumps([run_id, frame_id]).encode()).hexdigest()[:32]


def _resting_show(covered: Covered, picture: Layer, dealt: Continuation) -> RestingShow:
    """`dealt`: the show as a continuation, with the spares it was dealt."""
    return RestingShow(
        output_id=picture.output_id, run_id=picture.run_id, picture=picture, seconds=dealt.seconds,
        lead=dealt.lead, fade_in=dealt.fade_in, fade_out=dealt.fade_out, until=dealt.until,
        spares=dealt.spares, dark=covered.dark)


def _segment(run_id: str, on_frame: Sequence[Intent], boundary: float, known_until: float,
             ) -> tuple[Intent, float | None] | None:
    """`_segments` for one Run on one Frame: its first turn at or past `boundary` that no Intent
    of greater precedence covers, and its `until`; None when it has none. `on_frame` is the
    Frame's Intents by turn."""
    mine = [intent for intent in on_frame if intent.run_id == run_id]
    others = [intent for intent in on_frame if intent.run_id != run_id]
    first = next((intent for intent in mine if intent.interval_start >= boundary and not any(
        other.precedence > intent.precedence
        and other.interval_start <= intent.interval_start < other.interval_end
        for other in others)), None)
    if first is None:
        return None
    covered = first.interval_end
    for intent in mine:
        if intent.interval_start > first.interval_start:
            if intent.interval_start > covered:
                break
            covered = max(covered, intent.interval_end)
    ends = [covered] if covered < known_until else []
    ends += [other.shows_from for other in others
             if other.precedence > first.precedence and other.shows_from > first.interval_start]
    return first, min(ends) if ends else None


def _in_turn(segments: Sequence[ContinuationSegment]) -> list[ContinuationSegment]:
    """One Output's segments one after the other: a segment starting before an earlier one's
    `until` (or after one with none) is dropped; one whose lead reaches into the earlier one's
    span starts at its `until`, its fade-in cut to fit."""
    kept: list[ContinuationSegment] = []
    for segment in sorted(segments, key=lambda segment: segment.start):
        if kept:
            earlier = kept[-1].until
            if earlier is None or segment.start < earlier:
                continue
            if segment.start - segment.lead < earlier:
                lead = segment.start - earlier
                fade_out = min(segment.fade_out, segment.seconds + lead)
                segment = segment.model_copy(update={
                    "lead": lead, "fade_out": fade_out,
                    "fade_in": min(segment.fade_in, segment.seconds + lead - fade_out)})
        kept.append(segment)
    return kept


def _refusal(error: Exception) -> str:
    """Why one Intent was refused, in the operator's words, for its `intent_refused` diagnostic:
    a PlanningError's own message (the Planner writes it), else a plain sentence naming only the
    error's type (another error's text can carry the values it judged)."""
    if isinstance(error, PlanningError):
        return str(error)
    return f"Central could not build its showing ({type(error).__name__})"
