"""Why the Player draws nothing on a Frame something is wanted on, and since when, as it states it
(contracts/node_state.py `FrameNotDrawn`, and on its probe channel for the card; decision 0038, step 5).

Pure. The Player's executor gathers the facts (player/executor.py `frames_not_drawn`); `frame_black` is
the one rule that reads them, `OverdueReasons` the one that says when a reason is stated. Nothing is
stated of a Frame that shows something, whose Output draws its own pattern, where a black layer is in
force, or of which nothing was wanted; but a Player whose renderer could not be made (player/renderer_root.py `UnavailableRenderer`) draws nothing
at all, so every Frame of it says so, whatever was wanted. A Frame whose screen is not connected is
never that: its Player has a renderer and draws once the screen appears.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from contracts.layers import PlayerReason
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS


@dataclass(frozen=True, slots=True)
class DueLayer:
    """A layer due on the Frame now, as far as the Player has got with it."""

    presentation: Literal["media", "black"]
    order: tuple                # contracts/models.py `stack_order`
    secured: bool
    prepared: bool
    granted: bool
    failure: str | None


def frame_black(*, showing: bool, own_drawing: bool, renderer_ok: bool, has_plan: bool, clock_ok: bool,
                due: Sequence[DueLayer], unfilled: bool) -> PlayerReason | None:
    """Why this Frame is black, or None when it is not, or is black on purpose. No renderer
    (`renderer_ok` false: it can draw nothing) decides first; then the topmost due layer; with none
    due, an unfilled span says a photo was wanted and none placed."""
    if showing or own_drawing:
        return None
    if not renderer_ok:
        return PlayerReason.PLAYER_CANNOT_DRAW
    if not has_plan:
        return PlayerReason.NO_PLAN
    if not due:
        return PlayerReason.NO_PHOTO_FOR_IT if unfilled else None
    top = max(due, key=lambda layer: layer.order)
    if top.presentation == "black":
        return None
    if not clock_ok:
        return PlayerReason.NO_TIME
    if top.failure in ("download", "integrity") or not top.secured:
        return PlayerReason.PHOTO_NOT_ARRIVED
    if top.failure in ("decode", "capacity") or not top.prepared:
        return PlayerReason.PHOTO_CANNOT_BE_DRAWN
    return PlayerReason.WAITING_TO_START if not top.granted else PlayerReason.PHOTO_CANNOT_BE_DRAWN


@dataclass(frozen=True, slots=True)
class OverdueReason:
    reason: PlayerReason
    since_ms: int                # the Player's running clock


class OverdueReasons:
    """Each Output's reason, stated once nothing has been drawn there for FIRST_PHOTO_WINDOW_MS
    (contracts/node_faults.py), so a healthy start states none. Opens at the first sight of a reason; a
    changed reason keeps its time; a drawn Output forgets it. No clock of its own: the caller passes one."""

    def __init__(self) -> None:
        self._since: dict[str, int] = {}

    def observe(self, reasons: Mapping[str, PlayerReason], now_ms: int) -> Mapping[str, OverdueReason]:
        """Every Output's reason now (an Output absent is drawn, or dark on purpose), and those overdue."""
        self._since = {output: self._since.get(output, now_ms) for output in reasons}
        return {output: OverdueReason(reason, self._since[output]) for output, reason in reasons.items()
                if now_ms - self._since[output] >= FIRST_PHOTO_WINDOW_MS}


__all__ = ["DueLayer", "OverdueReason", "OverdueReasons", "frame_black"]
