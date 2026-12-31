"""The Pi's own show as layers (decision 0063): which photo of a Frame's queue comes next. Pure: no
renderer, clock or file.

The own show is the bottom of its Frame's stack and plays by decision 0058's rule (player/stack.py). A
queue has no timetable: each turn begins where the one before ends, with the photo after that one in the
list that can be shown, and starts again at the top after the last. A turn once made stands, whatever
becomes of the list.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Collection
from typing import Final

from contracts.models import Layer, OutputBinding
from contracts.own_show import OWN_PREFIX, OwnPhoto, OwnQueue

OWN_RUN: Final = "own-show"
OWN_PRIORITY: Final = -(2**31)
"""Beneath every Run of Central's, whose ranks start at -1 (central/runtime.py DEFAULT_SCENE_RANK)."""


def is_own(assignment_id: str) -> bool:
    return assignment_id.startswith(OWN_PREFIX)


def next_photo(queue: OwnQueue, after: str | None, *, held: Collection[str], elsewhere: Collection[str]) -> OwnPhoto | None:
    """The first photo after the one whose variant key is `after` (None, or one listed no more: from the
    top) that is `held` (by variant key) and not up on another Frame (`elsewhere`, by asset). With every
    held one up elsewhere the Frame stays without; with `after` alone left, it stays up."""
    keys = [photo.variant.key for photo in queue.photos]
    begin = keys.index(after) + 1 if after in keys else 0
    return next((photo for photo in (*queue.photos[begin:], *queue.photos[:begin])
                 if photo.variant.key in held and photo.variant.asset_id not in elsewhere), None)


def next_turn(queue: OwnQueue, binding: OutputBinding, last: Layer | None, *, at: float,
              after: str | None, held: Collection[str], elsewhere: Collection[str]) -> Layer | None:
    """The turn after `last`; the first of an uncovering begins `at`, at full strength."""
    if last is not None and last.variant is not None:
        after = last.variant.key
    photo = next_photo(queue, after, held=held, elsewhere=elsewhere)
    if photo is None:
        return None
    turn = at if last is None else last.end
    begin = turn if last is None else turn - queue.lead
    canonical = json.dumps([queue.output_id, binding.generation, float(begin), photo.variant.key], separators=(",", ":"))
    return Layer(
        assignment_id=f"{OWN_PREFIX}{hashlib.sha256(canonical.encode()).hexdigest()[:32]}", run_id=OWN_RUN,
        output_id=queue.output_id, frame_id=binding.frame_id, binding_generation=binding.generation,
        start=begin, end=turn + queue.seconds, media_origin=begin, priority=OWN_PRIORITY,
        variant=photo.variant, crop=photo.crop, fade_in=0.0 if last is None else queue.lead, required=False)


def moved(layer: Layer, by: float) -> Layer:
    """`layer` as the clock it is written in moved by `by` seconds: what is on screen stays."""
    return layer.model_copy(update={"start": layer.start + by, "end": layer.end + by,
                                    "media_origin": layer.media_origin + by})


__all__ = ["OWN_PRIORITY", "OWN_RUN", "is_own", "moved", "next_photo", "next_turn"]
