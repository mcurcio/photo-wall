"""A plan's continuations as layers: the one model of what a Frame shows past its plan's layers
(decision 0032, slice B). Central's wall plan and coordination, and the Player's executor, read a
`Continuation`'s slots only through these functions, so "what shows on this Frame at t" has one
answer on both sides.

Pure, stdlib and contracts only.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from collections.abc import Collection, Iterable, Iterator, Sequence

from contracts.models import (
    Continuation,
    Layer,
    Plan,
    RestingShow,
    SparePhoto,
    Variant,
    video_seconds,
)

SPARE_PREFIX = "spare-"

CONTINUATION_PREFIX = "cont-"
"""Every generated layer's assignment id starts with it; a planned layer's never does."""


def continuation_assignment_id(continuation: Continuation, slot: int, source: str) -> str:
    """The generated layer's assignment id: CONTINUATION_PREFIX, the slot, "-" and the first 32 hex
    digits of the SHA-256 of the canonical JSON [output_id, run_id, start, slot, source].
    Deterministic, so every pass of the executor, and Central regenerating an observation, name one
    slot alike; distinct across revisions whose continuation starts differ. The slot is readable in
    it because slots differ in length, by what the Player holds, which Central does not know.
    ValueError for a negative slot."""
    if slot < 0:
        raise ValueError("negative slot")
    canonical = json.dumps([continuation.output_id, continuation.run_id, continuation.start, slot,
                            source], separators=(",", ":"))
    return f"{CONTINUATION_PREFIX}{slot}-{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"


def _turn_seconds(continuation: Continuation, source: Layer) -> float:
    """How long after a slot's turn starts the next slot's does: the continuation's `seconds` for a
    still, the rest of the video for a video (its layer starts `lead` before its turn); with
    `keeps_steps` (decision 0054), what its layer lasts in the plan for either."""
    if continuation.keeps_steps and (step := source.end - source.start - continuation.lead) > 0:
        return step
    duration = source.variant.duration if source.variant is not None else None
    if duration is None:
        return continuation.seconds
    return video_seconds(duration, continuation.lead) - continuation.lead


def _slots(continuation: Continuation, shown: Sequence[Layer], start: float,
           end: float) -> Iterator[tuple[int, float, float, Layer]]:
    """Every slot (its number, start, end and source) overlapping [start, end), in order, when the
    slots cycle through `shown`; the last one is cut at `until`, and none starts at or past it."""
    turns = [_turn_seconds(continuation, source) for source in shown]
    rounds = max(0, math.floor((start - continuation.start) / math.fsum(turns)) - 1)
    slot, turn = rounds * len(shown), continuation.start + rounds * math.fsum(turns)
    until = math.inf if continuation.until is None else continuation.until
    while (begin := turn - continuation.lead) < min(end, until):
        turn += turns[slot % len(shown)]
        if min(turn, until) > start:
            yield slot, begin, min(turn, until), shown[slot % len(shown)]
        slot += 1


def _slot_layer(continuation: Continuation, slot: int, begin: float, finish: float,
                source: Layer) -> Layer:
    length = finish - begin
    fade_in = continuation.fade_in if continuation.fade_in <= length else 0.0
    fade_out = min(continuation.fade_out, length - fade_in)
    return source.model_copy(update={
        "assignment_id": continuation_assignment_id(continuation, slot, source.assignment_id),
        "start": begin, "end": finish, "media_origin": begin, "fade_in": fade_in,
        "fade_out": fade_out, "awaits_grant": False,
    })


def spare_id(output_id: str, run_id: str, variant: Variant) -> str:
    """A spare's id (`SparePhoto`, decision 0056): the same in every plan of its Run on its Output that
    lists this copy."""
    canonical = json.dumps([output_id, run_id, variant.key], separators=(",", ":"))
    return f"{SPARE_PREFIX}{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"


def _spare_layer(like: Layer, spare: SparePhoto) -> Layer:
    """A spare as the source of a slot: a layer of its Run as `like` is. Its own times are never
    played (every slot has its own)."""
    return like.model_copy(update={
        "assignment_id": spare.spare_id, "variant": spare.variant, "crop": spare.crop,
        "after_end": spare.after_end, "ends_early": "hold_last", "awaits_grant": False})


def continuation_sources(plan: Plan, continuation: Continuation) -> tuple[Layer, ...]:
    """Every photo `continuation` cycles through, as the layer its slots copy, in the order of a
    round: its spares (decision 0056), then the plan's own layers it lists."""
    layers = {layer.assignment_id: layer for layer in plan.layers}
    listed = tuple(layers[photo] for photo in continuation.photos)
    return (*(_spare_layer(listed[0], spare) for spare in continuation.spares), *listed)


