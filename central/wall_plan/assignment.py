"""The wall assignment: every Frame's photos over the plan horizon, computed together in one pure
call (roadmap 5a design rules 1 and 3; run ledger .claude/runs/photo-5a.md, slice W1).

Owner, 2026-10-11: "Frames are not running independently, and it’s up to Central to “plan” where
the photos are assigned. I suggest an algorithm that computes all frame+photo assignments well in
advance"; "Correct. One photo per frame."; "Never show the same photo on two frames at the same
time"; "this “no repeat” idea is secondary to always ensuring that frames have content".

The walk (prior art: rolling-horizon scheduling; greedy on a transversal matroid with Kuhn's
augmenting paths; Kuhn-Munkres for the placement):
1. Fixed showings (offered or secured layers, and each Frame's kept still) and reservations
   (decision 0032: photos a Player may be cycling or carries, `Reservation`) are inputs; their
   extents are recorded first. Each Frame's hand-over guard is its own
   (`frame_clock_uncertainty`). Hand-placed slots take the first of their authored photos that
   fits and is free; their photos are skipped by every Scene line in this plan.
2. Slots are walked by start instant, earliest first. At one instant, each slot offers the first
   `depth` = (slots at this instant) + `limits.offer_extra` photos of its Scene's line
   (`SceneLine.ranked`) that it can take (`Slot` docstring); a photo it could take but for a
   missing measurement or (inside the preparation window) a missing variant is recorded as a
   request instead, at most `depth` of those per slot.
3. The offers' union is walked in rank order (a photo's rank is its smallest position in any
   offering slot's list; ties by asset id); a photo is kept while the kept set still has a
   matching giving each kept photo its own slot (an augmenting path exists).
4. The kept photos are placed on the slots by least total `crop_share` (a minimum-cost perfect
   matching of the kept set; ties by slot id then asset id). Each placement is picked in its
   Scene's line at its slot's start, its crop is the fit rule's, and its extent is recorded. A
   placement of a photo already picked in its pass, on a slot another photo was asked for, is a
   stand-in (`Placed.stand_in`): the Planner offers it only once its slot is near, so a photo
   asked for takes the slot when it lands rather than a repeat locked turns ahead. A photo whose
   own measurement or copy is all its slot asked for stands in for nothing.
5. A slot left without a photo takes its Frame's previous photo again when that photo is its own
   (in its pool: a Scene owns its sources, so a Frame never keeps another Scene's photo in a slot
   of this one), still fits and is usable (a repeat on the same Frame never breaks rule 1). Failing
   that, content first
   (owner, 2026-10-11: no-repeat and the like are "secondary to always ensuring that frames have
   content"): the line's first photo of its pool whose key content is not known (not measured
   yet, measured at no current analysis, or its measurement failed) that passes the size-only
   part of the fit rule (`shape_fit`), is usable and is free, with the centred crop; inside the
   preparation window an unprepared one is asked to be prepared instead. Otherwise unfilled:
   `photo_on_its_way` when the walk asked to measure or prepare a photo for the slot (a later pass
   places it: a normal change of what plays, never trouble), else why no photo could be placed.
Measurement requests (`WallPlan.measure`, at most `limits.max_measurements`): the photos the walk
found unmeasured, in the order it met them, then the photos it judged whose key is `due` a new
measurement (`Measured.due`, the key-content store's rule: an older analysis version, or a
provisional measurement past its retry), those it placed first. A due photo is judged and placed
with its key meanwhile, so a new analysis version re-measures the wall without emptying it.
Rule 1 never relaxes: a photo whose extent on another Frame overlaps the slot's is never offered,
including a hand-placed one.
The wall actions (decision 0036, As built: slice 3): a photo on the Never show list (`never`) is never
taken by a Scene-line slot, by step 5's repeat or by its last resort; a slot never takes a photo it
`avoid`s (a Skip's withdrawn photo, a listed photo on a hand-placed slot of a later Run), and takes its
`prefer`red photo first (Previous) when that photo is in its pool, fits, is usable and is free. A photo
a slot `pass_over`s (a Skip's photo on the Frame's next turn) is passed over by the line's walk and by
step 5's unjudged photo, and taken only after them and the Frame's previous photo, so a Skip never
leaves the Frame blank on that turn.
Videos (decision 0043): a video lasts its own length (`_Walk._end`), not its slot's. Placing one sets
aside its Run's later slots on that Frame it runs into (`WallPlan.aside`) and queues the slot after it
(`WallPlan.made`, central/wall_plan/video_turns.py), walked in its turn like any other. One that could not finish
before a picture already offered there is taken, cut short, only when the slot would stay empty. A kept still's extent stays open until a later FILLED slot on its
Frame replaces what the Frame keeps (`contracts.on_screen.replaces_kept_at`).
Pace (decision 0054): the slots of a Run that is not In step (`paced`) name no Runtime turn. Each
picture placed queues the one after it (`_Walk._go_on`) under a name of its own
(central/wall_plan/pace.py). At Each on its own that is where the picture ends. At One video leads
(`_Walk._step`) the slots of one instant are a step: they are matched once to learn which picture
leads and so when the step ends, the leader is placed, and the others are chosen again for that span.
A slot whose end is fixed (`Slot.before`) prefers a video that suits it (`_Walk._finishes`).
"""
from __future__ import annotations

import heapq
import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

from pydantic import Field

from central.catalog import Candidate, judged_size
from central.wall_plan.fit import (
    DoesNotFit,
    Fits,
    FitTarget,
    FitVerdict,
    MediaKind,
    band,
    crop_share,
    judge,
    large_frame,
    shape_fit,
)
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.key_content import KeyContent, Measured, MeasureFailed
from central.wall_plan.order import KeptStill, SceneLine, ShapeBounds, ShapeClass
from central.wall_plan.pace import PacedLine, paced_id, photo_end, step_end
from central.wall_plan.video_turns import JOIN, SHORTEST, Turn, after_video_id, turn_after
from contracts.models import (
    AfterEnd,
    Fraction,
    Identifier,
    Instant,
    Model,
    PhotoCrop,
    video_seconds,
)
from contracts.on_screen import Extent, on_screen_extent, replaces_kept_at
from contracts.photo_crop import CENTRED

MAX_GUARD_UNCERTAINTY = 30.0
"""Seconds: the most a Player's reported show-clock bound widens its Frame's hand-over guard
(decision 0032). A Player past it (never anchored, or freewheeling for days) is guarded at it."""


class PlanWindow(Model):
    """`now` <= `preparation_end` <= `plan_end`. A slot starting before `preparation_end` is
    offered to its Player now, so it takes only photos whose prepared copy is ready; a slot
    after it is tentative and may take a measured photo not yet prepared."""

    now: Instant
    preparation_end: Instant
    plan_end: Instant


class WallLimits(Model):
    offer_extra: int = Field(default=4, ge=0, le=64)
    max_measurements: int = Field(default=64, ge=0)
    max_preparations: int = Field(default=256, ge=0)
    max_slots: int = Field(default=8192, ge=1)
    # Decision 0043: the slots videos may add. Past it, in time order, a video is planned as a photo
    # is, to its slot's end: only far-off, tentative turns, planned again before they are offered.
    max_after_videos: int = Field(default=2048, ge=0)


