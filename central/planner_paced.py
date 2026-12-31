"""What the Scenes that are not In step do next on each Frame (decision 0054). Pure.

The Runtime lays every body out in equal turns. A Run at another pace has none to rejoin: from its
turns this module takes only the Run's facts (when it starts and ends, its fades, its precedence),
and lays the pictures from what Central already offered. **What was offered is the fact**: a picture
stands when it is in its Player's latest offer (`offered`), its Frame is still bound as it names it
and no wall action withdrew it. It keeps its span. For each Frame `lay_out` answers the pictures that
stand (`StandingPicture`), the spans between them with nothing, and where its line goes on (`Fill`); which
photo goes there, and every picture after it, is the walk's (central/wall_plan/assignment.py).

Rules this module owns:
- **Which pictures an action withdraws.** A pause: those that begin before it ends. A Skip: the
  skipped one, and at Each on its own all that follow it. Never show: the listed photo's not started,
  and at Each on its own all that follow it.
- **The steps of One video leads** (`_steps`): a step runs from one instant to the earliest end of the
  pictures standing in it, a pause's held one excepted; the next begins there. A picture withdrawn in
  this pass still counts, so an action never changes a step's length.
- **Where a line goes on with nothing standing** (`_anchor`): the latest of the Run's start, the end
  of a picture it showed and the instant an action cut it, moved on by whole photo lengths to now.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Final

from central.runtime import Intent, RunView
from central.wall_actions.model import Skip, WallActions
from central.wall_actions.policy import cut_anchor, listed_by_hand
from central.wall_plan.assignment import layer_after_end
from central.wall_plan.order import WallHistory
from central.wall_plan.pace import PACED, PacedLine, paced_id, photo_end
from central.wall_plan.video_turns import JOIN
from contracts.models import Layer

LineKey = tuple[str, str]
"""A Run's id and a Frame's."""
_NAMES: Final = 4
"""How many names one picture is looked for under: one it was offered under and withdrawn keeps it."""


@dataclass(frozen=True, slots=True)
class Rest:
    """A Run's rest on a Frame (decision 0058, central/planner_resting.py), taken here as a pause is:
    nothing of it from `start` to `until` (inf: no end known); then `prefer`."""

    start: float
    until: float
    prefer: str | None = None


@dataclass(frozen=True, slots=True)
class StandingPicture:
    """An offered picture that stays. `intent`: what its Run says of it now; None: its Run's body is
    over, and it plays to its end as it was offered."""

    layer: Layer
    intent: Intent | None


@dataclass(frozen=True, slots=True)
class Fill:
    """A picture to choose. `before`: the instant it lasts to, fixed by what stands; None: the line
    is open from here, and the walk goes on after it."""

    identity: str
    intent: Intent
    before: float | None = None
    avoid: frozenset[str] = frozenset()
    prefer: str | None = None
    pass_over: frozenset[str] = frozenset()


@dataclass(slots=True)
class PacedPlan:
    lines: dict[LineKey, PacedLine] = field(default_factory=dict)
    standing: list[StandingPicture] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    # When an action cut each Frame's line: a picture starting there filled no whole step.
    cuts: dict[LineKey, tuple[float, ...]] = field(default_factory=dict)
    # How many photos each Scene's lines take over the plan if all were photos: how far to read.
    photos: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Picture:
    """A picture on a Frame from its turn to its end. `layer` None: a pause holds the Frame."""

    turn: float
    end: float
    layer: Layer | None = None


@dataclass(slots=True)
class _OnFrame:
    """One paced Run's body on one Frame in this pass."""

    key: LineKey
    turns: list[Intent]                       # the Runtime's, the latest view of each, in order
    line: PacedLine | None                    # None: its Run has no turn left here
    started_at: float
    pictures: list[_Picture] = field(default_factory=list)       # standing, in order
    withdrawn: list[_Picture] = field(default_factory=list)      # by a Skip or Never show, this pass
    held: _Picture | None = None
    ended: float | None = None                # the latest end of a picture it showed that is over
    skips: tuple[Skip, ...] = ()
    pending: Skip | None = None               # its skipped picture is still in the latest offer
    paused_until: tuple[float, ...] = ()      # pauses that are over
    listed: frozenset[str] = frozenset()      # hand-placed photos its Run may not show (Never show)
    rest: Rest | None = None

    @property
    def own(self) -> list[_Picture]:
        held = [] if self.held is None else [self.held]
        return sorted([*held, *self.pictures], key=lambda each: each.turn)

    def cuts(self, now: float) -> tuple[float, ...]:
        return tuple(at for at in (*(skip.at for skip in self.skips), *self.paused_until)
                     if self.started_at <= at <= now)