def continuation_layers(plan: Plan, continuation: Continuation, *, held: Collection[str],
                        start: float, end: float) -> tuple[Layer, ...]:
    """The layers of `continuation` (one of `plan.continuations`) that overlap [start, end), in slot
    order. `held` is the ids of its `continuation_sources` whose bytes the caller holds; slot k shows
    the (k mod n)-th of those sources, n their count; none held gives no layers.

    Each layer copies its source layer but for `assignment_id`
    (`continuation_assignment_id`), `start`, `end`, `media_origin` (= its start), `fade_in`,
    `fade_out` (cut so the fades fit when `until` shortens the last slot) and `awaits_grant`
    (always False: a continuation never waits for a grant). A slot whose start is at or past
    `until` is not generated. ValueError when `continuation` is not one of `plan.continuations` or
    `end` <= `start`."""
    if continuation not in plan.continuations:
        raise ValueError("continuation not in plan")
    if end <= start:
        raise ValueError("empty window")
    shown = [source for source in continuation_sources(plan, continuation) if source.assignment_id in held]
    if not shown:
        return ()
    return tuple(_slot_layer(continuation, slot, begin, finish, source)
                 for slot, begin, finish, source in _slots(continuation, shown, start, end))


def continuation_source(plan: Plan, assignment_id: str, *,
                        at: float) -> tuple[Continuation, int, Layer] | None:
    """The continuation, slot and source layer that generated `assignment_id` in `plan` for a
    showing observed at `at` (plan time), or None when none did (a planned layer's id, or another
    revision's), or when that slot cannot be on screen at `at`, give or take one slot, whatever the
    Player held (Central does not know). The slot's photo depends on what it held, so each listed
    photo is tried as the source. Central records a continuation slot's observation against its
    source photo."""
    number, _, _ = assignment_id.removeprefix(CONTINUATION_PREFIX).partition("-")
    if not assignment_id.startswith(CONTINUATION_PREFIX) or not number.isdecimal():
        return None
    slot = int(number)
    for continuation in plan.continuations:
        sources = continuation_sources(plan, continuation)
        turns = [_turn_seconds(continuation, source) for source in sources]
        earliest = continuation.start - continuation.lead + (slot - 1) * min(turns)
        latest = continuation.start + (slot + 2) * max(turns)
        if not earliest <= at < latest:
            continue
        for source in sources:
            if continuation_assignment_id(continuation, slot, source.assignment_id) == assignment_id:
                return continuation, slot, source
    return None


# --- Shows that rest (decision 0058) ----------------------------------------------------------------

Cover = tuple[float, float, float]
"""When something opaque stands over a show: its start, its end, and the seconds its fade-out takes."""
COVER_JOIN = 1e-3
"""Two covers this near follow each other."""


def cover_reach(covers: Iterable[Cover], at: float) -> tuple[float, float]:
    """How far `covers` hide what is beneath them from `at` on without a gap, and the fade-out of the
    last. Central asks it of what it planned, the Player of what it can play."""
    reach, fade_out = at, 0.0
    for start, end, fading in sorted(covers):
        if start > reach + COVER_JOIN:
            break
        if end > reach:
            reach, fade_out = end, fading
    return reach, fade_out