class Slot(Model):
    """One Frame's showing to fill: an Intent of the Runtime's timeline.

    It can take a candidate when: the candidate is in its pool (`pools[slot.pool]`), or in
    `authored` for a hand-placed slot; the fit rule accepts it on `target` (its Frame's
    `fit_target`; None when the Frame has no Frame output, and then the slot takes no candidate)
    at `crop_limit`, the Scene's resolved value
    (`central.wall_plan.fit.judge`, measured key content for an image); it is not
    `preparation_failure`d nor measure-failed; inside the preparation window its variant is usable
    for the Frame; and no extent of that photo on another Frame overlaps this slot's."""

    slot_id: Identifier                      # the assignment id
    frame_id: Identifier
    scene_id: str = Field(min_length=1, max_length=160)
    start: Instant
    end: Instant
    fade_in: float = Field(ge=0, allow_inf_nan=False)
    after_end: AfterEnd
    target: FitTarget | None
    crop_limit: Fraction
    pool: str = ""                        # key into `pools`; "" for a hand-placed slot
    authored: tuple[Identifier, ...] = ()    # hand-placed photos, in authored order
    avoid: frozenset[Identifier] = frozenset()   # photos this slot never takes (a Skip's withdrawn photo)
    prefer: Identifier | None = None             # taken first when it fits and is free (Previous)
    # Photos the line's walk passes over (a Skip's photo on the Frame's next turn); unlike `avoid`,
    # step 5 takes one when nothing else fits and is free, so the Frame is never blank for it.
    pass_over: frozenset[Identifier] = frozenset()
    # Decision 0043, what a video here needs. `run`: whose turns on this Frame it sets aside (its
    # Run's body or ending; "": a slot of no Run, whose video ends with it). `lead`: how long before a turn its
    # picture starts to show; `turn`: when this slot's own turn starts (None: at `start`);
    # `seconds`: the Scene's per photo; `fade_out`: this slot's; `plays_until`: a video is cut
    # there; `before`: when the Run's next picture already offered on this Frame takes its turn.
    run: str = Field(default="", max_length=160)
    lead: float = Field(default=0, ge=0, allow_inf_nan=False)
    turn: Instant | None = None
    seconds: float = Field(default=0, ge=0, allow_inf_nan=False)
    fade_out: float = Field(default=0, ge=0, allow_inf_nan=False)
    plays_until: Instant | None = None
    before: Instant | None = None
    # The slot after a video: the slot whose end it takes (its fades and its Scene's facts); after a
    # paced picture (decision 0054): that picture's slot.
    rejoins: Identifier | None = None


class FixedShowing(Model):
    """A layer whose content is already decided (an offered or secured lock). `asset_id` None:
    a black layer, or a lock whose photo neither the history nor any candidate's prepared copy
    names (the Planner's `_lock_photos`); it still replaces what its Frame keeps."""

    slot_id: Identifier
    frame_id: Identifier
    asset_id: Identifier | None
    start: Instant
    end: Instant
    fade_in: float = Field(ge=0, allow_inf_nan=False)
    after_end: AfterEnd


class Reservation(Model):
    """A photo held on one Frame over `extent` (decision 0032, slice B): a continuation's listed
    photo a Player may be playing (central/wall_plan/continuation.py `held_reservations`), or a
    photo a Player reports it carries (contracts/models.py `CarriedPhoto`). Fixed for the walk like
    a fixed showing's extent: rule 1 keeps the photo off every other Frame over `extent`; it never
    fills, blocks or replaces anything on its own Frame."""

    frame_id: Identifier
    asset_id: Identifier
    extent: Extent


class Placed(Model):
    slot_id: Identifier
    asset_id: Identifier
    crop: PhotoCrop
    # Decision 0043: a video's own end and fade-out; None: the slot's. A paced picture's always
    # (decision 0054), its fade-in too.
    end: Instant | None = None
    fade_in: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    fade_out: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    pass_number: int | None = Field(default=None, ge=1)    # None for a hand-placed slot
    repeat: bool = False      # step 5: the Frame's previous photo again
    tentative: bool = False   # after the preparation window, its variant not ready yet
    # A stand-in: a photo already picked in its Scene's pass, placed while another photo was asked
    # for this slot (`awaited`). The Planner offers it only once the slot is near (central/planner.py
    # `PlannerLimits.stand_in_lead_seconds`), so the photo asked for takes the slot when it lands.
    stand_in: bool = False


UnfilledReason = Literal[
    "no_photo_fits",        # nothing in the slot's pool fits its Frame
    "no_photo_free",        # photos fit, but each is on screen elsewhere (or could not be asked for)
    "photo_on_its_way",     # a photo for it is asked to be measured or prepared: a later pass places it
    "authored_no_eligible_alternative",   # no hand-placed photo fits (as before 5a)
]


class Unfilled(Model):
    slot_id: Identifier
    reason: UnfilledReason
    end: Instant | None = None      # a paced slot's (decision 0054), learned with its step's; None: the slot's


class PrepareNeed(Model):
    asset_id: Identifier
    slot_ids: tuple[Identifier, ...]
    earliest_start: Instant


class OnScreen(Model):
    """Where the walk left one photo possibly on screen: on `frame_id` over `extent` (its Frame's
    guard included): every decided showing, kept still and reservation."""

    asset_id: Identifier
    frame_id: Identifier
    extent: Extent


class WallPlan(Model):
    placed: tuple[Placed, ...] = ()
    unfilled: tuple[Unfilled, ...] = ()
    # The unmeasured in rank order, then the due (module docstring); at most max_measurements.
    measure: tuple[Identifier, ...] = ()
    prepare: tuple[PrepareNeed, ...] = ()       # at most limits.max_preparations
    # Decision 0032: the extents the walk ended with that are commitments, by photo and Frame:
    # every reservation, kept still and showing starting before the preparation end (a tentative
    # placement past it is not one: the next pass walks with this pass's lists reserved). The
    # Planner's continuation lists keep their photos off the other Frames over them.
    on_screen: tuple[OnScreen, ...] = ()
    # Decision 0043: the slots videos added (each after its video, in the order made) and the
    # slots they set aside, which are neither placed nor unfilled.
    made: tuple[Slot, ...] = ()
    aside: frozenset[Identifier] = frozenset()
    # Decision 0054: the start of the first slot past `WallLimits.max_slots`: nothing from there on
    # was walked. None: everything was.
    cut: Instant | None = None


def plan_wall(slots: Sequence[Slot], fixed: Sequence[FixedShowing], kept: Sequence[KeptStill],
              candidates: Mapping[str, Candidate], lines: Mapping[str, SceneLine],
              pools: Mapping[str, frozenset[str]], *, window: PlanWindow,
              max_clock_uncertainty: float, limits: WallLimits = WallLimits(),
              settings: FitSettings, reserved: Sequence[Reservation] = (),
              frame_uncertainty: Mapping[str, float] | None = None,
              never: frozenset[str] = frozenset(),
              paced: Mapping[tuple[str, str], PacedLine] | None = None) -> WallPlan:
    """The wall assignment over `window` (module docstring). `candidates` are hydrated (variant,
    preparation failure, analysis); `lines` are keyed by scene id and mutated through `pick`;
    `pools` maps each slot's pool key to the asset ids its contribution's Sources hold;
    `settings` are the photo fit settings every slot is judged with.
    `reserved` (decision 0032): extents recorded before step 1, on their own Frame, never moved.
    `frame_uncertainty` (decision 0032): each Frame's Player's reported show-clock bound by frame
    id; a showing's hand-over guard on Frame F is 2 x max(`max_clock_uncertainty`, its value),
    capped at `MAX_GUARD_UNCERTAINTY`; a Frame absent from it takes `max_clock_uncertainty`.
    `never`: asset ids no Scene-line slot takes and no Frame keeps (the keep-previous fallback
    skips them). A hand-placed slot is not judged by `never`: the Planner puts a listed photo into that
    slot's `avoid` only when its Run was admitted after the entry's `listed_at`, so a hand-placed slot
    of an earlier Run keeps it (0036: "Never show starts with the next Run").
    `paced` (decision 0054): each paced Run's line by (its `Slot.run`, its Frame); its slots are where
    the line has gaps or goes on.
    Deterministic for equal inputs. Never changes a fixed showing. ValueError on a Scene-line
    slot whose scene has no line (a hand-placed slot needs none), or more than
    `limits.max_slots` slots."""
    if len(slots) > limits.max_slots:
        raise ValueError(f"{len(slots)} slots exceed the wall plan's {limits.max_slots}")
    for slot in slots:
        if slot.pool and slot.scene_id not in lines:
            raise ValueError(f"slot {slot.slot_id} names scene {slot.scene_id!r}, which has no line")
    return _Walk(candidates, lines, pools, window=window, uncertainty=max_clock_uncertainty,
                 frame_uncertainty=frame_uncertainty or {}, limits=limits,
                 settings=settings, never=never, paced=paced or {}).run(slots, fixed, kept, reserved)