def lay_out(intents: Iterable[Intent], runs: Sequence[RunView], *, locks: Mapping[str, Layer],
            offered: Collection[str], history: WallHistory, actions: WallActions,
            paused: Mapping[str, Sequence[tuple[float, float]]], quiet: Collection[str],
            bound: Callable[[Layer], bool], now: float, plan_end: float,
            known_until: float, rests: Mapping[LineKey, Rest] | None = None) -> PacedPlan:
    """Every paced Run's body on every Frame (module docstring). `intents`: every showing of the
    Runtime's timeline, which reaches `known_until`; `runs`: the Runs now; `paused`: each Frame's
    pauses as (start, end); `quiet`: the Frames of Pis Central does not hear from; `bound`: whether a
    layer's Frame is still bound as the layer names it; `rests`: the Runs nobody sees on a Frame."""
    plan, rests = PacedPlan(), rests or {}
    everything = [intent for intent in intents if intent.kind != "actuator"]
    turns: dict[LineKey, dict[tuple[float, float], Intent]] = {}
    endings: dict[LineKey, Intent] = {}
    for intent in everything:
        key = (intent.run_id, intent.target.removeprefix("frame:"))
        if intent.phase == "outro":
            endings.setdefault(key, intent)
        elif is_paced(intent):
            turns.setdefault(key, {})[(intent.interval_start, intent.interval_end)] = intent
    layers: dict[LineKey, list[Layer]] = {}
    for identity, layer in locks.items():
        if identity.startswith(PACED) and layer.end > now and identity in offered and bound(layer):
            layers.setdefault((layer.run_id, layer.frame_id), []).append(layer)
    by_run = {run.run_id: run for run in runs}
    frames: dict[str, list[_OnFrame]] = {}
    for key in sorted(turns.keys() | layers.keys()):
        run_id, frame_id = key
        mine = [turns[key][span] for span in sorted(turns[key])] if key in turns else []
        run = by_run.get(run_id)
        if not mine:
            ending = endings.get(key)
            covered = ending is not None and ending.shows_from + ending.fade_in_seconds <= now
            if run is None or run.phase == "cancelled" or covered:
                continue
        started_at = mine[0].logical_origin if mine else run.started_at
        line = _line(mine, everything, frame_id, frame_id not in quiet, known_until) if mine else None
        on_frame = _OnFrame(key=key, turns=mine, line=line, started_at=started_at, rest=rests.get(key))
        if mine and mine[0].asset_refs:
            admitted = next((run.started_at for run in runs if run.run_id == mine[0].root_id), None)
            on_frame.listed = listed_by_hand(mine[0].asset_refs, actions.never, admitted)
        away = [] if on_frame.rest is None else [(on_frame.rest.start, on_frame.rest.until)]
        _stand(on_frame, layers.get(key, []), actions, [*paused.get(frame_id, ()), *away], history, now)
        frames.setdefault(run_id, []).append(on_frame)
        if line is not None:
            plan.lines[key] = line
            plan.cuts[key] = on_frame.cuts(now)
            scene_id = mine[0].scene_id
            if on_frame.rest is None or on_frame.rest.until < math.inf:
                plan.photos[scene_id] = plan.photos.get(scene_id, 0) + len(mine)
    for of_run in frames.values():
        going_on = [on_frame for on_frame in of_run if on_frame.line is not None]
        if going_on and going_on[0].line.in_steps:
            _fill_steps(plan, going_on, locks, now, plan_end)
        else:
            for on_frame in going_on:
                _fill_alone(plan, on_frame, locks, now, plan_end)
        for on_frame in of_run:
            plan.standing.extend(_kept(on_frame, each, now) for each in on_frame.pictures)
    return plan


