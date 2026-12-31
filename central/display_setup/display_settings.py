"""Which value of the display's own settings to keep (decision 0041 §5: the display first). Pure.

Every rule here judges measurements the run took; none drives anything.

- **Signal range** (`signal_range_verdict`): the run sends raw 0 and raw LIMITED_BLACK (16, a limited
  range's black) as patches. A display that shows 16 above 0 by more than its noise honours the full
  range (keep FULL); one that shows them the same crushes the bottom, so the Pi should send LIMITED.
- **Contrast** (`contrast_ok`): at a candidate, raw 245 and 255 in each channel must stay apart by at
  least CLIP_SHARE of what the display's curve predicts between them; the run keeps the highest that does (a
  bisection over the display's range: contrast past a display's clip point only clips more).
- **Brightness** (`brightness_choice`): the run measures white and black at each candidate. The
  highest brightness is kept whose white-to-black ratio is within RATIO_SLACK of the best seen and
  whose near-black step (raw NEAR_BLACK) still shows above black: on a backlight-like control the
  ratio holds, so the brightest wins (R7 of 0028: "configured for the maximum lighting scenario");
  on a black-level-like control the black lifts and the ratio falls, so the highest that keeps the
  panel's own black wins.
- **Gains** (`gains_step`): from the three channels' full XYZ, the gain values that would make their
  sum D65 white, assuming a gain scales its channel's light in proportion (the run steps, measures
  and steps again, `GAIN_STEPS` at most).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from central.display_setup.model import Xyz
from central.display_setup.tone import white_shares
from contracts.display_curve import display_decoded

LIMITED_BLACK: Final = 16
NEAR_BLACK: Final = 8                 # raw code: must show above black at the brightness kept
CLIP_SHARE: Final = 0.5               # the top step keeps half of what the display's curve predicts
RATIO_SLACK: Final = 0.10
GAIN_STEPS: Final = 3
CONTRAST_STEPS: Final = 6             # bisection steps over a 0..100 range
NOISE_FLOOR: Final = 0.002            # a share of white below which two readings are the same
NEAR_BLACK_FLOOR: Final = 0.0002      # raw 8 above black by at least this share of white


def signal_range_verdict(black: float, limited_black: float, white: float, noise: float) -> str:
    """"full" when raw 16 shows above raw 0 by more than the noise (and NOISE_FLOOR of white),
    "limited" otherwise."""
    rise = limited_black - black
    return "full" if rise > max(3 * noise, NOISE_FLOOR * max(white, 1e-12)) else "limited"


def contrast_ok(top: Mapping[str, tuple[float, float]], black: float) -> bool:
    """At one contrast: `top` gives each channel's Y at raw 245 and 255. True when every channel's
    step is at least CLIP_SHARE of what the display's curve predicts from its full (module rule)."""
    expected = 1 - display_decoded(245 / 255)
    for y245, y255 in top.values():
        full = y255 - black
        if full <= 0 or (y255 - y245) / full < CLIP_SHARE * expected:
            return False
    return True


@dataclass(frozen=True)
class BrightnessReading:
    value: int
    white: float
    black: float
    near_black: float


def brightness_choice(readings: Sequence[BrightnessReading], noise: float) -> int:
    """The brightness kept (module rule). ValueError("no_readings") with none."""
    if not readings:
        raise ValueError("no_readings")
    ratios = {r.value: r.white / max(r.black, 1e-12) for r in readings}
    best = max(ratios.values())
    keep = [r for r in readings
            if ratios[r.value] >= best * (1 - RATIO_SLACK)
            and r.near_black - r.black > max(3 * noise, NEAR_BLACK_FLOOR * r.white)]
    if not keep:
        keep = [max(readings, key=lambda r: ratios[r.value])]
    return max(r.value for r in keep)


def gains_step(current: Sequence[int], maximum: Sequence[int], primaries: Sequence[Xyz]) -> tuple[int, int, int]:
    """The next gain values (red, green, blue) toward D65 white (module rule): each scaled by its
    channel's white share from `white_shares` over the current primaries, then all raised together
    until the largest sits at its maximum (the brightest white, R7), each within 0..its maximum."""
    shares = white_shares(primaries)
    wanted = [c * s for c, s in zip(current, shares, strict=True)]
    lift = min(m / w for m, w in zip(maximum, wanted, strict=True) if w > 0)
    return tuple(max(0, min(m, round(w * lift))) for w, m in zip(wanted, maximum, strict=True))  # type: ignore[return-value]


def bisect_highest(low: int, high: int, ok: Mapping[int, bool]) -> tuple[int, int]:
    """The next interval (low, high) of a bisection for the highest value that is ok, from the
    probes in `ok` (low is known ok, high known not, or untested)."""
    mid = (low + high + 1) // 2
    if mid not in ok:
        return low, high
    return (mid, high) if ok[mid] else (low, mid - 1)