def frame_clock_uncertainty(frame_id: str, max_clock_uncertainty: float,
                            frame_uncertainty: Mapping[str, float] | None) -> float:
    """The clock uncertainty a showing on `frame_id` is guarded by (its hand-over guard is twice
    it, contracts/on_screen.py): the larger of `max_clock_uncertainty` and the Frame's reported
    show-clock bound, capped at `MAX_GUARD_UNCERTAINTY` (decision 0032). The one home of the
    per-Frame guard; the Planner's continuation lists read it too."""
    reported = (frame_uncertainty or {}).get(frame_id, 0.0)
    return min(max(max_clock_uncertainty, reported), MAX_GUARD_UNCERTAINTY)


def layer_after_end(after_end: AfterEnd, kind: MediaKind) -> AfterEnd:
    """What a layer showing a `kind` keeps after its end: the authored after-state, except that
    only a still is kept (a kept Scene's videos change nothing). One home: the Planner's layers
    and this module's extents both ask here, so a planned extent is the layer's own."""
    if after_end == "keep_this_photo" and kind != "image":
        return "leave_as_is"
    return after_end


def variant_usable(candidate: Candidate, target: FitTarget, settings: FitSettings) -> bool:
    """Whether the candidate's prepared copy can be drawn on the Frame `target`: its media type
    and duration, and requirements :186's floor for a video on a large Frame (`settings`).
    Landscape or portrait is not a test (the fit rule judges the original's ratio; owner
    2026-10-11, "It's about the ratio, not strict labels")."""
    variant = candidate.variant
    if variant is None:
        return False
    if candidate.kind == "image":
        return variant.media_type in ("image/jpeg", "image/png") and variant.duration is None
    return (
        variant.media_type == "video/mp4" and variant.duration is not None
        and (not large_frame(target, settings)
             or min(variant.width, variant.height) >= settings.large_frame_video_short_side)
    )


def fit_of(candidate: Candidate, target: FitTarget, crop_limit: float,
           settings: FitSettings) -> FitVerdict | None:
    """The photo fit rule's verdict for a hydrated candidate on `target` at `crop_limit` with
    `settings` (central/wall_plan/fit.py), judged at its `judged_size`. None: an image that
    passes on its size alone and whose key content, or readable size, is not measured yet.
    Memoised: `judge` is pure, so the memo is keyed by every input (`settings` included) and
    never disagrees with it; an empty memo gives the same answers."""
    refused = candidate_shape_fit(candidate, target, crop_limit, settings)
    if refused is not None:
        return refused
    size = judged_size(candidate)
    analysis = candidate.analysis
    key = analysis.key if isinstance(analysis, Measured) else None
    if size is None or (candidate.kind == "image" and key is None):
        return None
    return _judged(candidate.kind, *size, key, target, crop_limit, settings)


def candidate_shape_fit(candidate: Candidate, target: FitTarget, crop_limit: float,
                        settings: FitSettings) -> DoesNotFit | None:
    """`shape_fit` for a candidate at its `judged_size`. An image whose readable size is not
    measured yet is judged by shape alone (`size_known` False), so nothing is refused on a size
    no one measured; it is still never placed (`fit_of` answers None). Pure."""
    size = judged_size(candidate)
    if size is None:
        return shape_fit(candidate.kind, candidate.original_width, candidate.original_height,
                         target, crop_limit, settings, size_known=False)
    return shape_fit(candidate.kind, *size, target, crop_limit, settings, size_known=True)


def fits_slot(candidate: Candidate, slot: Slot, settings: FitSettings) -> bool:
    """Whether `candidate` could fill `slot` on its own merits, apart from where else it is on
    screen: measured, it fits, it has not failed, and a prepared copy (if any) is usable. A
    Scene's line counts these as pickable (a pass ends once each is picked)."""
    return _standing(candidate, slot.target, slot.crop_limit, settings, inside=False)[0] == "take"


def useful_for(candidate: Candidate, slot: Slot, settings: FitSettings) -> bool:
    """Whether the fit rule leaves the candidate in play for `slot`: it fits (prepared or not), or
    it waits for a measurement. False: refused, failed, or a prepared copy the Frame cannot
    draw. The Planner reads more of a Scene's line while fewer of what it read are useful than
    the line has slots."""
    return _standing(candidate, slot.target, slot.crop_limit, settings,
                     inside=False)[0] in ("take", "measure")


# How far a readable copy's ratio may stray from its revision's (rounding a preview's sides).
SHAPE_RATIO_SLACK = 0.02


def _shape_class(target: FitTarget, crop_limit: float, *, video: bool) -> ShapeClass:
    low, high = band(target.aspect, crop_limit)
    width, height = target.output_px
    return ShapeClass(video=video, min_ratio=low * (1 - SHAPE_RATIO_SLACK),
                      max_ratio=high * (1 + SHAPE_RATIO_SLACK), min_width=width, min_height=height)


def still_bounds(target: FitTarget, crop_limit: float) -> ShapeBounds:
    """`shape_bounds` of one Frame for photos alone, no video (decision 0055 counts what fits by it)."""
    return ShapeBounds(classes=(_shape_class(target, crop_limit, video=False),))


def shape_bounds(slots: Sequence[Slot]) -> ShapeBounds:
    """What the store may pre-filter a Scene's line by (follow-up S3): per slot class, the
    fit rule's ratio band (`band`, widened by `SHAPE_RATIO_SLACK`), whether the Frame shows
    videos, and for an image the Frame output as a floor on the revision's sides (the window the
    rule needs is never larger than the photo, and the readable size never larger than the
    revision). A superset of `shape_fit`'s acceptances, so the exact judgement drops what the
    store keeps, never the other way. A slot without a target takes nothing and adds no class.
    Pure."""
    classes: dict[ShapeClass, None] = {}
    for slot in slots:
        target = slot.target
        if target is None:
            continue
        classes[_shape_class(target, slot.crop_limit, video=target.video)] = None
    return ShapeBounds(classes=tuple(classes))


@lru_cache(maxsize=65536)
def _judged(kind: MediaKind, width: int, height: int, key: KeyContent | None,
            target: FitTarget, crop_limit: float, settings: FitSettings) -> FitVerdict:
    return judge(kind, width, height, key, target, crop_limit, settings)


_Standing = Literal["take", "measure", "prepare", "unusable", "no"]


def _standing(candidate: Candidate, target: FitTarget | None, crop_limit: float,
              settings: FitSettings, *, inside: bool) -> tuple[_Standing, Fits | None]:
    """What a slot does with one candidate of its pool, before asking where else it is on
    screen: take it (with the fit rule's crop), request a measurement or (inside the
    preparation window) a prepared copy, leave it ("unusable": it fits, but its prepared copy
    cannot be drawn here), or nothing (it does not fit, it failed, or the slot's Frame has no
    Frame output, `target` None)."""
    if (target is None or candidate.preparation_failure
            or isinstance(candidate.analysis, MeasureFailed)):
        return "no", None
    verdict = fit_of(candidate, target, crop_limit, settings)
    if verdict is None:
        return "measure", None
    if not isinstance(verdict, Fits):
        return "no", None
    if candidate.variant is None:
        return ("prepare" if inside else "take"), verdict
    return ("take" if variant_usable(candidate, target, settings) else "unusable"), verdict


_Offer = tuple[str, _Standing, Fits | None]


@dataclass(frozen=True, slots=True, eq=False)
class _Showing:
    """A decided showing on one Frame (a fixed layer or a placement); `contracts.on_screen`'s
    `Showing`. Compared by identity, as `on_screen_extent` skips the showing itself."""

    start: float
    end: float
    fade_in: float
    after_end: AfterEnd
    asset_id: str | None