RESTING_PREFIX = "resting-"
"""A resting picture's id starts with it (`resting_id`)."""
REST_PREFIX = "rest-"
"""A layer made from a resting show, once uncovered (`resting_layers`)."""


def resting_id(output_id: str, run_id: str, variant: Variant) -> str:
    """A resting picture's id: the same in every plan while its Run rests on it there, so a Player
    that holds it holds it in the next plan too."""
    canonical = json.dumps([output_id, run_id, variant.key], separators=(",", ":"))
    return f"{RESTING_PREFIX}{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"


def resting_sources(show: RestingShow) -> tuple[Layer, ...]:
    """What `show` plays once uncovered, in the order of a round: its picture, then its spares."""
    return (show.picture, *(_spare_layer(show.picture, spare) for spare in show.spares))


def _uncovered(show: RestingShow, at: float) -> Continuation:
    """`show` as the continuation it is from `at` on. The spares are given to it as sources."""
    return Continuation(
        output_id=show.output_id, run_id=show.run_id, photos=(show.picture.assignment_id,), start=at,
        seconds=show.seconds, lead=show.lead, fade_in=show.fade_in, fade_out=show.fade_out,
        until=show.until)


def _rest_id(show: RestingShow, slot: int, at: float, source: str) -> str:
    canonical = json.dumps([show.output_id, show.run_id, float(at), slot, source], separators=(",", ":"))
    return f"{REST_PREFIX}{slot}-{struct.pack('>d', at).hex()}-{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"


def resting_layers(show: RestingShow, at: float, *, held: Collection[str], start: float,
                   end: float) -> tuple[tuple[Layer, str], ...]:
    """The layers of `show`, uncovered at `at`, that overlap [start, end), each with the id of the
    `resting_sources` it copies; `held` as in `continuation_layers`. The first begins at `at` itself,
    at full strength: nothing of its Run comes before it."""
    shown = [source for source in resting_sources(show) if source.assignment_id in held]
    if not shown or (show.until is not None and show.until <= at):
        return ()
    run = _uncovered(show, at)
    found = []
    for slot, begin, finish, source in _slots(run, shown, start, end):
        begin = max(begin, at)
        layer = _slot_layer(run, slot, begin, finish, source)
        found.append((_named(layer, slot, _rest_id(show, slot, at, source.assignment_id)), source.assignment_id))
    return tuple(found)


def _named(layer: Layer, slot: int, assignment_id: str) -> Layer:
    """An uncovered show's slot under its own id; the first comes in at full strength."""
    return layer.model_copy(update={
        "assignment_id": assignment_id, **({"fade_in": 0.0} if slot == 0 else {})})


def resting_slot(plan: Plan, assignment_id: str) -> tuple[RestingShow, Layer] | None:
    """The resting show of `plan` that made `assignment_id` (`resting_layers`), and the layer it made as
    far as Central knows it: its slot's start and length are for a Player that held every photo. None
    when no show of the plan did."""
    named = re.fullmatch(REST_PREFIX + r"([0-9]{1,9})-([0-9a-f]{16})-[0-9a-f]{32}", assignment_id)
    if named is None:
        return None
    slot, (at,) = int(named[1]), struct.unpack(">d", bytes.fromhex(named[2]))
    for show in plan.resting:
        for source in resting_sources(show):
            if _rest_id(show, slot, at, source.assignment_id) == assignment_id:
                run = _uncovered(show, at)
                begin = at + slot * show.seconds
                layer = _slot_layer(run, slot, begin, begin + _turn_seconds(run, source), source)
                return show, _named(layer, slot, assignment_id)
    return None


__all__ = ["CONTINUATION_PREFIX", "RESTING_PREFIX", "REST_PREFIX", "Cover", "continuation_assignment_id",
           "continuation_layers", "continuation_source", "continuation_sources", "cover_reach", "resting_id",
           "resting_layers", "resting_slot", "resting_sources", "spare_id"]
