"""The software for what the display's own settings left (decision 0041 §5): per-channel tone curves
on TONE_KNOTS knots, and what is left of the white balance as each curve's white. Pure.

Measured: each channel alone at LEVELS (raw patches, the correction at identity), as the light's Y
above the panel's black, and the three channels' full light as XYZ. The panel's response per channel,
m_c(v) = (Y_c(v) - black) / (Y_c(1) - black), is made monotone. The target is sRGB's curve: an encoded
v should give linear light srgb_to_linear(v), times the channel's white share s_c (the white balance
left over: `white_shares`). Knot k of channel c is the drive d with m_c(d) = s_c * srgb_to_linear(k/32),
by linear inversion between measured levels (the validation found 33 knots uniform in the encoded
signal, linear between them, within 0.2 % of the truth with dither kept).

The curve stays the identity when the display already follows sRGB within its tolerance
(`TONE_TOLERANCE` codes in the encoded signal, or the measurement's own spread if larger) and its
white is within WHITE_TOLERANCE of D65 (u'v'): "a high quality display hopefully doesnt need any
software calibrations" (owner, 2026-12-16).
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from central.display_setup.linear import inverse3, mat_vec
from central.display_setup.meter_colour import chromaticity
from central.display_setup.model import Xyz
from contracts.colour import srgb_to_linear
from contracts.display_correction import (
    IDENTITY_CURVE,
    TONE_KNOTS,
    TONE_MAX,
    WHITE_KNOT_MIN,
    Curve,
)

LEVELS: Final = tuple(min(255, 16 * i) for i in range(16)) + (255,)    # 0, 16, ..., 240, 255: 17 levels
TONE_TOLERANCE: Final = 1.5 / 255          # in the encoded signal: a code and a half
WHITE_TOLERANCE: Final = 0.002             # u'v' from D65
D65_XYZ: Final = (0.95047, 1.0, 1.08883)
CHANNELS: Final = ("red", "green", "blue")


def _encoded(linear: float) -> float:
    """sRGB encode of a linear share (the inverse of `srgb_to_linear`), clamped to 0..1."""
    linear = min(1.0, max(0.0, linear))
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def response(levels: Sequence[int], y: Sequence[float], black: float) -> tuple[float, ...]:
    """The channel's normalised, monotone response at `levels` (codes): (Y - black) / (Y at the last
    level - black), each at least the one before. ValueError("no_response") when full is not above
    black."""
    full = y[-1] - black
    if full <= 0:
        raise ValueError("no_response")
    out: list[float] = []
    for value in y:
        share = min(1.0, max(0.0, (value - black) / full))
        out.append(max(share, out[-1]) if out else share)
    del levels
    return tuple(out)


def _inverse(levels: Sequence[int], shares: Sequence[float], target: float) -> float:
    """The drive (0..1) at which the piecewise-linear response reaches `target` (0..1)."""
    codes = [level / 255 for level in levels]
    if target <= shares[0]:
        return codes[0]
    for (c0, s0), (c1, s1) in zip(zip(codes, shares, strict=True), zip(codes[1:], shares[1:], strict=True),
                                  strict=False):
        if s0 <= target <= s1:
            return c1 if s1 == s0 else c0 + (c1 - c0) * (target - s0) / (s1 - s0)
    return codes[-1]


def curve_for(levels: Sequence[int], shares: Sequence[float], white_share: float) -> Curve:
    """The channel's knots (module rule): knot k drives to `white_share` x sRGB's linear light at k/32;
    knot 0 is 0, never falling."""
    knots = [0]
    for k in range(1, TONE_KNOTS):
        target = white_share * srgb_to_linear(k / (TONE_KNOTS - 1))
        knots.append(max(knots[-1], round(TONE_MAX * _inverse(levels, shares, target))))
    return tuple(knots)


def white_shares(primaries: Sequence[Xyz]) -> tuple[float, float, float]:
    """Each channel's share of its full light that makes red + green + blue D65 white, the largest 1:
    s = P^-1 (D65 white), P's columns the channels' full XYZ. ValueError("singular") for primaries
    that span no colour space."""
    p = [[primaries[j][i] for j in range(3)] for i in range(3)]
    scale = sum(primaries[j][1] for j in range(3))
    s = mat_vec(inverse3(p), [v * scale for v in D65_XYZ])
    top = max(s)
    if top <= 0 or min(s) <= 0:
        raise ValueError("white_out_of_reach")
    return (s[0] / top, s[1] / top, s[2] / top)


def white_error(white: Xyz) -> float:
    """The white's distance from D65 in u'v'."""
    u, v = chromaticity(white)
    u0, v0 = chromaticity(D65_XYZ)
    return ((u - u0) ** 2 + (v - v0) ** 2) ** 0.5


