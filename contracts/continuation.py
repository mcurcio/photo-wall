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
from collections.abc import Collection, Iterator, Sequence

from contracts.models import Continuation, Layer, Plan, SparePhoto, Variant, video_seconds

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


__all__ = ["CONTINUATION_PREFIX", "continuation_assignment_id", "continuation_layers",
           "continuation_source",
           "continuation_sources", "spare_id"]
