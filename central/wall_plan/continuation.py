"""Each Frame's continuation lists, and the photos they hold (decision 0032, slice B): the owner of
"never a photo another Frame uses" past a plan's layers.

Owner, 2026-11-15 (Q1, guidance): when cut off from Central a Frame cycles "its own upcoming photos
from Central's plan, as many as it has downloaded, at the Scene's pace, never a photo another Frame
is using". Owner, 2026-10-11: "Never show the same photo on two frames at the same time".

Two rules, one home each:
- **The lists** (`continuation_lists`): a segment's list is its Run's offered photos on its Output,
  in start order, less any photo that may be on screen on another Frame over the segment's span
  (an extent of this pass's walk, a fixed showing, a reservation, or an earlier segment's list).
  Segments are walked by (start, frame id, run id), so every list of one pass is disjoint from every
  other.
- **Spares** (decision 0056): once every list is made, each segment takes up to `spare_limit` of its
  spare candidates by the same test, one per segment in turn, so no spare takes a photo from a list
  and no Frame takes them all. Listed the longest unseen first.
- **What an offer holds** (`held_reservations`): every photo of a plan's continuations, spares included, is
  reserved on its Frame from its continuation's first slot to its `until` (open when None), so a
  later pass never gives it to another Frame while the Player may still be cycling it.
- **A kept photo stays** (contracts/on_screen.py's rule for "keep_this_photo"): a listed photo whose
  layer keeps it after its end may stay on its Frame past `until`, until something replaces it,
  which no continuation knows; its span, as listed and as held, is open-ended.

Which offers still hold is coordination's (central/coordination.py: every offer whose revision is
at or past the one the Player's latest readiness names); what a slot shows is
contracts/continuation.py's. Pure: no database, no I/O.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from pydantic import Field

from central.wall_plan.assignment import Reservation
from central.wall_plan.spares import SpareCandidate
from contracts.continuation import continuation_sources, resting_sources, spare_id
from contracts.models import Continuation, Identifier, Instant, Model, Plan, Positive, SparePhoto
from contracts.on_screen import Extent


class ListedPhoto(Model):
    """One offered media layer a segment may list: its assignment id, the photo it shows, and
    whether its after-state keeps that photo up after its end (`after_end` "keep_this_photo")."""

    assignment_id: Identifier
    asset_id: Identifier
    kept: bool = False


class ContinuationSegment(Model):
    """One Run on top of one Frame past the layers its Player's plan holds there, as the Runtime's
    timeline gives it within the plan horizon: its first turn not offered (`start`), its Scene's
    pace and steady-state Transition, and the next change on that Frame (`until`, None past the
    plan horizon). `candidates`: the Run's offered media layers on this Output, in start order."""

    player_id: Identifier
    frame_id: Identifier
    output_id: Identifier
    run_id: Identifier
    start: Instant
    seconds: Positive
    lead: float = Field(ge=0, allow_inf_nan=False)
    fade_in: float = Field(ge=0, allow_inf_nan=False)
    fade_out: float = Field(ge=0, allow_inf_nan=False)
    until: Instant | None = None
    keeps_steps: bool = False       # contracts/models.py `Continuation.keeps_steps` (decision 0054)
    candidates: tuple[ListedPhoto, ...]
    # Decision 0056: what it may list as spares, the last shown first, and how many its Frame may.
    spares: tuple[SpareCandidate, ...] = ()
    spare_limit: int = Field(default=0, ge=0)
    # Decision 0058: a show nobody sees, once uncovered: its photo is the one it rests on, held off
    # every other Frame already by the walk. It may lie under another segment of its Output.
    beneath: bool = False


class ContinuationLists(Model):
    """`players`: each Player's continuations. `beneath`: the shows nobody sees, as the continuations
    they are once uncovered."""

    players: dict[str, tuple[Continuation, ...]] = {}
    beneath: tuple[Continuation, ...] = ()


class FrameExtent(Model):
    """Where one photo may be on screen: on `frame_id` over `extent` (guards included)."""

    frame_id: Identifier
    extent: Extent