@dataclass(slots=True)
class _Spans:
    """One photo's fixed extents (each closed: a fixed extent always ends), sorted by start, with
    the running latest end, so an overlap query reads back from the last extent starting before
    the query ends and stops once none earlier can reach the query's start. The same half-open
    overlap as `Extent.overlaps`."""

    starts: list[float] = field(default_factory=list)
    ends: list[float] = field(default_factory=list)
    frames: list[str] = field(default_factory=list)
    reach: list[float] = field(default_factory=list)     # max(ends[:k + 1])

    def add(self, extent: Extent, frame_id: str) -> None:
        if extent.end is None:
            raise AssertionError("a fixed extent always ends")
        at = bisect_right(self.starts, extent.start)
        self.starts.insert(at, extent.start)
        self.ends.insert(at, extent.end)
        self.frames.insert(at, frame_id)
        self.reach.insert(at, 0.0)
        for index in range(at, len(self.ends)):          # appends in time order: usually one
            earlier = self.reach[index - 1] if index else -math.inf
            self.reach[index] = max(earlier, self.ends[index])

    def overlaps_another(self, frame_id: str, extent: Extent) -> bool:
        """Whether an extent on another Frame than `frame_id` overlaps `extent`."""
        last = len(self.starts) if extent.end is None else bisect_left(self.starts, extent.end)
        for index in range(last - 1, -1, -1):
            if self.reach[index] <= extent.start:
                return False
            if self.ends[index] > extent.start and self.frames[index] != frame_id:
                return True
        return False


@dataclass(slots=True)
class _Wall:
    """Every decided showing by Frame and by photo, and each Frame's kept still from the
    history. Extents are computed from what is decided so far: a later decision on a Frame can
    only end a kept still sooner, so an extent never grows and a free answer stays true."""

    uncertainty: float
    frame_uncertainty: Mapping[str, float] = field(default_factory=dict)
    on_frame: dict[str, list[_Showing]] = field(default_factory=dict)
    # Each photo's showings that keep it after their end ("keep_this_photo": a later showing on
    # their Frame ends them); the others are in `_spans`.
    of_asset: dict[str, list[tuple[str, _Showing]]] = field(default_factory=dict)
    kept: dict[str, list[KeptStill]] = field(default_factory=dict)
    kept_on: dict[str, KeptStill] = field(default_factory=dict)
    # Each decided showing's extent, by Frame and by the showing's identity: valid until the
    # next showing on that Frame is decided (`add` drops the Frame's entries), since only a
    # later showing on its own Frame changes an extent. Decided showings stay referenced in
    # `on_frame`, so an identity is never reused while its entry exists.
    _extents: dict[str, dict[int, Extent]] = field(default_factory=dict)
    # Each photo's extents that no later showing can change (every after-state but
    # "keep_this_photo": `on_screen_extent` reads no other showing for them), computed once and
    # indexed by start (`_Spans`), so rule 1 reads only the ones that can overlap. Without it a
    # long plan on a small pool rechecked every earlier showing of a photo at every slot (a
    # perpetual Default Scene on an 8 s cycle: seconds per pass, holding the coordination lock).
    _spans: dict[str, _Spans] = field(default_factory=dict)
    # Decision 0032: each photo's reservations (frame id, extent), fixed for the walk; an open
    # extent is allowed, so they are kept apart from `_spans`.
    reservations: dict[str, list[tuple[str, Extent]]] = field(default_factory=dict)

    def guard_uncertainty(self, frame_id: str) -> float:
        return frame_clock_uncertainty(frame_id, self.uncertainty, self.frame_uncertainty)

    def reserve(self, reservation: Reservation) -> None:
        self.reservations.setdefault(reservation.asset_id, []).append(
            (reservation.frame_id, reservation.extent))

    def add(self, frame_id: str, showing: _Showing) -> None:
        self.on_frame.setdefault(frame_id, []).append(showing)
        self._extents.pop(frame_id, None)
        if showing.asset_id is None:
            return
        if showing.after_end == "keep_this_photo":
            self.of_asset.setdefault(showing.asset_id, []).append((frame_id, showing))
        else:
            self._spans.setdefault(showing.asset_id, _Spans()).add(
                self.extent(frame_id, showing), frame_id)

    def add_kept(self, still: KeptStill) -> None:
        self.kept.setdefault(still.asset_id, []).append(still)
        self.kept_on[still.frame_id] = still

    def extent(self, frame_id: str, showing: _Showing) -> Extent:
        return on_screen_extent(showing, self.on_frame.get(frame_id, ()),
                                self.guard_uncertainty(frame_id))

    def kept_extent(self, still: KeptStill) -> Extent | None:
        """A kept still from the history holds from `since` until a showing on its Frame
        replaces what the Frame keeps at or after it (`on_screen_extent`'s rule for a kept
        layer, with the guard)."""
        guard = 2 * self.guard_uncertainty(still.frame_id)
        replaced = [at for showing in self.on_frame.get(still.frame_id, ())
                    if (at := replaces_kept_at(showing)) is not None and at >= still.since]
        start = still.since - guard
        if not replaced:
            return Extent(start=start)
        end = max(still.since, min(replaced)) + guard
        return Extent(start=start, end=end) if end > start else None

    def decided_extent(self, frame_id: str, showing: _Showing) -> Extent:
        """`extent` of a showing already decided on `frame_id` (memoised; see `_extents`)."""
        memo = self._extents.setdefault(frame_id, {})
        found = memo.get(id(showing))
        if found is None:
            found = memo[id(showing)] = self.extent(frame_id, showing)
        return found

    def free(self, asset_id: str, frame_id: str, extent: Extent) -> bool:
        """Rule 1: no extent of `asset_id` on another Frame overlaps `extent`, a reservation's
        included (decision 0032: a reservation never blocks its own Frame)."""
        for other, held in self.reservations.get(asset_id, ()):
            if other != frame_id and held.overlaps(extent):
                return False
        spans = self._spans.get(asset_id)
        if spans is not None and spans.overlaps_another(frame_id, extent):
            return False
        for other, showing in self.of_asset.get(asset_id, ()):   # kept stills: they may grow
            if other == frame_id:
                continue
            guard = 2 * self.guard_uncertainty(other)
            # Every extent starts at its showing's start less the guard: one that starts at or
            # after `extent` ends cannot overlap it (a cheap test before the extent itself).
            if extent.end is not None and showing.start - guard >= extent.end:
                continue
            if self.decided_extent(other, showing).overlaps(extent):
                return False
        for still in self.kept.get(asset_id, ()):
            if still.frame_id != frame_id:
                held = self.kept_extent(still)
                if held is not None and held.overlaps(extent):
                    return False
        return True

    def on_screen(self, before: float) -> tuple[OnScreen, ...]:
        """`WallPlan.on_screen`: reservations, every decided showing with a photo that starts
        before `before`, and kept stills still held."""
        found = [OnScreen(asset_id=asset_id, frame_id=frame_id, extent=extent)
                 for asset_id, held in self.reservations.items() for frame_id, extent in held]
        for frame_id, showings in self.on_frame.items():
            found.extend(OnScreen(asset_id=showing.asset_id, frame_id=frame_id,
                                  extent=self.decided_extent(frame_id, showing))
                         for showing in showings
                         if showing.asset_id is not None and showing.start < before)
        for stills in self.kept.values():
            found.extend(OnScreen(asset_id=still.asset_id, frame_id=still.frame_id, extent=held)
                         for still in stills if (held := self.kept_extent(still)) is not None)
        return tuple(found)

    def previous(self, frame_id: str, before: float) -> str | None:
        """The Frame's latest decided photo starting before `before`, else its kept still."""
        latest: _Showing | None = None
        for showing in self.on_frame.get(frame_id, ()):
            if (showing.asset_id is not None and showing.start < before
                    and (latest is None or showing.start >= latest.start)):
                latest = showing
        if latest is not None:
            return latest.asset_id
        still = self.kept_on.get(frame_id)
        return still.asset_id if still is not None else None


