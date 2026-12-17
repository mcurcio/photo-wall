"""Whether the room and the display hold still enough to measure (decision 0041 §5, step 1). Pure.

The run reads the screen showing white and the grey card STEADY_READINGS times over
STEADY_SECONDS. The display is steady when its white moves by less than SCREEN_STEADY (a panel
still warming up, or a dynamic backlight, moves more); the room when the card's light moves by
less than ROOM_STEADY (a cloud passing, someone walking by). A display that is not steady fails the
run's step (its numbers would not hold); a room that is not steady is waited for, up to the run's
patience, because the off-on-off brackets cancel slow daylight anyway.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

STEADY_READINGS: Final = 5
STEADY_SECONDS: Final = 20.0
SCREEN_STEADY: Final = 0.005      # the screen's white within 0.5 % (relative spread)
ROOM_STEADY: Final = 0.02         # the card within 2 %


@dataclass(frozen=True)
class Steadiness:
    screen_spread: float          # the white's largest deviation from its mean, as a share of it
    room_spread: float
    screen_steady: bool
    room_steady: bool


def spread(values: Sequence[float]) -> float:
    """The largest deviation from the mean as a share of the mean (inf for a mean of 0 or less,
    or no values)."""
    if not values:
        return math.inf
    mean = sum(values) / len(values)
    if mean <= 0:
        return math.inf
    return max(abs(v - mean) for v in values) / mean


def steadiness(screen_white: Sequence[float], card: Sequence[float]) -> Steadiness:
    """The judgement over the readings' screen white luminances and card luminances (module rule)."""
    s, r = spread(screen_white), spread(card)
    return Steadiness(s, r, s < SCREEN_STEADY, r < ROOM_STEADY)
