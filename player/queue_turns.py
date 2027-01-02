"""A Frame's queue as layers (decisions 0063 and 0067): which item comes next, and when. Pure: no renderer, clock
or file. What is in the queue is Content's to say (contracts/node_queue.py); when it shows is the Player's.

The queue is the bottom of its Frame's stack and plays by decision 0058's rule (player/stack.py). It has no
timetable: each turn begins where the one before ends, with the first item that had no turn yet, so one put first is
next whatever was made ready before; with none left it goes round, so a Player whose Content is silent shows what
it has. A picture on
screen is never swapped, only ended early, with the usual fade, when its item is listed no more (it was skipped,
or another queue took the Frame) or its turn is now shorter.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable
from typing import Final

from contracts.models import Layer, OutputBinding
from contracts.node_queue import FrameQueue, ReadyItem, item_of, turn_id

OWN_RUN: Final = "own-show"
OWN_PRIORITY: Final = -(2**31)
"""Beneath every Run of Central's, whose ranks start at -1 (central/runtime.py DEFAULT_SCENE_RANK)."""


def is_own(assignment_id: str) -> bool:
    return item_of(assignment_id) is not None


def next_item(queue: FrameQueue, after: str | None, *, given: Collection[str], held: Collection[str],
              elsewhere: Collection[str]) -> ReadyItem | None:
    """The first item whose file is `held` (by variant key) and that had no turn yet (`given`, by item); with none
    left, the next one round from `after` (None: from the top). `after` listed no more means another queue is on
    top, which goes on from what it was showing. One whose photo is up on
    another Frame (`elsewhere`, by asset) waits while there is any other: twice on the wall is better than dark."""
    items = queue.listed()
    begin = next((place for place, item in enumerate(items, 1) if item.id == after), 0)
    resumed = () if begin or queue.up is None else items[:1]
    order = [item for item in (*resumed, *(item for item in items if item.id not in given), *items[begin:], *items[:begin])
             if item.variant.key in held]
    return next((item for item in order if item.variant.asset_id not in elsewhere), order[0] if order else None)


def next_turn(queue: FrameQueue, binding: OutputBinding, last: Layer | None, *, at: float,
              after: str | None, given: Collection[str], held: Collection[str], elsewhere: Collection[str]) -> Layer | None:
    """The turn after `last`; the first of an uncovering begins `at`, at full strength, and goes round from `after`."""
    item = next_item(queue, after if last is None else item_of(last.assignment_id), given=given, held=held, elsewhere=elsewhere)
    if item is None:
        return None
    turn = at if last is None else last.end
    begin = turn if last is None else turn - queue.lead
    canonical = json.dumps([queue.output_id, binding.generation, float(begin)], separators=(",", ":"))
    return Layer(
        assignment_id=turn_id(item.id, hashlib.sha256(canonical.encode()).hexdigest()[:24]), run_id=OWN_RUN,
        output_id=queue.output_id, frame_id=binding.frame_id, binding_generation=binding.generation,
        start=begin, end=item.ends(begin, turn - begin), media_origin=begin, priority=OWN_PRIORITY,
        variant=item.variant, crop=item.crop, fade_in=0.0 if last is None else queue.lead, required=False,
        ends_early="hold_last" if (length := item.variant.duration) is None or item.seconds <= length + 1e-3 else "loop")


def standing(turns: Iterable[Layer], queue: FrameQueue | None, *, refused: Collection[str], held: Collection[str], first: float,
             now: float, settle: float) -> tuple[Layer, ...]:
    """The turns made for one Frame that still stand by its `queue` (None: it has none), in order. One on
    screen whose item is listed no more, or whose length is now shorter, ends early, `settle` seconds from
    now at the soonest, which the next one's preparing and fade take (`hastened` brings that forward). One not
    begun has the length its item has now, and goes when that is listed no more or shows another crop, and so
    does every one after it, or after one that ends early; so does one whose photo cannot be drawn (`refused`, by variant key), begun or not. `first`:
    when the first one could begin. While not one file of the queue is `held` (by variant key), what is on screen stays:
    an older picture is better than dark."""
    waits = queue is not None and not any(item.variant.key in held for item in queue.listed())
    listed = {item.id: item for item in queue.listed()} if queue is not None else {}
    kept: list[Layer] = []
    for turn in sorted(turns, key=lambda each: each.start):
        item = listed.get(item_of(turn.assignment_id) or "")
        follows = (abs(turn.start + turn.fade_in - kept[-1].end) < 1e-3 if kept else turn.start <= max(now, first) + 1e-3)
        if (turn.variant is not None and turn.variant.key in refused) or (
                turn.start > now and not (follows and item is not None and item.crop == turn.crop)):
            break
        whole = now if item is None else item.ends(turn.start, turn.fade_in)
        if item is None and waits:
            end = turn.end if turn.end > now + settle else now + 2 * settle
        else:
            end = whole if turn.start > now else min(turn.end, max(whole, now + settle))
        kept.append(turn if end == turn.end else turn.model_copy(update={"end": end}))
    return tuple(kept)


def hastened(turns: tuple[Layer, ...], queue: FrameQueue, *, prepared: Collection[str], now: float) -> tuple[Layer, ...]:
    """A Skip, or another queue on top, is seen at once: with the picture on screen listed no more and the next one
    `prepared` (by assignment), the next begins now, and what follows it comes as much sooner."""
    leaving = next((place for place, turn in enumerate(turns) if turn.start <= now < turn.end), None)
    if leaving is None or leaving + 1 == len(turns) or any(
            item.id == item_of(turns[leaving].assignment_id) for item in queue.listed()):
        return turns
    following = turns[leaving + 1]
    if following.assignment_id not in prepared or following.start <= now:
        return turns
    sooner = tuple(moved(turn, now - following.start) for turn in turns[leaving + 1:])
    ends = turns[leaving].model_copy(update={"end": sooner[0].start + sooner[0].fade_in})
    return (*turns[:leaving], ends, *sooner) if ends.end > ends.start else turns


def moved(layer: Layer, by: float) -> Layer:
    """`layer` as the clock it is written in moved by `by` seconds: what is on screen stays."""
    return layer.model_copy(update={"start": layer.start + by, "end": layer.end + by,
                                    "media_origin": layer.media_origin + by})


__all__ = ["OWN_PRIORITY", "OWN_RUN", "hastened", "is_own", "moved", "next_item", "next_turn", "standing"]
