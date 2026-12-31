"""The curve Photo Wall takes a display to follow until its greys are matched or measured: light =
drive ^ DISPLAY_GAMMA (decision 0048). A television's film mode follows a power curve; sRGB's lies up
to a fifth above it in the darks, so an sRGB-encoded picture is drawn too dark there. Stdlib only: the
Player encodes with it, Central fits a Display's correction to it. sRGB itself stays what pictures and
paper profiles are encoded in (contracts/colour.py)."""
from __future__ import annotations

from typing import Final

DISPLAY_GAMMA: Final = 2.2


def display_encoded(linear: float) -> float:
    """The drive (0..1) for a share of the display's white (clamped to 0..1)."""
    return min(1.0, max(0.0, linear)) ** (1 / DISPLAY_GAMMA)


def display_decoded(drive: float) -> float:
    """The share of the display's white a drive (clamped to 0..1) is taken to show."""
    return min(1.0, max(0.0, drive)) ** DISPLAY_GAMMA


__all__ = ["DISPLAY_GAMMA", "display_decoded", "display_encoded"]
