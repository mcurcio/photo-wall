"""Daylight at a Frame from what a person matched by day (decision 0048 §6). Pure.

With no light sensor, evenings come first (owner, 2026-12-31): by day the picture leans dull, and only a
card match by day raises it. Three cases, the first that fits:

- **Matched today** (the sun has not set since): that match, moved with the clear sky's light as the sun
  moves. Nothing is taken off: it was seen. A match under a low sun says little of noon, so it is not
  raised by what the sky gains below LOW_SUN.
- **Matched before**: 0041's virtual sun over every match, shrunk toward the typical sky.
- **Never matched**: half of a typical window's share of the clear sky, so it starts dull.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Final

from central.display_setup.daylight import clear_sky_lux, estimate, learned, shrunk
from central.display_setup.meter_colour import card_lux
from central.display_setup.model import DaylightSample
from central.frame_setup.work_out import DaylightSeen

TYPICAL_WINDOW: Final = 0.01            # the clear sky's light a card well inside a room gets, a share
LEANS_DULL: Final = 0.5
LOW_SUN: Final = 10.0                   # degrees
LUX_A_UNIT: Final = card_lux((0.0, 1.0, 0.0))    # a sample's Y as light on the card
STEP_SECONDS: Final = 900.0             # how finely the sun is followed back to a match
LOOK_BACK_SECONDS: Final = 24 * 3600.0

Sun = Callable[[float], tuple[float, float]]    # (height, compass direction) at an instant


def daylight_now(seen: Sequence[DaylightSeen], measured: Sequence[DaylightSample], sun: Sun, now: float) -> float:
    """The lux to state for daylight on the Frame's first card at `now`. `measured`: a metered setup's
    samples of the same Frame, which join the virtual sun."""
    height, direction = sun(now)
    sky = clear_sky_lux(height)
    if sky <= 0:
        return 0.0
    placed = [(one, one.sun) for one in seen if one.sun is not None]
    newest = max(placed, key=lambda one: one[0].at, default=None)
    if newest is not None and _same_day(newest[0].at, sun, now):
        then, floor = max(1.0, clear_sky_lux(newest[1][0])), clear_sky_lux(LOW_SUN)
        return newest[0].lux * (max(sky, floor) / max(then, floor) if sky > then else sky / then)
    samples = [*measured, *(DaylightSample(at=one.at, elevation=at[0], azimuth=at[1], cloud=None,
                                           card=(0.0, one.lux / LUX_A_UNIT, 0.0)) for one, at in placed)]
    known = shrunk(estimate(learned(samples), height, direction, None)) if samples else None
    return LEANS_DULL * TYPICAL_WINDOW * sky if known is None else known


def _same_day(at: float, sun: Sun, now: float) -> bool:
    """The sun stayed up from `at` to `now`."""
    if not 0 <= now - at <= LOOK_BACK_SECONDS:
        return False
    steps = int((now - at) // STEP_SECONDS)
    return all(sun(at + step * STEP_SECONDS)[0] > 0 for step in range(1, steps + 1))


__all__ = ["LEANS_DULL", "TYPICAL_WINDOW", "daylight_now"]
