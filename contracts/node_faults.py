"""The node fault catalogue: every fault code a Node's card can name, and its one line for the house.

Stdlib and contracts only, pure data. A fault code is data here: adding one is one change to this
module. When a fault is said is not here: contracts/fault_order.py chooses the one to name from what
each layer states, and how long a Frame may go without its first photo is `FIRST_PHOTO_WINDOW_MS`.
Nothing kills or restarts a Player that stops answering or exits (issue #125).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from contracts.layers import PlayerReason

MAX_HOUSEHOLD_LINE = 96  # one overlay card line (Display's bound)
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
# How long a Frame may go without its first photo before the wall says so: a healthy cold start
# draws within it, untinted.
FIRST_PHOTO_WINDOW_MS: Final = 120000
# Why a Frame something is wanted on is not drawn, in the words the Player states (contracts/layers.py
# `PlayerReason`): its catalogue code (the card's second line and Central's Details) and its card line.
_PLAYER_REASONS: Final[Mapping[PlayerReason, tuple[str, str]]] = MappingProxyType({
    PlayerReason.NO_PLAN: ("frame_no_plan", "Photos paused — no plan from Central"),
    PlayerReason.NO_TIME: ("frame_no_time", "Photos paused — no time from Central"),
    PlayerReason.PHOTO_NOT_ARRIVED: ("frame_no_photo", "Photos paused — the photo has not arrived"),
    PlayerReason.PHOTO_CANNOT_BE_DRAWN: ("frame_cannot_draw", "Photos paused — the photo could not be drawn"),
    PlayerReason.WAITING_TO_START: ("frame_not_started", "Photos paused — waiting for Central to start it"),
    PlayerReason.NO_PHOTO_FOR_IT: ("frame_no_content", "Photos paused — no photo for this Frame"),
    PlayerReason.PLAYER_CANNOT_DRAW: ("frame_no_renderer", "Photos paused — the player could not start drawing"),
})
PLAYER_REASON_CODES: Final[Mapping[PlayerReason, str]] = MappingProxyType(
    {reason: code for reason, (code, _) in _PLAYER_REASONS.items()})


@dataclass(frozen=True, slots=True)
class Fault:
    code: str
    display_affecting: bool  # raised -> the wall shows the tint and the household line
    household_line: str

    def __post_init__(self) -> None:
        if not (isinstance(self.code, str) and _CODE.fullmatch(self.code)
                and type(self.display_affecting) is bool
                and isinstance(self.household_line, str)
                and 0 < len(self.household_line) <= MAX_HOUSEHOLD_LINE):
            raise ValueError("fault_catalogue_row")


def _catalogue(*rows: Fault) -> Mapping[str, Fault]:
    faults = {row.code: row for row in rows}
    if len(faults) != len(rows):
        raise ValueError("fault_catalogue_duplicate")
    return MappingProxyType(faults)


FAULTS: Mapping[str, Fault] = _catalogue(
    # The Player is stated Not responding: pinned to its run, whatever it answers later.
    Fault("app_unresponsive", True, "Photos paused — the player stopped responding"),
    # The Player's note no_graphics_processor. Degraded, not a fault: content still shows (0015), so
    # no tint.
    Fault("software_renderer", False, "Photos are drawn without the graphics processor"),
    # The Player is stated Stopped: its run ended, or could not start. Display's purposeful Weston
    # restart (a signal range change) is never stated so.
    Fault("app_absent", True, "Photos paused — the player stopped"),
    # The Player's note low_on_open_files: degraded, content still shows, so no tint.
    Fault("app_resource_exhausted", False, "The player is running out of open files"),
    # Issue #123: an Output that is on (not Night off or Resting) with no picture on it, and nothing on
    # the Node saying why.
    Fault("nothing_to_show", True, "Nothing to show on this Frame"),
    # The same, with its cause known from Display's own handoff (appliance/display_host/handoff.py
    # `not_handed_off`): the Output is handed to no run because Display holds no current one...
    Fault("screen_not_told", True, "Photos paused — the screen software has not heard from the player"),
    # ...or because its Output document binds no Frame.
    Fault("no_frame_placed", True, "No Frame is placed on this screen"),
    # The Player's note out_of_open_files (issue #123): the run can open no photo, so it tints.
    Fault("app_descriptor_limit", True, "Photos paused — the player ran out of open files"),
    # A Frame not drawn while something is wanted on it, as its Player states it (player/frame_black.py).
    *(Fault(code, True, line) for code, line in _PLAYER_REASONS.values()),
)


def catalogue_digest() -> str:
    """sha256 of the catalogue's canonical JSON (rows by code): names the catalogue a Node's card
    reads, so the overlay's `status` answer tells two releases' apart (appliance/health/runner.py)."""
    rows = [
        {"code": fault.code, "display_affecting": fault.display_affecting,
         "household_line": fault.household_line}
        for fault in sorted(FAULTS.values(), key=lambda fault: fault.code)
    ]
    canonical = json.dumps(rows, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


__all__ = ["FAULTS", "FIRST_PHOTO_WINDOW_MS", "MAX_HOUSEHOLD_LINE", "PLAYER_REASON_CODES",
           "Fault", "catalogue_digest"]
