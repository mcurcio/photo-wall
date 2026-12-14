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
from typing import Final, Literal

from contracts.layers import PlayerReason
from contracts.node_faults import FIRST_PHOTO_WINDOW_MS

# A photo both prepared and allowed to start is drawn long before this; one that is not cannot be drawn.
DRAWN_WITHIN_SECONDS: Final = 5.0


@dataclass(frozen=True, slots=True)
class DueLayer:
    """A layer due on the Frame now, as far as the Player has got with it. `startable_s`: how long it has
    been both prepared and allowed to start (None: not yet)."""

    presentation: Literal["media", "black"]
    order: tuple                # contracts/models.py `stack_order`
    secured: bool
    prepared: bool
    startable_s: float | None
    failure: str | None


def frame_black(*, showing: bool, own_drawing: bool, renderer_ok: bool, has_plan: bool, clock_ok: bool,
                due: Sequence[DueLayer], unfilled: bool, on_its_way: bool) -> PlayerReason | None:
    """Why this Frame is black, or None when it is not, or is black on purpose. No renderer
    (`renderer_ok` false: it can draw nothing) decides first; then the topmost due layer; with none
    due, an unfilled span says a photo was wanted and none can be placed (`unfilled`), or that Central
    is still preparing the photo it will place (`on_its_way`: the photo has not arrived, as one of its
    own not prepared yet). "Cannot be drawn" is a failure only:
    the renderer refused the photo, or it could be drawn and was not for DRAWN_WITHIN_SECONDS. One
    still being made ready has not arrived: the reason it had the moment before, so its time stands."""
    if showing or own_drawing:
        return None
    if not renderer_ok:
        return PlayerReason.PLAYER_CANNOT_DRAW
    if not has_plan:
        return PlayerReason.NO_PLAN
    if not due:
        if unfilled:
            return PlayerReason.NO_PHOTO_FOR_IT
        return PlayerReason.PHOTO_NOT_ARRIVED if on_its_way else None
    top = max(due, key=lambda layer: layer.order)
    if top.presentation == "black":
        return None
    if not clock_ok:
        return PlayerReason.NO_TIME
    if top.failure in ("download", "integrity") or not top.secured:
        return PlayerReason.PHOTO_NOT_ARRIVED
    if top.failure in ("decode", "capacity"):
        return PlayerReason.PHOTO_CANNOT_BE_DRAWN
    if not top.prepared:
        return PlayerReason.PHOTO_NOT_ARRIVED
    if top.startable_s is None or top.startable_s <= DRAWN_WITHIN_SECONDS:
        return PlayerReason.WAITING_TO_START
    return PlayerReason.PHOTO_CANNOT_BE_DRAWN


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


__all__ = ["DRAWN_WITHIN_SECONDS", "DueLayer", "OverdueReason", "OverdueReasons", "frame_black"]