class _Walk:
    """One `plan_wall` call's state (module docstring, steps 1 to 5)."""

    def __init__(self, candidates: Mapping[str, Candidate], lines: Mapping[str, SceneLine],
                 pools: Mapping[str, frozenset[str]], *, window: PlanWindow, uncertainty: float,
                 frame_uncertainty: Mapping[str, float], limits: WallLimits,
                 settings: FitSettings, never: frozenset[str],
                 paced: Mapping[tuple[str, str], PacedLine]) -> None:
        self.candidates, self.lines, self.pools = candidates, lines, pools
        self.never = never
        self.window, self.limits, self.settings = window, limits, settings
        self.wall = _Wall(uncertainty, frame_uncertainty)
        self.placed: dict[str, Placed] = {}
        self.unfilled: dict[str, Unfilled] = {}
        self.measure: dict[str, None] = {}
        # Judged photos whose key is due a new measurement, in the order the walk judged them.
        self.due: dict[str, None] = {}
        self.prepare: dict[str, tuple[list[str], float]] = {}
        # The slots a measurement or a preparation was asked for (`_request`), each with the photos
        # asked for it: left unfilled, each is `photo_on_its_way`.
        self.awaited: dict[str, set[str]] = {}
        self.reserved: frozenset[str] = frozenset()
        # Caches within this call. A slot's class is what its standings depend on (its pool,
        # Frame target, crop limit and side of the preparation window), numbered once per slot so a
        # standing is looked up by (asset id, class) without hashing the target again.
        self._classes: dict[tuple, int] = {}
        self._class_of: dict[str, int] = {}
        self._standings: dict[tuple[str, int], tuple[_Standing, Fits | None]] = {}
        self._offerable: dict[tuple[str, int], tuple[int, tuple[_Offer, ...]]] = {}
        self._pool_offers: dict[int, dict[str, _Offer]] = {}
        self._ranked: dict[str, tuple[int, tuple[str, ...]]] = {}
        self._picks: dict[str, int] = {}
        # Decision 0043: the slots still to walk, each Run's turns on each Frame in order, what
        # the videos placed so far added and set aside.
        self.queue: list[tuple[float, str, Slot]] = []
        self.turns: dict[tuple[str, str], list[Slot]] = {}
        self.made: list[Slot] = []
        self.aside: set[str] = set()
        # Decision 0054: the paced Runs' lines, the step each One video leads Run is in, how many
        # slots there are, the ids in use, and where the walk stopped.
        self.paced = paced
        self.steps: dict[str, tuple[float, float]] = {}
        self.count = 0
        self.taken: set[str] = set()
        self.cut: float | None = None

    def run(self, slots: Sequence[Slot], fixed: Sequence[FixedShowing],
            kept: Sequence[KeptStill], reserved: Sequence[Reservation] = ()) -> WallPlan:
        for reservation in reserved:
            self.wall.reserve(reservation)
        for showing in fixed:
            self.wall.add(showing.frame_id, _Showing(showing.start, showing.end, showing.fade_in,
                                                     showing.after_end, showing.asset_id))
        for still in kept:
            self.wall.add_kept(still)
        self.count, self.taken = len(slots), {showing.slot_id for showing in fixed}
        hand_placed = [slot for slot in slots if not slot.pool]
        self.reserved = frozenset(asset for slot in hand_placed for asset in slot.authored)
        for slot in sorted(slots, key=_turn_start):
            if slot.run and self._paced(slot) is None:
                self.turns.setdefault((slot.run, slot.frame_id), []).append(slot)
        for group in self._instants([slot for slot in hand_placed if self._paced(slot) is None]):
            for slot in group:
                self._hand_placed(slot)
        for group in self._instants([slot for slot in slots
                                     if slot.pool or self._paced(slot) is not None]):
            self._walk(group)
        ordered = sorted((slot for slot in (*slots, *self.made) if slot.slot_id not in self.aside),
                         key=lambda slot: (slot.start, slot.slot_id))
        return WallPlan(
            made=tuple(slot for slot in self.made if slot.slot_id not in self.aside),
            aside=frozenset(self.aside), cut=self.cut,
            placed=tuple(self.placed[slot.slot_id] for slot in ordered
                         if slot.slot_id in self.placed),
            unfilled=tuple(self.unfilled[slot.slot_id] for slot in ordered
                           if slot.slot_id in self.unfilled),
            measure=self._measurements(),
            prepare=tuple(PrepareNeed(asset_id=asset_id, slot_ids=tuple(slot_ids),
                                      earliest_start=earliest)
                          for asset_id, (slot_ids, earliest) in self.prepare.items()),
            on_screen=self.wall.on_screen(self.window.preparation_end),
        )

    def _instants(self, slots: Sequence[Slot]) -> Iterator[list[Slot]]:
        """The slots by start instant, earliest first, those each group's videos add included and
        those they set aside left out."""
        self.queue = [(slot.start, slot.slot_id, slot) for slot in slots]
        heapq.heapify(self.queue)
        while self.queue:
            start, group = self.queue[0][0], []
            if self.cut is not None and start >= self.cut:
                return
            while self.queue and self.queue[0][0] == start:
                slot = heapq.heappop(self.queue)[2]
                if slot.slot_id not in self.aside:
                    group.append(slot)
            if group:
                yield group

    def _video_end(self, candidate: Candidate, slot: Slot) -> float | None:
        """When a video on `slot` ends (decision 0043), were nothing offered in its way; None for a
        photo, a slot of no Run and a video whose length is not known: the slot's end."""
        duration = candidate.variant.duration if candidate.variant is not None else candidate.duration
        if (candidate.kind != "video" or duration is None or not slot.run
                or (len(self.made) >= self.limits.max_after_videos and self._paced(slot) is None)):
            return None
        end = slot.start + video_seconds(duration, slot.lead)
        return end if slot.plays_until is None else max(min(end, slot.plays_until),
                                                        math.nextafter(slot.start, math.inf))

    def _end(self, candidate: Candidate, slot: Slot) -> float:
        end = self._video_end(candidate, slot)
        if end is None:
            return slot.end
        if slot.before is not None and self._in_steps(slot):
            # Its step's end is fixed: it holds there, or is cut (`_finishes`). Where its Run ends
            # inside the step (`slot.end`), it may play on to its own end.
            return min(max(end, slot.end), slot.before)
        if slot.before is None or end < slot.before - SHORTEST:
            return end
        # Cut there, or its last frame held the moment until then: too short a time for a picture.
        return max(slot.before, slot.end) if end > slot.before else slot.before

    def _finishes(self, candidate: Candidate, slot: Slot) -> bool:
        """Whether nothing already offered on the Frame would cut the candidate short; in a step the
        shortest video leads (decision 0054), whether it lasts to the step's end."""
        end = self._video_end(candidate, slot)
        line = self._paced(slot)
        if (end is not None and slot.before is not None and line is not None and line.in_steps
                and line.pace.leader == "shortest"):
            return end >= slot.before - JOIN
        return end is None or slot.before is None or end <= slot.before + JOIN

    def _after_video(self, slot: Slot, end: float) -> float:
        """A video placed on `slot` to `end`: its Run's later turns there it runs into are set
        aside and the slot after it is queued. Answers the video's fade-out."""
        turns = self.turns[(slot.run, slot.frame_id)]
        at = next(index for index, each in enumerate(turns) if each.slot_id == slot.slot_id)
        # Its own slot first, with every later turn: the video may end within either.
        following = turns[at:]
        after = turn_after(end, [Turn(each.slot_id, _turn_start(each), each.end)
                                 for each in following], slot.seconds)
        reach = end if after is None else after.end
        gone = [each for each in following[1:] if _turn_start(each) < reach - JOIN]
        self.aside.update(each.slot_id for each in gone)
        ends_with = next((each for each in reversed(following) if _turn_start(each) < end - JOIN), slot)
        kept = [each for each in turns if each not in gone]
        if after is not None:
            rejoined = next(each for each in following if each.slot_id == after.rejoins.turn_id)
            lead = min(slot.lead, (end - slot.start) / 2)
            half = (after.end - end + lead) / 2
            made = rejoined.model_copy(update={
                "slot_id": after_video_id(slot.slot_id, after.end), "start": end - lead, "turn": end,
                "end": after.end, "fade_in": min(rejoined.fade_in, half),
                "fade_out": min(rejoined.fade_out, half), "rejoins": rejoined.slot_id,
                "avoid": frozenset(), "prefer": None, "pass_over": slot.pass_over | slot.avoid})
            self.made.append(made)
            heapq.heappush(self.queue, (made.start, made.slot_id, made))
            kept.insert(at + 1, made)
        self.turns[(slot.run, slot.frame_id)] = kept
        fade_out = 0.0 if after is not None and slot.lead > 0 else ends_with.fade_out
        return min(fade_out, max(0.0, end - slot.start - slot.fade_in))

    # --- Pace (decision 0054) ---

    def _paced(self, slot: Slot) -> PacedLine | None:
        return self.paced.get((slot.run, slot.frame_id))

    def _in_steps(self, slot: Slot) -> bool:
        line = self._paced(slot)
        return line is not None and line.in_steps

    def _walk(self, group: list[Slot]) -> None:
        """The slots starting at one instant: each step of One video leads together, hand-placed
        paced pictures, then every other slot."""
        steps: dict[tuple[str, float], list[Slot]] = {}
        others: list[Slot] = []
        for slot in group:
            if self._in_steps(slot):
                steps.setdefault((slot.run, _turn_start(slot)), []).append(slot)
            elif slot.pool:
                others.append(slot)
            else:
                self._hand_placed(slot)
        for key in sorted(steps):
            self._step(*key, steps[key])
        self._instant(others)

    def _choose(self, slots: list[Slot]) -> None:
        for slot in slots:
            if not slot.pool:
                self._hand_placed(slot)
        self._instant([slot for slot in slots if slot.pool])

    def _step(self, run: str, turn: float, slots: list[Slot]) -> None:
        """One video leads: `run`'s slots whose turn starts at `turn`. One whose end is fixed takes
        what suits it; the others are the Run's next step, or join the one playing."""
        self._choose([slot for slot in slots if slot.before is not None])
        slots = [slot for slot in slots if slot.before is None]
        if not slots:
            return
        start, end = self.steps.get(run, (math.inf, -math.inf))
        if not start <= turn < end - JOIN:
            end = self._lead(turn, slots)
            self.steps[run] = (turn, end)
        ready = [self._until(slot, end) for slot in slots]
        self._choose([slot for slot in ready if slot.slot_id not in self.placed])
        for slot in ready:
            self._go_on(slot, end)

    def _lead(self, turn: float, slots: list[Slot]) -> float:
        """Learn when the step `slots` start at `turn` ends, and place the video that leads it. Only
        pictures that can be seen lead, unless none can."""
        offers, verdicts, _ = self._offers(slots)
        matched = _least_crop(_greedy(offers), offers, verdicts)
        seen = [slot for slot in slots if self._paced(slot).seen_at(turn)] or slots
        ends = {slot.slot_id: self._video_end(self.candidates[matched[slot.slot_id]], slot)
                for slot in seen if slot.slot_id in matched}
        videos = {slot_id: end for slot_id, end in ends.items() if end is not None}
        end = step_end(self._paced(slots[0]).pace, slots[0].end, videos=tuple(videos.values()),
                       photos=len(videos) < len(ends))
        leader = next((slot for slot in slots if videos.get(slot.slot_id) == end), None)
        if leader is not None:
            asset_id = matched[leader.slot_id]
            again = bool(leader.pool) and self.lines[leader.scene_id].picked(asset_id)
            self._place(self._until(leader, end), self.candidates[asset_id],
                        verdicts[(leader.slot_id, asset_id)],
                        pass_number=self._pick(leader, asset_id) if leader.pool else None, again=again)
        return end

    def _until(self, slot: Slot, end: float) -> Slot:
        """`slot` in a step ending at `end`; a photo stops with its Run."""
        line = self._paced(slot)
        ends = end if line.body_ends_at is None else min(end, line.body_ends_at)
        return slot.model_copy(update={
            "before": end, "end": ends,
            "after_end": line.keeps(ends)})

    def _go_on(self, slot: Slot, end: float) -> None:
        """Queue the picture after `slot`'s, which ends at `end`: none when the next one stands
        already (Each on its own, `Slot.before`), its Run is over or the plan ends."""
        line = self._paced(slot)
        before = None if line.in_steps else slot.before
        if ((before is not None and end >= before - JOIN) or line.is_last(end)
                or end - line.lead >= self.window.plan_end):
            return
        lead = line.leads_into(slot.start, end) if end - slot.start > JOIN else 0.0
        limits = [limit for limit in (before, line.body_ends_at) if limit is not None]
        ends = photo_end(end, line.seconds, min(limits, default=None))
        fade_in, fade_out = line.fades(end - lead, ends, last=line.is_last(ends))
        made = slot.model_copy(update={
            "slot_id": paced_id(slot.slot_id, end, self.taken), "start": end - lead, "turn": end,
            "end": ends, "before": before, "fade_in": fade_in, "fade_out": fade_out,
            "after_end": line.keeps(ends),
            "rejoins": slot.slot_id, "prefer": None,
            # A hand-placed picture's listed photos stay out; a Skip's photo is passed over once.
            "avoid": frozenset() if slot.pool else slot.avoid,
            "pass_over": slot.avoid if slot.pool else frozenset()})
        if self.count >= self.limits.max_slots:
            self.cut = made.start if self.cut is None else min(self.cut, made.start)
            return
        self.count += 1
        self.made.append(made)
        heapq.heappush(self.queue, (made.start, made.slot_id, made))

    def _measurements(self) -> tuple[str, ...]:
        """`WallPlan.measure`: the unmeasured requested, then the due, placed ones first."""
        placed = [placed.asset_id for placed in self.placed.values()
                  if placed.asset_id in self.due]
        wanted = dict.fromkeys([*self.measure, *placed, *self.due])
        return tuple(wanted)[:self.limits.max_measurements]

    def _hand_placed(self, slot: Slot) -> None:
        """Step 1: the first authored photo that fits and is free."""
        depth = 1 + self.limits.offer_extra
        requested, possible = 0, False
        for asset_id in slot.authored:
            candidate = self.candidates.get(asset_id)
            if candidate is None or asset_id in slot.avoid:
                continue
            standing, verdict = self._standing(candidate, slot)
            if standing == "no":
                continue
            possible = True
            if standing == "unusable" or not self._free(candidate, slot):
                continue
            if standing == "take":
                self._place(slot, candidate, verdict, pass_number=None)
                return
            if requested < depth:
                self._request(standing, asset_id, slot)
                requested += 1
        self._unfilled(slot, "no_photo_free" if possible else "authored_no_eligible_alternative")

    def _instant(self, group: list[Slot]) -> None:
        """Steps 2 to 5 for the Scene-line slots starting at one instant; a slot whose `prefer`red
        photo it takes (`_preferred`) is placed first and leaves the group."""
        group = [slot for slot in group if not self._preferred(slot)]
        if not group:
            return
        offers, verdicts, possible = self._offers(group)
        matched = _least_crop(_greedy(offers), offers, verdicts)
        by_id = {slot.slot_id: slot for slot in group}
        for slot_id in sorted(matched):
            slot, asset_id = by_id[slot_id], matched[slot_id]
            again = self.lines[slot.scene_id].picked(asset_id)
            self._place(slot, self.candidates[asset_id], verdicts[(slot_id, asset_id)],
                        pass_number=self._pick(slot, asset_id), again=again)
        for slot in group:
            if slot.slot_id not in matched:
                self._repeat_or_unfilled(slot, possible=slot.slot_id in possible)

    def _offers(self, group: Sequence[Slot]) -> tuple[
            dict[str, list[str]], dict[tuple[str, str], Fits], set[str]]:
        """Step 2: what each slot offers, best first, the fit verdict of each, and the slots something
        fits; what a slot lacks a measurement or a copy of is asked for."""
        depth = len(group) + self.limits.offer_extra
        offers: dict[str, list[str]] = {}
        verdicts: dict[tuple[str, str], Fits] = {}
        possible: set[str] = set()
        for slot in group:
            taken: list[str] = []
            requested = 0
            for asset_id, standing, verdict in self._offerable_to(slot):
                if asset_id in slot.avoid:
                    continue
                possible.add(slot.slot_id)
                if asset_id in slot.pass_over:
                    continue
                candidate = self.candidates[asset_id]
                if standing == "unusable" or not self._free(candidate, slot):
                    continue
                if standing == "take":
                    if not self._finishes(candidate, slot):
                        continue            # step 5 takes it, cut short, before an empty slot
                    taken.append(asset_id)
                    verdicts[(slot.slot_id, asset_id)] = verdict
                    if len(taken) >= depth:
                        break
                elif requested < depth:
                    self._request(standing, asset_id, slot)
                    requested += 1
            offers[slot.slot_id] = taken
        return offers, verdicts, possible

    def _offerable_to(self, slot: Slot) -> Iterator[_Offer]:
        """The photos a slot may offer, in order: its Scene line's, or its own hand-placed ones."""
        if slot.pool:
            yield from self._line_offerable(slot)
            return
        for asset_id in slot.authored:
            if (candidate := self.candidates.get(asset_id)) is not None:
                standing, verdict = self._standing(candidate, slot)
                if standing != "no":
                    yield asset_id, standing, verdict

    def _preferred(self, slot: Slot) -> bool:
        """Previous: place the slot's `prefer`red photo when it is not avoided or listed, is in the
        slot's pool, fits, is usable and is free. False (nothing placed) otherwise, and the slot
        takes the line's next."""
        asset_id = slot.prefer
        candidate = self.candidates.get(asset_id) if asset_id is not None else None
        if candidate is None or asset_id in slot.avoid or asset_id in self.never:
            return False
        return self._take_again(slot, candidate, repeat=False)

    def _take_again(self, slot: Slot, candidate: Candidate, *, repeat: bool) -> bool:
        """Place a photo named outside the line's walk (the Frame's previous one, Previous's) when it
        is the slot's own (in `pools[slot.pool]`: never another Scene's photo, whatever the Frame
        showed before), fits the slot, is usable and is free; its pass is the line's when the line
        holds it."""
        if candidate.asset_id not in self.pools.get(slot.pool, frozenset()):
            return False
        standing, verdict = self._standing(candidate, slot)
        if standing != "take" or not self._free(candidate, slot):
            return False
        again = repeat or self.lines[slot.scene_id].picked(candidate.asset_id)
        try:
            pass_number = self._pick(slot, candidate.asset_id)
        except KeyError:   # in the slot's pool but not read into its line (Previous's photo)
            pass_number = self.lines[slot.scene_id].pass_number
        self._place(slot, candidate, verdict, pass_number=pass_number, repeat=repeat, again=again)
        return True

    def _repeat_or_unfilled(self, slot: Slot, *, possible: bool) -> None:
        """Step 5, content first: the Frame's previous photo again, when it is neither listed nor
        avoided, is in the slot's pool, still fits this slot, is usable and is free; else a photo whose key content is
        unknown (`_unjudged`); else a photo the slot passes over (`pass_over`), on the previous photo's
        terms, so the Frame is not left blank for it."""
        asset_id = self.wall.previous(slot.frame_id, slot.start)
        candidate = self.candidates.get(asset_id) if asset_id is not None else None
        if (candidate is not None and asset_id not in self.never and asset_id not in slot.avoid
                and self._take_again(slot, candidate, repeat=True)):
            return
        if self._unjudged(slot):
            return
        for asset_id in sorted(slot.pass_over - slot.avoid - self.never):
            candidate = self.candidates.get(asset_id)
            if candidate is not None and self._take_again(slot, candidate, repeat=False):
                return
        for asset_id, standing, verdict in self._line_offerable(slot):
            candidate = self.candidates[asset_id]
            if (standing == "take" and asset_id not in slot.avoid
                    and not self._finishes(candidate, slot) and self._free(candidate, slot)):
                again = self.lines[slot.scene_id].picked(asset_id)
                self._place(slot, candidate, verdict, pass_number=self._pick(slot, asset_id),
                            again=again)
                return
        self._unfilled(slot, "no_photo_free" if possible else "no_photo_fits")

    def _unfilled(self, slot: Slot, reason: UnfilledReason) -> None:
        """Leave `slot` without a photo: `photo_on_its_way` when one was asked for it, else `reason`."""
        self.unfilled[slot.slot_id] = Unfilled(
            slot_id=slot.slot_id,
            reason="photo_on_its_way" if slot.slot_id in self.awaited else reason,
            end=None if self._paced(slot) is None else slot.end)
        if self._paced(slot) is not None and not self._in_steps(slot):
            self._go_on(slot, slot.end)

    def _unjudged(self, slot: Slot) -> bool:
        """Step 5's last resort: place the line's first photo of the slot's pool whose key
        content is unknown, that passes `shape_fit`, is usable and is free, centred. Inside the
        preparation window an unprepared one is requested (at most `depth`) and skipped."""
        target = slot.target
        if target is None:
            return False
        pool = self.pools.get(slot.pool, frozenset())
        inside = slot.start < self.window.preparation_end
        requested, depth = 0, 1 + self.limits.offer_extra
        for asset_id in self._line_ranked(slot.scene_id):
            candidate = self.candidates.get(asset_id)
            if (asset_id not in pool or asset_id in self.reserved or candidate is None
                    or asset_id in self.never or asset_id in slot.avoid
                    or asset_id in slot.pass_over
                    or candidate.kind != "image" or candidate.preparation_failure
                    or isinstance(candidate.analysis, Measured)
                    or judged_size(candidate) is None
                    or candidate_shape_fit(candidate, target, slot.crop_limit,
                                           self.settings) is not None):
                continue
            if (candidate.variant is not None
                    and not variant_usable(candidate, target, self.settings)):
                continue
            if not self._free(candidate, slot):
                continue
            if inside and candidate.variant is None:
                if requested < depth:
                    self._request("prepare", asset_id, slot)
                    requested += 1
                continue
            again = self.lines[slot.scene_id].picked(asset_id)
            self._place(slot, candidate, Fits(
                crop=CENTRED, crop_share=crop_share(candidate.original_width,
                                                    candidate.original_height, target.aspect),
                interest_kept=1.0), pass_number=self._pick(slot, asset_id), again=again)
            return True
        return False

    def _slot_class(self, slot: Slot) -> int:
        number = self._class_of.get(slot.slot_id)
        if number is None:
            key = (slot.pool, slot.target, slot.crop_limit,
                   slot.start < self.window.preparation_end)
            number = self._classes.setdefault(key, len(self._classes))
            self._class_of[slot.slot_id] = number
        return number

    def _standing(self, candidate: Candidate, slot: Slot) -> tuple[_Standing, Fits | None]:
        key = (candidate.asset_id, self._slot_class(slot))
        standing = self._standings.get(key)
        if standing is None:
            standing = self._standings[key] = _standing(
                candidate, slot.target, slot.crop_limit, self.settings,
                inside=slot.start < self.window.preparation_end)
            if isinstance(candidate.analysis, Measured) and candidate.analysis.due:
                self.due[candidate.asset_id] = None
        return standing

    def _line_offerable(self, slot: Slot) -> tuple[_Offer, ...]:
        """The slot's Scene line (`SceneLine.ranked`) narrowed to the photos of its pool a slot
        of its class could take or request: not hand-placed, and fitting (module docstring,
        step 2). Where else each is on screen is asked by the caller."""
        ranked = self._line_ranked(slot.scene_id)
        version = self._picks.get(slot.scene_id, 0)
        number = self._slot_class(slot)
        cached = self._offerable.get((slot.scene_id, number))
        if cached is None or cached[0] != version:
            offers = self._pool_offers.get(number)
            if offers is None:
                offers = self._pool_offers[number] = {}
                for asset_id in sorted(self.pools.get(slot.pool, frozenset())):
                    candidate = self.candidates.get(asset_id)
                    if asset_id in self.reserved or asset_id in self.never or candidate is None:
                        continue
                    standing, verdict = self._standing(candidate, slot)
                    if standing != "no":
                        offers[asset_id] = (asset_id, standing, verdict)
            cached = (version, tuple(offers[asset_id] for asset_id in ranked
                                     if asset_id in offers))
            self._offerable[(slot.scene_id, number)] = cached
        return cached[1]

    def _free(self, candidate: Candidate, slot: Slot) -> bool:
        showing = _Showing(slot.start, self._end(candidate, slot), slot.fade_in,
                           layer_after_end(slot.after_end, candidate.kind), candidate.asset_id)
        return self.wall.free(candidate.asset_id, slot.frame_id,
                              self.wall.extent(slot.frame_id, showing))

    def _place(self, slot: Slot, candidate: Candidate, verdict: Fits | None, *,
               pass_number: int | None, repeat: bool = False, again: bool = False) -> None:
        """Place `candidate` on `slot`. `again`: the photo was already picked in the slot's pass
        (or is the Frame's previous one), so on a slot another photo was asked for it is a
        stand-in. A photo whose own measurement or copy was the slot's only ask stands in for
        nothing: no other photo is on its way for the slot."""
        if verdict is None:
            raise AssertionError("a placement always carries the fit rule's verdict")
        end, line = self._end(candidate, slot), self._paced(slot)
        self.wall.add(slot.frame_id, _Showing(
            slot.start, end, slot.fade_in,
            layer_after_end(slot.after_end, candidate.kind), candidate.asset_id))
        own = line is not None or self._video_end(candidate, slot) is not None
        fade_in, fade_out = None, None
        if line is not None:
            fade_in, fade_out = line.fades(slot.start, end, last=line.is_last(end))
        elif own:
            fade_out = self._after_video(slot, end)
        self.placed[slot.slot_id] = Placed(
            slot_id=slot.slot_id, asset_id=candidate.asset_id, crop=verdict.crop,
            end=end if own else None, fade_in=fade_in, fade_out=fade_out,
            pass_number=pass_number, repeat=repeat,
            tentative=slot.start >= self.window.preparation_end and candidate.variant is None,
            stand_in=again and bool(self.awaited.get(slot.slot_id, set()) - {candidate.asset_id}))
        if line is not None and not line.in_steps:
            self._go_on(slot, end)

    def _request(self, standing: _Standing, asset_id: str, slot: Slot) -> None:
        """Ask for `asset_id`'s measurement or prepared copy for `slot`, within the pass's caps; a
        slot a photo was asked for is awaited (`awaited`)."""
        if standing == "measure":
            if asset_id not in self.measure and len(self.measure) < self.limits.max_measurements:
                self.measure[asset_id] = None
            if asset_id in self.measure:
                self._await(slot, asset_id)
            return
        need = self.prepare.get(asset_id)
        if need is None:
            if len(self.prepare) < self.limits.max_preparations:
                self.prepare[asset_id] = ([slot.slot_id], slot.start)
                self._await(slot, asset_id)
            return
        self._await(slot, asset_id)
        slot_ids, earliest = need
        if slot.slot_id not in slot_ids:
            slot_ids.append(slot.slot_id)
        self.prepare[asset_id] = (slot_ids, min(earliest, slot.start))

    def _await(self, slot: Slot, asset_id: str) -> None:
        """`asset_id` was asked for `slot`: the slot is awaited."""
        self.awaited.setdefault(slot.slot_id, set()).add(asset_id)

    def _line_ranked(self, scene_id: str) -> tuple[str, ...]:
        """`SceneLine.ranked`, read again only after a pick changed the line."""
        version = self._picks.get(scene_id, 0)
        cached = self._ranked.get(scene_id)
        if cached is None or cached[0] != version:
            cached = (version, self.lines[scene_id].ranked())
            self._ranked[scene_id] = cached
        return cached[1]

    def _pick(self, slot: Slot, asset_id: str) -> int:
        """`asset_id` picked in `slot`'s Scene line, at the slot's start."""
        pass_number = self.lines[slot.scene_id].pick(asset_id, at=slot.start)
        self._picks[slot.scene_id] = self._picks.get(slot.scene_id, 0) + 1
        return pass_number