def is_paced(intent: Intent) -> bool:
    """Whether this module lays the showing out: a picture of a body that is not In step."""
    return intent.kind == "media" and intent.phase == "body" and intent.pace.kind != "in_step"


def _line(turns: Sequence[Intent], everything: Sequence[Intent], frame_id: str, heard: bool,
          known_until: float) -> PacedLine:
    last = turns[-1]
    # The turns stop before the timeline does: its Run's body is over there, whatever ended it.
    ends = [last.interval_end] if last.interval_end < known_until - JOIN else []
    ends += [last.body_ends_at] if last.body_ends_at is not None else []
    body_ends_at = min(ends, default=None)
    fade_out = max(turn.fade_out_seconds for turn in turns)
    closes = body_ends_at is not None and last.interval_end >= body_ends_at - JOIN
    pace = last.pace
    if pace.kind == "in_step":
        raise AssertionError("an In step Run has no paced line")
    covered = _covered(last, everything) if pace.kind == "one_video_leads" else ()
    return PacedLine(
        pace=pace, seconds=last.turn_seconds, lead=last.lead_seconds,
        fade_in=max(turn.fade_in_seconds for turn in turns), fade_out=fade_out,
        last_fade_out=last.fade_out_seconds if closes else 0.0 if last.lead_seconds else fade_out,
        after_end=turns[0].after_end, last_after_end=last.after_end, body_ends_at=body_ends_at,
        covered=covered, heard=heard)


def _covered(intent: Intent, everything: Sequence[Intent]) -> tuple[tuple[float, float], ...]:
    """When a show of greater precedence has the Intent's Frame, touching spans joined."""
    spans: list[tuple[float, float]] = []
    for start, end in sorted((other.interval_start, other.interval_end) for other in everything
                             if other.target == intent.target and other.run_id != intent.run_id
                             and other.precedence > intent.precedence):
        if spans and start <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(end, spans[-1][1]))
        else:
            spans.append((start, end))
    return tuple(spans)


# --- What stands -----------------------------------------------------------------------------------

def _stand(on_frame: _OnFrame, layers: Sequence[Layer], actions: WallActions,
           paused: Sequence[tuple[float, float]], history: WallHistory, now: float) -> None:
    """Fill in what stands on the Frame, what an action withdrew, and when its line was cut."""
    _, frame_id = on_frame.key
    line = on_frame.line
    on_frame.paused_until = tuple(until for _, until in paused if until <= now)
    # A pause over before the Run starts here is not its.
    holding = [until for _, until in paused if until > max(now, on_frame.started_at + JOIN)]
    if holding:
        on_frame.held = _Picture(turn=min(start for start, _ in paused), end=max(holding))
    on_frame.skips = tuple(sorted(
        (skip for skip in actions.skips if skip.frame_id == frame_id and skip.at >= on_frame.started_at
         and not any(start <= skip.at < until for start, until in paused)),
        key=lambda skip: (skip.at, str(skip.skip_id))))
    pictures = _pictures(on_frame, layers, now)
    pictures = [each for each in pictures if not any(
        each.turn < until - JOIN and each.end > start + JOIN for start, until in paused)]
    alone = line is None or not line.in_steps
    pending = [skip for skip in on_frame.skips
               if any(each.layer.assignment_id == skip.skipped for each in pictures)]
    if pending:
        on_frame.pending = pending[-1]
        gone = {skip.skipped for skip in pending}
        # On its own, all after it goes, and the picture it was fading in over.
        _withdraw(on_frame, pictures, lambda each: each.layer.assignment_id in gone or (
            alone and each.end > on_frame.pending.at))
    if actions.never and not (on_frame.turns and on_frame.turns[-1].asset_refs):
        coming = [each.turn for each in pictures if each.layer.start > now
                  and _asset(each.layer) in actions.never]
        if coming:
            _withdraw(on_frame, pictures, lambda each: each.layer.start > now and (
                each.turn >= min(coming) if alone else _asset(each.layer) in actions.never))
    if line is None:        # its Run is over here: what has begun plays to its end
        pictures = [each for each in pictures if each.layer.start <= now]
    elif line.body_ends_at is not None:
        pictures = [each for each in pictures if each.turn < line.body_ends_at - JOIN]
    on_frame.pictures = pictures
    skipped = {skip.skipped for skip in on_frame.skips}
    on_frame.ended = max((row.end for row in (*history.shown, *history.selected)
                          if row.frame_id == frame_id and row.assignment_id.startswith(PACED)
                          and row.assignment_id not in skipped and on_frame.turns
                          and row.scene_id == on_frame.turns[0].scene_id
                          and row.start >= on_frame.started_at - JOIN and row.end <= now), default=None)


