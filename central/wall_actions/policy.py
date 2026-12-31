"""The wall actions' rules, each with one home (decision 0036, As built: slice 3). Pure.

- `asks` and `refusal`: what may be asked of a Frame now. Home's document lists `asks` for each Frame
  and every command refuses by `refusal`, so the console never draws an item Central would refuse.
- `pause_until`: the instant a pause ends on a Frame: its end, a person's Carry on, or a Show now
  started on that Frame after it (the person's newer choice), whichever is first. Power is not here:
  a display turned off by Night off keeps the pause, which still ends at its time.
- `successor_id`: the one identity rule of a withdrawn layer's replacement. A layer Central offered is
  never offered again with other content under its id (the Player refuses that, player/executor.py
  "secured assignment content is immutable"); a wall action withdraws it, and what replaces it carries
  the id `successor_id(withdrawn anchor, cause)`, the same at every pass.
- `cut_anchor`: which turn a cut at an instant replaces: the turn on screen when at least half of it is
  left, else the same Run's next turn on that Frame, so the photo after a Skip shows for at least half a
  turn and at most a turn and a half.
- `listed_by_hand`: which photos of a hand-placed Run Never show keeps out.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import get_args

from central.wall_actions.model import FrameNow, NeverListed, Pause, WallActionRefusal, WallAsk

_ASKS: tuple[WallAsk, ...] = tuple(sorted(get_args(WallAsk)))


def asks(now: FrameNow) -> tuple[WallAsk, ...]:
    """What may be asked of the Frame now, sorted: every `WallAsk` whose `refusal` is None."""
    return tuple(ask for ask in _ASKS if refusal(ask, now) is None)


def refusal(ask: WallAsk, now: FrameNow) -> WallActionRefusal | None:
    """Why `ask` is refused on the Frame now, else None. Carry on: `NOT_PAUSED` without a pause, else
    never refused (also while the display is off). Every other ask, in this order: no photo of
    Central's plan on screen (`CONTINUING` when the Player carries on past its plan, else
    `NOTHING_PLANNED`); `RESTING` while its display is meant to be off; then by ask: Skip and Previous:
    `PAUSED` while a pause holds the Frame, `SECURED` for a photo placed by hand, and Previous
    `NO_PREVIOUS` without `now.previous`; Pause: `PAUSED`; Never show: nothing more (a secured photo stays
    until its Run ends, a paused one ends its pause)."""
    if ask == "carry-on":
        return None if now.pause is not None else WallActionRefusal.NOT_PAUSED
    if now.photo is None:
        return WallActionRefusal.CONTINUING if now.continuing else WallActionRefusal.NOTHING_PLANNED
    if now.dark:
        return WallActionRefusal.RESTING
    if ask in ("skip", "previous"):
        if now.pause is not None:
            return WallActionRefusal.PAUSED
        if now.photo.secured:
            return WallActionRefusal.SECURED
        if ask == "previous" and now.previous is None:
            return WallActionRefusal.NO_PREVIOUS
        return None
    if ask == "pause":
        return WallActionRefusal.PAUSED if now.pause is not None else None
    return None


def pause_until(pause: Pause, frame_id: str, show_now_starts: Iterable[float]) -> float:
    """When `pause` ends on `frame_id`: the first of its `ends_at`, its `ended_at` (Carry on) and each
    instant in `show_now_starts` (the starts of the Show now Runs covering that Frame) after its
    `started_at`."""
    ends = [pause.ends_at, *(at for at in show_now_starts if at > pause.started_at)]
    if pause.ended_at is not None:
        ends.append(pause.ended_at)
    return min(ends)


def successor_id(anchor_id: str, cause: str) -> str:
    """The assignment id of what replaces a withdrawn layer: "assignment-" and 32 hex digits of the
    SHA-256 of the canonical JSON `[anchor_id, cause]` (`cause`: the skip's or pause's id, or a Never
    show entry's), the same form as central/planner.py `assignment_id`, so it is deterministic across
    passes and never equal to an Intent's own id."""
    identity = json.dumps([anchor_id, cause], separators=(",", ":"), allow_nan=False)
    return "assignment-" + hashlib.sha256(identity.encode()).hexdigest()[:32]


def listed_by_hand(asset_refs: Iterable[str], never: Mapping[str, NeverListed],
                   admitted_at: float | None) -> frozenset[str]:
    """The hand-placed photos of a Run admitted at `admitted_at` that Never show keeps out: those listed
    before it was admitted (a Run already playing keeps what a person placed)."""
    return frozenset(asset for asset in asset_refs if (entry := never.get(asset)) is not None
                     and admitted_at is not None and admitted_at > entry.listed_at)


def cut_anchor(turn_end: float, next_turn_end: float | None, at: float, cycle_seconds: float) -> float:
    """The end of the span a cut at `at` takes: `turn_end` when `turn_end - at` is at least half of
    `cycle_seconds` or there is no next turn of the same Run on the Frame, else `next_turn_end`."""
    if next_turn_end is None or turn_end - at >= cycle_seconds / 2:
        return turn_end
    return next_turn_end


__all__ = ["asks", "cut_anchor", "pause_until", "refusal", "successor_id"]