def _turn_start(slot: Slot) -> float:
    return slot.start if slot.turn is None else slot.turn


def _greedy(offers: Mapping[str, Sequence[str]]) -> list[str]:
    """Step 3: the offered photos in rank order (smallest position in any offering slot's list,
    then asset id), each kept while the kept set still has a matching giving every kept photo
    its own slot (Kuhn's augmenting path). Greedy is optimal here: the sets of photos that can
    each have their own slot are the independent sets of a transversal matroid."""
    rank: dict[str, int] = {}
    adjacency: dict[str, list[str]] = {}
    for slot_id in sorted(offers):
        for position, asset_id in enumerate(offers[slot_id]):
            rank[asset_id] = min(rank.get(asset_id, position), position)
            adjacency.setdefault(asset_id, []).append(slot_id)
    holder: dict[str, str] = {}   # slot id -> asset id

    def augment(asset_id: str, seen: set[str]) -> bool:
        for slot_id in adjacency[asset_id]:
            if slot_id in seen:
                continue
            seen.add(slot_id)
            if slot_id not in holder or augment(holder[slot_id], seen):
                holder[slot_id] = asset_id
                return True
        return False

    kept: list[str] = []
    for asset_id in sorted(rank, key=lambda asset: (rank[asset], asset)):
        if len(kept) == len(offers):
            break
        if augment(asset_id, set()):
            kept.append(asset_id)
    return kept