def _withdraw(on_frame: _OnFrame, pictures: list[_Picture], gone: Callable[[_Picture], bool]) -> None:
    on_frame.withdrawn += [each for each in pictures if gone(each)]
    pictures[:] = [each for each in pictures if not gone(each)]


def _asset(layer: Layer) -> str | None:
    return layer.variant.asset_id if layer.variant is not None else None


def _pictures(on_frame: _OnFrame, layers: Sequence[Layer], now: float) -> list[_Picture]:
    """The offered layers with their turns: a layer starts to show before its turn, over the picture
    before it, unless an action, a pause's end or its Run's start began it, or nothing stood before it (its Run
    had rested, decision 0058), which its id says."""
    lead = max((turn.lead_seconds for turn in on_frame.turns), default=0.0)
    began = (on_frame.started_at, *on_frame.cuts(now),
             *([on_frame.held.end] if on_frame.held is not None else []))
    pictures: list[_Picture] = []
    for layer in sorted(layers, key=lambda layer: (layer.start, layer.end)):
        before = pictures[-1].end if pictures else None
        if any(abs(layer.start - at) <= JOIN for at in began) or (
                before is None and _opened(on_frame.key, layer)):
            turn = layer.start
        elif before is not None and before - lead - JOIN <= layer.start <= before + JOIN:
            turn = before
        else:
            turn = min(layer.start + lead, (layer.start + layer.end) / 2)
        pictures.append(_Picture(turn=turn, end=layer.end, layer=layer))
    return pictures


def _opened(key: LineKey, layer: Layer) -> bool:
    """Whether `layer` was named as a picture with none of its Run before it (`_Filler.add`)."""
    passed: set[str] = set()
    while len(passed) < _NAMES:
        if (name := paced_id(":".join(key), layer.start, passed)) == layer.assignment_id:
            return True
        passed.add(name)
    return False


# --- What to fill ----------------------------------------------------------------------------------

def _anchor(on_frames: Sequence[_OnFrame], now: float) -> float:
    """Where a line goes on with nothing standing: one instant for every Frame given."""
    at = max(instant for each in on_frames for instant in (
        each.started_at, *each.cuts(now), *([each.ended] if each.ended is not None else [])))
    seconds = on_frames[0].line.seconds
    return at if at > now else at + math.floor((now - at) / seconds) * seconds


def _fill_alone(plan: PacedPlan, on_frame: _OnFrame, locks: Mapping[str, Layer], now: float,
                plan_end: float) -> None:
    """Each on its own: the spans between what stands, then on from the last."""
    line, own = on_frame.line, on_frame.own
    fill = _Filler(plan, on_frame, locks, now, plan_end)
    at, lead = _anchor([on_frame], now), 0.0
    for index, each in enumerate(own):
        if index == 0 and each.turn <= now:
            at = each.turn
        if each.turn - at > JOIN:
            fill.add(at, lead, before=each.turn)
        at = max(at, each.end)
        lead = 0.0 if each.layer is None else line.leads_into(each.layer.start, each.end)
    fill.add(at, lead, before=None)