@dataclass(frozen=True)
class ToneFit:
    """The fit's outcome: the curves; whether any changes the picture; the largest error the bare
    display showed (encoded signal, `residual`) and its white's distance from D65 (`white`); the
    white shares (1 at most) the curves' last knots carry."""
    tone: tuple[Curve, Curve, Curve]
    needed: bool
    residual: float
    white: float
    shares: tuple[float, float, float]


def fit(levels: Sequence[int], channels: Mapping[str, Sequence[float]], black: float,
        primaries: Sequence[Xyz], *, noise: float = 0.0) -> ToneFit:
    """The tone fit (module rules). `channels`: each channel's measured Y at `levels`; `black`: Y of
    the raw black; `primaries`: each channel's full XYZ (red, green, blue); `noise`: the measurement's
    own spread as a share of white, which widens the tolerance."""
    shares_by = {name: response(levels, channels[name], black) for name in CHANNELS}
    residual = 0.0
    for name in CHANNELS:
        for level, share in zip(levels, shares_by[name], strict=True):
            residual = max(residual, abs(_encoded(share) - level / 255))
    white = xyz_sum(primaries)
    white_off = white_error(white)
    tolerance = max(TONE_TOLERANCE, _encoded(noise))
    needed_tone = residual > tolerance
    needed_white = white_off > WHITE_TOLERANCE
    if not (needed_tone or needed_white):
        return ToneFit((IDENTITY_CURVE,) * 3, False, residual, white_off, (1.0, 1.0, 1.0))
    shares = white_shares(primaries) if needed_white else (1.0, 1.0, 1.0)
    shares = tuple(max(share, WHITE_KNOT_MIN / TONE_MAX) for share in shares)
    if needed_tone:
        tone = tuple(curve_for(levels, shares_by[name], share) for name, share in zip(CHANNELS, shares, strict=True))
    else:
        tone = tuple(tuple(round(knot * share) for knot in IDENTITY_CURVE) for share in shares)
    tone = _pinned(tone)
    return ToneFit(tone, True, residual, white_off, (shares[0], shares[1], shares[2]))  # type: ignore[arg-type]


def _pinned(tone: Sequence[Curve]) -> tuple[Curve, Curve, Curve]:
    """The curves with the largest white exactly TONE_MAX (scaled up together if rounding left it
    short), so `contracts.display_correction.valid_tone` holds."""
    top = max(curve[-1] for curve in tone)
    if top == TONE_MAX:
        return (tone[0], tone[1], tone[2])
    scale = TONE_MAX / top
    scaled = [tuple(min(TONE_MAX, round(knot * scale)) for knot in curve) for curve in tone]
    best = max(range(3), key=lambda i: scaled[i][-1])
    scaled[best] = (*scaled[best][:-1], TONE_MAX)
    return (scaled[0], scaled[1], scaled[2])


def xyz_sum(values: Sequence[Xyz]) -> Xyz:
    return (sum(v[0] for v in values), sum(v[1] for v in values), sum(v[2] for v in values))