def continuation_lists(segments: Sequence[ContinuationSegment], *,
                       extents: Mapping[str, Sequence[FrameExtent]],
                       guard: Mapping[str, float]) -> ContinuationLists:
    """Each Player's continuations, by player id, and the shows beneath them, dealt spares last. `extents` maps an asset id to every place this
    pass knows it may be on screen (the walk's placed slots and fixed showings, and `reserved`);
    `guard` is each Frame's hand-over guard in seconds by frame id (wall plan rule 1's). A candidate
    is listed when no extent of its photo on another Frame overlaps
    [start - lead - guard, until + guard) (open when `until` is None, or when the candidate is
    `kept`) and no earlier segment on another Frame listed it. A segment left with no photo gives no continuation. Deterministic for
    equal inputs. ValueError for two segments on one Output that overlap."""
    by_output: dict[tuple[str, str], list[ContinuationSegment]] = {}
    for segment in (each for each in segments if not each.beneath):
        by_output.setdefault((segment.player_id, segment.output_id), []).append(segment)
    for on_output in by_output.values():
        on_output.sort(key=lambda segment: segment.start)
        for earlier, later in zip(on_output, on_output[1:]):
            if earlier.until is None or later.start - later.lead < earlier.until:
                raise ValueError("segments overlap")
    listed: dict[str, list[FrameExtent]] = {}
    found: list[tuple[ContinuationSegment, Extent, tuple[str, ...], list[SpareCandidate]]] = []
    for segment in sorted(segments, key=lambda s: (s.beneath, s.start, s.frame_id, s.run_id)):
        span = _span(segment, guard.get(segment.frame_id, 0.0))
        spans = {photo.assignment_id: _kept(span) if photo.kept else span
                 for photo in segment.candidates}
        photos = tuple(
            photo.assignment_id for photo in segment.candidates
            if segment.beneath or not _elsewhere(segment.frame_id, spans[photo.assignment_id],
                              extents.get(photo.asset_id, ()))
            and not _elsewhere(segment.frame_id, spans[photo.assignment_id],
                               listed.get(photo.asset_id, ())))
        if not photos:
            continue
        for photo in segment.candidates:
            if photo.assignment_id in photos:
                listed.setdefault(photo.asset_id, []).append(
                    FrameExtent(frame_id=segment.frame_id, extent=spans[photo.assignment_id]))
        found.append((segment, span, photos, []))
    for beneath in (False, True):       # what is seen first
        _deal_spares([each for each in found if each[0].beneath == beneath], extents, listed)
    players: dict[str, list[Continuation]] = {}
    under: list[Continuation] = []
    for segment, _, photos, spares in found:
        to = under if segment.beneath else players.setdefault(segment.player_id, [])
        to.append(Continuation(
            output_id=segment.output_id, run_id=segment.run_id, photos=photos,
            start=segment.start, seconds=segment.seconds, lead=segment.lead,
            fade_in=segment.fade_in, fade_out=segment.fade_out, until=segment.until,
            keeps_steps=segment.keeps_steps,
            spares=tuple(SparePhoto(
                spare_id=spare_id(segment.output_id, segment.run_id, spare.candidate.variant),
                variant=spare.candidate.variant, crop=spare.crop, after_end=spare.after_end)
                for spare in reversed(spares))))
    return ContinuationLists(beneath=tuple(under), players={
        player: tuple(sorted(continuations, key=lambda c: (c.output_id, c.start)))
        for player, continuations in sorted(players.items())})


def _deal_spares(found: Sequence[tuple[ContinuationSegment, Extent, tuple[str, ...], list[SpareCandidate]]],
                 extents: Mapping[str, Sequence[FrameExtent]],
                 listed: dict[str, list[FrameExtent]]) -> None:
    """Give each segment its spares, one each in turn, a Frame's segments sharing its limit, and add them to what is `listed`."""
    waiting = [(segment, span, spares, iter(segment.spares)) for segment, span, _, spares in found]
    dealt: Counter[str] = Counter()
    while waiting:
        going_on = []
        for segment, span, spares, candidates in waiting:
            if dealt[segment.frame_id] >= segment.spare_limit:
                continue
            for spare in candidates:
                asset_id = spare.candidate.asset_id
                extent = _kept(span) if spare.after_end == "keep_this_photo" else span
                others = listed.get(asset_id, ())
                if (any(other.frame_id == segment.frame_id for other in others)
                        or _elsewhere(segment.frame_id, extent, others)
                        or _elsewhere(segment.frame_id, extent, extents.get(asset_id, ()))):
                    continue
                spares.append(spare)
                dealt[segment.frame_id] += 1
                listed.setdefault(asset_id, []).append(FrameExtent(frame_id=segment.frame_id, extent=extent))
                going_on.append((segment, span, spares, candidates))
                break
        waiting = going_on


def _span(segment: ContinuationSegment, guard: float) -> Extent:
    """The segment's span, its guard included: [start - lead - guard, until + guard)."""
    return Extent(start=segment.start - segment.lead - guard,
                  end=None if segment.until is None else segment.until + guard)


def _kept(span: Extent) -> Extent:
    """A kept photo's span: from the same start, open-ended."""
    return Extent(start=span.start)


def _elsewhere(frame_id: str, span: Extent, extents: Sequence[FrameExtent]) -> bool:
    return any(other.frame_id != frame_id and other.extent.overlaps(span) for other in extents)


def held_reservations(plan: Plan, *, guard: float) -> tuple[Reservation, ...]:
    """What `plan`'s resting shows hold (decision 0058): their picture and spares, from the plan on,
    until their Run ends. And what its continuations hold: one Reservation per listed photo, on the Frame its Output
    is bound to, from its continuation's `start - lead - guard` to `until + guard` (open when None,
    or when the photo's layer keeps it after its end). Pure; the caller decides which of a Player's
    offers still hold."""
    frames = {binding.output_id: binding.frame_id for binding in plan.bindings}
    held: list[Reservation] = []
    for show in plan.resting:
        extent = Extent(start=plan.issued_at - guard, end=None if show.until is None else show.until + guard)
        held.extend(Reservation(frame_id=frames[show.output_id], asset_id=source.variant.asset_id,
                                extent=_kept(extent) if source.after_end == "keep_this_photo" else extent)
                    for source in resting_sources(show) if source.variant is not None)
    for continuation in plan.continuations:
        extent = Extent(start=continuation.start - continuation.lead - guard,
                        end=None if continuation.until is None else continuation.until + guard)
        for source in continuation_sources(plan, continuation):
            variant = source.variant
            if variant is not None:
                held.append(Reservation(
                    frame_id=frames[continuation.output_id], asset_id=variant.asset_id,
                    extent=_kept(extent) if source.after_end == "keep_this_photo"
                    else extent))
    return tuple(held)


__all__ = ["ContinuationLists", "ContinuationSegment", "FrameExtent", "ListedPhoto", "continuation_lists",
           "held_reservations"]