def _steps(on_frames: Sequence[_OnFrame], now: float) -> list[tuple[float, float]]:
    """One video leads: the steps already fixed, from the one playing now, each (start, end)."""
    pictures = [(each, picture) for each in on_frames
                for picture in (*each.pictures, *each.withdrawn)]
    playing = [(each, picture) for each, picture in pictures if picture.turn <= now < picture.end]
    steps: list[tuple[float, float]] = []
    seconds = on_frames[0].line.seconds
    if playing:
        whole = [picture.turn for each, picture in playing
                 if not any(abs(picture.turn - cut) <= JOIN for cut in each.cuts(now))]
        steps.append((min(whole or [picture.turn for _, picture in playing]),
                      min(picture.end for _, picture in playing)))
    elif coming := [picture.turn for _, picture in pictures if picture.turn > now]:
        at = _anchor(on_frames, now)
        steps.append((at, photo_end(at, seconds, min(coming))))
    while steps:
        at = steps[-1][1]
        ends = [picture.end for _, picture in pictures
                if picture.turn <= at + JOIN and picture.end > at + JOIN]
        # Nothing was offered for a step yet: photo lengths up to the next one that stands.
        coming = [picture.turn for _, picture in pictures if picture.turn > at + JOIN]
        ends = ends or ([photo_end(at, seconds, min(coming))] if coming else [])
        if not ends:
            break
        steps.append((at, min(ends)))
    return steps


def _fill_steps(plan: PacedPlan, on_frames: Sequence[_OnFrame], locks: Mapping[str, Layer], now: float,
                plan_end: float) -> None:
    """One video leads: on each Frame what no standing picture covers of each fixed step, then all of
    them on from the last."""
    steps = _steps(on_frames, now)
    for on_frame in on_frames:
        line = on_frame.line
        fill = _Filler(plan, on_frame, locks, now, plan_end)
        skip_to = _skip_end(on_frame, steps)
        if skip_to is not None:
            on_frame.pictures = [each for each in on_frame.pictures if each.turn >= skip_to - JOIN]
            fill.add(on_frame.pending.at, 0.0, before=skip_to)
        lead = 0.0
        begun = max((*on_frame.cuts(now), on_frame.ended or -math.inf), default=-math.inf)
        for start, end in steps:
            begun_at = at = max(start, begun if begun < end else start, skip_to or start)
            for each in on_frame.own:
                if each.end <= at + JOIN or each.turn >= end - JOIN:
                    continue
                if each.turn - at > JOIN:
                    fill.add(at, lead if at == start else 0.0, before=each.turn)
                at, begun_at = each.end, max(start, each.turn)
            if end - at > JOIN:
                fill.add(at, lead if at == start else 0.0, before=end)
                begun_at = at
            # The next picture never starts to show before this one does.
            lead = line.leads_into(begun_at, end)
        going_on = steps[-1][1] if steps else _anchor(on_frames, now)
        if on_frame.held is not None and on_frame.held.end > going_on:
            going_on, lead = on_frame.held.end, 0.0      # it joins the step playing then
        fill.add(going_on, lead, before=None)


def _skip_end(on_frame: _OnFrame, steps: Sequence[tuple[float, float]]) -> float | None:
    """How long the picture a Skip brings lasts: to its step's end, or through the next step."""
    skip = on_frame.pending
    if skip is None:
        return None
    for index, (start, end) in enumerate(steps):
        if skip.at < end - JOIN:
            following = steps[index + 1][1] if index + 1 < len(steps) else None
            return cut_anchor(end, following, skip.at, end - start)
    return None