# A cost above any matching of real edges (each crop share is at most 1).
_NO_EDGE = 1e6


def _least_crop(kept: Sequence[str], offers: Mapping[str, Sequence[str]],
                verdicts: Mapping[tuple[str, str], Fits]) -> dict[str, str]:
    """Step 4: every kept photo on a slot that offered it, least total crop share first
    (Kuhn-Munkres; rows by asset id, columns by slot id, so ties fall the same way each time).
    Returns slot id -> asset id."""
    rows = sorted(kept)
    columns = sorted(offers)
    if not rows:
        return {}
    cost = [[verdicts[(slot_id, asset_id)].crop_share if (slot_id, asset_id) in verdicts
             else _NO_EDGE for slot_id in columns] for asset_id in rows]
    return {columns[column]: rows[row] for row, column in enumerate(_hungarian(cost))}


def _hungarian(cost: Sequence[Sequence[float]]) -> list[int]:
    """The minimum-cost assignment of every row to a distinct column (rows <= columns), by
    Kuhn-Munkres with potentials, O(rows^2 x columns). Returns each row's column."""
    rows, columns = len(cost), len(cost[0])
    u = [0.0] * (rows + 1)
    v = [0.0] * (columns + 1)
    owner = [0] * (columns + 1)    # column -> row, 1-based; 0 is none
    way = [0] * (columns + 1)
    for row in range(1, rows + 1):
        owner[0] = row
        column = 0
        least = [math.inf] * (columns + 1)
        used = [False] * (columns + 1)
        while True:
            used[column] = True
            current, delta, nearest = owner[column], math.inf, 0
            for other in range(1, columns + 1):
                if used[other]:
                    continue
                reduced = cost[current - 1][other - 1] - u[current] - v[other]
                if reduced < least[other]:
                    least[other], way[other] = reduced, column
                if least[other] < delta:
                    delta, nearest = least[other], other
            for index in range(columns + 1):
                if used[index]:
                    u[owner[index]] += delta
                    v[index] -= delta
                else:
                    least[index] -= delta
            column = nearest
            if owner[column] == 0:
                break
        while column:
            previous = way[column]
            owner[column] = owner[previous]
            column = previous
    result = [0] * rows
    for column in range(1, columns + 1):
        if owner[column]:
            result[owner[column] - 1] = column - 1
    return result
