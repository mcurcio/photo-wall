"""A display's greys as two numbers (decision 0048 §2). Pure.

light(d) = ((d + lift) / (1 + lift)) ^ power, its value at 0 taken off and full kept at 1 (BT.1886's
form; lift 0 is a plain power). `fitted` finds them from squares matched to fine patterns whose light
is known; `correction_for` bends Photo Wall's output so that it lands on the display curve the Player
starts from (contracts/display_curve.py). A display already within a code and a half of it needs
nothing: "a high quality display hopefully doesnt need any software calibrations" (owner, 2026-12-16).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from contracts.display_correction import (
    IDENTITY_CORRECTION,
    IDENTITY_MATRIX,
    TONE_KNOTS,
    TONE_MAX,
    DisplayCorrection,
)
from contracts.display_curve import DISPLAY_GAMMA, display_decoded

POWER_MIN: Final = 1.4
POWER_MAX: Final = 3.2
LIFT_MAX: Final = 0.2
NOTHING_NEEDED: Final = 1.5 / 255          # a code and a half, in the drive: no correction
_ROUNDS: Final = 6
_GRID: Final = 12


@dataclass(frozen=True)
class GreyCurve:
    power: float = DISPLAY_GAMMA
    lift: float = 0.0

    def _raw(self, drive: float) -> float:
        return ((min(1.0, max(0.0, drive)) + self.lift) / (1 + self.lift)) ** self.power

    def light(self, drive: float) -> float:
        """The share of the display's white (less its black) at `drive` (0..1)."""
        floor = self._raw(0.0)
        return (self._raw(drive) - floor) / (1 - floor)

    def drive(self, light: float) -> float:
        """The drive that gives `light` (clamped to 0..1)."""
        floor = self._raw(0.0)
        raw = min(1.0, max(0.0, light)) * (1 - floor) + floor
        return min(1.0, max(0.0, raw ** (1 / self.power) * (1 + self.lift) - self.lift))


STARTING: Final = GreyCurve()


def fitted(points: Sequence[tuple[float, float]]) -> GreyCurve:
    """The curve through (drive, light) `points`: least squares on the light's logarithm, over a grid
    narrowed _ROUNDS times. One point fits the power alone. STARTING with none."""
    known = [(drive, light) for drive, light in points if 0 < drive < 1 and 0 < light < 1]
    if not known:
        return STARTING
    top_lift = LIFT_MAX if len(known) > 1 else 0.0

    def off(curve: GreyCurve) -> float:
        return sum((math.log(max(curve.light(drive), 1e-9)) - math.log(light)) ** 2 for drive, light in known)

    p0, p1, l0, l1 = POWER_MIN, POWER_MAX, 0.0, top_lift
    best = STARTING
    for _ in range(_ROUNDS):
        powers = [p0 + (p1 - p0) * i / _GRID for i in range(_GRID + 1)]
        lifts = [l0 + (l1 - l0) * i / _GRID for i in range(_GRID + 1)] if top_lift else [0.0]
        best = min((GreyCurve(power, lift) for power in powers for lift in lifts), key=off)
        width, height = (p1 - p0) / 4, (l1 - l0) / 4
        p0, p1 = max(POWER_MIN, best.power - width), min(POWER_MAX, best.power + width)
        l0, l1 = max(0.0, best.lift - height), min(top_lift, best.lift + height)
    return best


def correction_for(curve: GreyCurve) -> DisplayCorrection:
    """The tone curves that put `curve` on the Player's display curve: knot k is the drive that gives
    the light k is meant to. IDENTITY_CORRECTION when none moves by more than NOTHING_NEEDED."""
    steps = [k / (TONE_KNOTS - 1) for k in range(TONE_KNOTS)]
    drives = [curve.drive(display_decoded(step)) for step in steps]
    if max(abs(drive - step) for drive, step in zip(drives, steps, strict=True)) <= NOTHING_NEEDED:
        return IDENTITY_CORRECTION
    knots = [round(drive * TONE_MAX) for drive in drives]
    knots[0], knots[-1] = 0, TONE_MAX
    return DisplayCorrection(tone=(tuple(knots),) * 3, matrix=IDENTITY_MATRIX)


__all__ = ["NOTHING_NEEDED", "STARTING", "GreyCurve", "correction_for", "fitted"]
