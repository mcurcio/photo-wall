"""What a video does to its Scene's turns on one Frame (decision 0043). The Runtime lays out equal
turns, not knowing what each shows; a video plays to its end instead, so on its Frame it sets aside
the turns it runs into, and the picture after it ends where the Frame rejoins them.

Rules this module owns (one home each):
- **Rejoining** (`turn_after`): the picture after a video ending inside a turn lasts to that turn's
  end when at least half a turn is left, else to the next one's: Skip's rule
  (central/wall_actions/policy.py `cut_anchor`).
- **Its name** (`after_video_id`): worked out from the video's assignment id and its own end, so an
  offered picture is found again from its video at every pass, whatever turns are left, and one with
  another end has another name (a Player refuses new content under an id it holds).

How long a video lasts is contracts/models.py `video_seconds`. Pure.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from central.wall_actions.policy import cut_anchor

AFTER_VIDEO: Final = "after-video-"
JOIN: Final = 1e-3
"""Seconds: turns this close touch."""
SHORTEST: Final = 1.0
"""Seconds: a last turn with less than this left after a video gets no picture of its own."""


@dataclass(frozen=True, slots=True)
class Turn:
    """One turn [start, end) of a Run on a Frame, its photo's lead not counted."""

    turn_id: str
    start: float
    end: float


@dataclass(frozen=True, slots=True)
class After:
    """The turn after a video: from the video's end to `end`, which is `rejoins`' end."""

    end: float
    rejoins: Turn


def after_video_id(video_id: str, end: float, cause: str = "") -> str:
    """The assignment id of the picture after the video `video_id`, lasting to `end`. With `cause` (a
    Never show entry), `video_id` is the picture's own id and the answer its replacement's."""
    canonical = json.dumps([video_id, end, cause], separators=(",", ":"), allow_nan=False)
    return AFTER_VIDEO + hashlib.sha256(canonical.encode()).hexdigest()[:32]


def turn_after(ends_at: float, turns: Sequence[Turn], seconds: float) -> After | None:
    """What follows a video ending at `ends_at`, `turns` being the Run's on that Frame in order and
    `seconds` its Scene's per photo. None: the video ends as a turn does, or no turn is left."""
    for index, turn in enumerate(turns):
        if not turn.start - JOIN <= ends_at < turn.end - JOIN:
            continue
        if ends_at <= turn.start + JOIN:
            return None                     # it ends as the turn before does
        following = turns[index + 1] if index + 1 < len(turns) else None
        if following is not None and following.start > turn.end + JOIN:
            following = None
        end = cut_anchor(turn.end, None if following is None else following.end, ends_at, seconds)
        if end - ends_at < SHORTEST:
            return None
        return After(end=end, rejoins=turn if end == turn.end else following)
    return None


__all__ = ["AFTER_VIDEO", "JOIN", "After", "Turn", "after_video_id", "turn_after"]