class _Filler:
    """The pictures to choose on one Frame, each named and described as it is added."""

    def __init__(self, plan: PacedPlan, on_frame: _OnFrame, locks: Mapping[str, Layer], now: float,
                 plan_end: float) -> None:
        self.plan, self.on_frame, self.locks = plan, on_frame, locks
        self.now, self.plan_end = now, plan_end

    def add(self, turn: float, lead: float, *, before: float | None) -> None:
        """A picture whose turn starts at `turn`, shown from `lead` before it; none when its Run is
        over by then or the plan does not reach it."""
        on_frame, line = self.on_frame, self.on_frame.line
        if line.is_last(turn) or turn - lead >= self.plan_end:
            return
        if before is not None and any(abs(each.turn - before) <= JOIN and each.layer.start <= turn + JOIN
                                      for each in on_frame.pictures):
            return              # the next picture already shows by then
        limits = [limit for limit in (before, line.body_ends_at) if limit is not None]
        end = min(limits) if before is not None and line.in_steps else photo_end(
            turn, line.seconds, min(limits, default=None))
        skip = next((skip for skip in reversed(on_frame.skips) if abs(skip.at - turn) <= JOIN), None)
        earlier = [each for each in on_frame.pictures if each.turn < turn - JOIN]
        previous = (skip.skipped if skip is not None else earlier[-1].layer.assignment_id if earlier
                    else ":".join(on_frame.key))
        brought = next((other for other in reversed(on_frame.skips) if earlier and skip is None
                        and abs(other.at - earlier[-1].turn) <= JOIN), None)
        rest = on_frame.rest
        back = rest.prefer if rest is not None and abs(rest.until - turn) <= JOIN else None
        self.plan.fills.append(Fill(
            identity=paced_id(previous, turn, self.locks), before=before,
            intent=picture_intent(on_frame.turns[-1], line, turn, turn - lead, end,
                                  first=_awaits(on_frame, turn, self.now)),
            avoid=on_frame.listed | ({skip.avoid} if skip is not None else frozenset()),
            prefer=skip.prefer if skip is not None else back,
            pass_over=frozenset({brought.avoid}) if brought is not None else frozenset()))


def _awaits(on_frame: _OnFrame, turn: float, now: float) -> bool:
    """Whether the picture opens its Run and its grant is still due (decision 0032): until the
    Scene's first photo length is over."""
    return abs(turn - on_frame.started_at) <= JOIN and now < on_frame.started_at + on_frame.line.seconds


def picture_intent(facts: Intent, line: PacedLine, turn: float, start: float, end: float, *,
                   first: bool = False) -> Intent:
    """A picture of a paced Run as an Intent: `facts` (any of its Run's on the Frame) over the
    picture's own span."""
    last = line.is_last(end)
    fade_in, fade_out = line.fades(start, end, last=last)
    return facts.model_copy(update={
        "interval_start": turn, "shows_from": start, "interval_end": end,
        "cycle_index": 0 if first else 1, "fade_in_seconds": fade_in, "fade_out_seconds": fade_out,
        "after_end": line.keeps(end)})


def _kept(on_frame: _OnFrame, picture: _Picture, now: float) -> StandingPicture:
    """A standing picture with what its Run says of it now: what Central may revise on it
    (central/planner.py `REVISABLE`)."""
    layer = picture.layer
    if on_frame.line is None:
        return StandingPicture(layer.model_copy(update={"awaits_grant": False}), None)
    first = _awaits(on_frame, picture.turn, now)
    intent = picture_intent(on_frame.turns[-1], on_frame.line, picture.turn, layer.start, layer.end,
                            first=first)
    keeps = layer_after_end(intent.after_end, "video" if layer.variant and layer.variant.duration else "image")
    return StandingPicture(layer.model_copy(update={
        "priority": intent.priority, "root_order": intent.root_order,
        "admission_order": intent.admission_order, "awaits_grant": first, "after_end": keeps,
        "fade_out": min(intent.fade_out_seconds, max(0.0, layer.end - layer.start - layer.fade_in)),
    }), intent)


__all__ = ["Fill", "LineKey", "PacedPlan", "StandingPicture", "is_paced", "lay_out", "picture_intent"]
