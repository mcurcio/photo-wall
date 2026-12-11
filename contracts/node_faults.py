"""The node fault catalogue: every fault code a node can raise, and how it is judged and worded.

Stdlib and contracts only, pure data. On the node only the health judge reads it (Display never does: an
import-linter contract forbids it); Central will serve it to the console (M4). A fault code is
data here: adding one is one change to this module, deployed Central-first, and the judge
refuses a code that is not in it. The probe constants T, k and S belong to App lifecycle
(`appliance.kernel.probe_timing`) and D to Display; a row owns only its own raise window and clear
hold. The Player's rows have neither: the program that starts it judges its state and notes, their
times included (`appliance.apps.player_state`, decision 0038), and a row is its card while it says so.
Nothing kills or restarts a Player that stops answering or exits (issue #125), so there is no K.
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
from contracts.node_app_link import FrameBlackCause

MAX_HOUSEHOLD_LINE = 96  # one overlay card line (Display's bound)
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")
# How long a Frame may go without its first photo before the wall says so: a healthy cold start
# draws within it, untinted.
FIRST_PHOTO_WINDOW_MS: Final = 120000
# The card line of each cause a Player can state (player/frame_black.py), and its catalogue code:
# one row per cause, built here, so a cause without a line fails at import.
_FRAME_BLACK_LINES: Final[Mapping[FrameBlackCause, str]] = MappingProxyType({
    FrameBlackCause.NO_PLAN: "Photos paused — no plan from Central",
    FrameBlackCause.NO_TIME: "Photos paused — no time from Central",
    FrameBlackCause.NO_PHOTO: "Photos paused — the photo has not arrived",
    FrameBlackCause.CANNOT_DRAW: "Photos paused — the photo could not be drawn",
    FrameBlackCause.NOT_STARTED: "Photos paused — waiting for Central to start it",
    FrameBlackCause.NO_CONTENT: "Photos paused — no photo for this Frame",
    FrameBlackCause.NO_RENDERER: "Photos paused — the player could not start drawing",
})
FRAME_BLACK_CODES: Final[Mapping[FrameBlackCause, str]] = MappingProxyType(
    {cause: f"frame_{cause.value}" for cause in FrameBlackCause})
# The same rows under the words the Player states (contracts/layers.py `PlayerReason`, decision 0038
# step 5). The codes are the card's second line and Central's Details, so they stay as they are.
PLAYER_REASON_CODES: Final[Mapping[PlayerReason, str]] = MappingProxyType({
    PlayerReason.NO_PLAN: "frame_no_plan",
    PlayerReason.NO_TIME: "frame_no_time",
    PlayerReason.PHOTO_NOT_ARRIVED: "frame_no_photo",
    PlayerReason.PHOTO_CANNOT_BE_DRAWN: "frame_cannot_draw",
    PlayerReason.WAITING_TO_START: "frame_not_started",
    PlayerReason.NO_PHOTO_FOR_IT: "frame_no_content",
    PlayerReason.PLAYER_CANNOT_DRAW: "frame_no_renderer",
})


def _duration(value: object) -> bool:
    return type(value) is int and value >= 0


@dataclass(frozen=True, slots=True)
class Fault:
    code: str
    display_affecting: bool  # raised -> the wall shows the tint and the household line
    household_line: str
    raise_window_ms: int  # continuous evidence before a pending condition is raised
    clear_hold_ms: int  # continuous recovery before a raised condition clears

    def __post_init__(self) -> None:
        if not (isinstance(self.code, str) and _CODE.fullmatch(self.code)
                and type(self.display_affecting) is bool
                and isinstance(self.household_line, str)
                and 0 < len(self.household_line) <= MAX_HOUSEHOLD_LINE
                and _duration(self.raise_window_ms) and _duration(self.clear_hold_ms)):
            raise ValueError("fault_catalogue_row")


def _catalogue(*rows: Fault) -> Mapping[str, Fault]:
    faults = {row.code: row for row in rows}
    if len(faults) != len(rows):
        raise ValueError("fault_catalogue_duplicate")
    return MappingProxyType(faults)


FAULTS: Mapping[str, Fault] = _catalogue(
    # The Player is stated Not responding: pinned to its run, whatever it answers later.
    Fault("app_unresponsive", True, "Photos paused — the player stopped responding",
          raise_window_ms=0, clear_hold_ms=0),
    # The Player's note no_graphics_processor. Degraded, not a fault: content still shows (0015), so
    # no tint.
    Fault("software_renderer", False, "Photos are drawn without the graphics processor",
          raise_window_ms=0, clear_hold_ms=0),
    # The Player is stated Stopped: its run ended, or could not start. Display's purposeful Weston
    # restart (a signal range change) is never stated so.
    Fault("app_absent", True, "Photos paused — the player stopped",
          raise_window_ms=0, clear_hold_ms=0),
    # The Player's note low_on_open_files: degraded, content still shows, so no tint.
    Fault("app_resource_exhausted", False, "The player is running out of open files",
          raise_window_ms=0, clear_hold_ms=0),
    # Issue #123: per Output. Opened while the Output is on (not Night off or Resting) and no run
    # holds it (no picture plane the compositor sees, no pattern or trial of Display's own); its
    # outcome window lets a healthy run find its first photo untinted (a placeholder of r2's). It
    # clears at once when the Output is held again, powered off or gone.
    Fault("nothing_to_show", True, "Nothing to show on this Frame",
          raise_window_ms=FIRST_PHOTO_WINDOW_MS, clear_hold_ms=0),
    # The same per-Output condition as nothing_to_show, with its cause known from Display's own
    # handoff (appliance/display_host/handoff.py `not_handed_off`): the Output is handed to no run
    # because Display holds no current run (the app broker could not tell it, or told it none)...
    Fault("screen_not_told", True, "Photos paused — the screen software has not heard from the player",
          raise_window_ms=FIRST_PHOTO_WINDOW_MS, clear_hold_ms=0),
    # ...or because its Output document binds no Frame. Same window and clears as nothing_to_show:
    # a cold start learns both within it, untinted.
    Fault("no_frame_placed", True, "No Frame is placed on this screen",
          raise_window_ms=FIRST_PHOTO_WINDOW_MS, clear_hold_ms=0),
    # The Player's note out_of_open_files (issue #123): the run can open no photo, so it tints.
    Fault("app_descriptor_limit", True, "Photos paused — the player ran out of open files",
          raise_window_ms=0, clear_hold_ms=0),
    # A Frame black while content is wanted, as its Player states it (player/frame_black.py): per
    # Output, and an Output the next report no longer names clears at once.
    *(Fault(code, True, _FRAME_BLACK_LINES[cause],
            raise_window_ms=FIRST_PHOTO_WINDOW_MS, clear_hold_ms=0)
      for cause, code in FRAME_BLACK_CODES.items()),
)


def catalogue_digest() -> str:
    """sha256 of the catalogue's canonical JSON (rows by code): names the catalogue a node judged
    with, so a reader can tell two releases' catalogues apart without comparing rows."""
    rows = [
        {"code": fault.code, "display_affecting": fault.display_affecting,
         "household_line": fault.household_line, "raise_window_ms": fault.raise_window_ms,
         "clear_hold_ms": fault.clear_hold_ms}
        for fault in sorted(FAULTS.values(), key=lambda fault: fault.code)
    ]
    canonical = json.dumps(rows, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


__all__ = ["FAULTS", "FIRST_PHOTO_WINDOW_MS", "FRAME_BLACK_CODES", "MAX_HOUSEHOLD_LINE", "PLAYER_REASON_CODES",
           "Fault", "catalogue_digest"]
