"""How a room light is light on a Frame, where both sides need it: the Player draws with it
(player/geometry.py), Central works a Frame's lights out from what a person matched
(central/frame_setup/work_out.py, decision 0048). Pure, contracts only: the Pi runs it.

Rules this module owns: a stated colour as light of luminance 1, and how a close light falls across
the wall it hangs beside.
"""
from __future__ import annotations

import math
from typing import Final

from contracts.colour import srgb_to_linear
from contracts.kelvin import KELVIN_TABLE_MAX, KELVIN_TABLE_MIN, KELVIN_TABLE_STEP, kelvin_white
from contracts.room_light import KelvinColour, LightColour

Linear = tuple[float, float, float]
LUMA: Final[Linear] = (0.2126, 0.7152, 0.0722)    # Rec. 709 linear luminance: a light's colour at luminance 1


def luminance(rgb: Linear) -> float:
    return sum(weight * channel for weight, channel in zip(LUMA, rgb, strict=True))


def drawn_kelvin(kelvin: float) -> int:
    """The table row a stated colour temperature is drawn at: `kelvin` bounded to
    KELVIN_TABLE_MIN..KELVIN_TABLE_MAX and rounded to the nearest KELVIN_TABLE_STEP (contracts/kelvin.py),
    a half up (3,450 K draws at 3,500 K, 3,449.9 K at 3,400 K; never Python's round, which takes a
    half to the even row). The Pi's rule alone (2026-10-25: bounding colour temperature is the
    node's): Central passes the stated value as is. Pure."""
    bounded = min(max(kelvin, KELVIN_TABLE_MIN), KELVIN_TABLE_MAX)
    return math.floor(bounded / KELVIN_TABLE_STEP + 0.5) * KELVIN_TABLE_STEP


def light_colour(kelvin: int) -> Linear:
    """A light's colour at `kelvin`, as light of luminance 1 (sum of LUMA_c * c = 1): the kelvin
    table's white (contracts/kelvin.py `kelvin_white`, whose largest channel is 1 for the Display's
    white balance) scaled so a light's lux alone says how bright it is and its kelvin only its
    colour. Pure."""
    white = kelvin_white(kelvin)
    luminance = sum(weight * channel for weight, channel in zip(LUMA, white, strict=True))
    return tuple(channel / luminance for channel in white)


def colour_light(colour: LightColour) -> Linear:
    """A light's stated colour as light of luminance 1: a kelvin at its drawn row (`drawn_kelvin`,
    `light_colour`); a bulb's rgb (sRGB-encoded shares) taken to linear light and scaled so its
    luminance is 1. Pure."""
    if isinstance(colour, KelvinColour):
        return light_colour(drawn_kelvin(colour.kelvin))
    linear = tuple(srgb_to_linear(channel) for channel in colour.rgb)
    luminance = sum(weight * channel for weight, channel in zip(LUMA, linear, strict=True))
    return tuple(channel / luminance for channel in linear)


def turned(colour: Linear, gains: Linear | None) -> Linear:
    """`colour` (luminance 1) turned by a light's tint, still at luminance 1. Pure."""
    if gains is None:
        return colour
    light = tuple(channel * gain for channel, gain in zip(colour, gains, strict=True))
    shine = sum(weight * channel for weight, channel in zip(LUMA, light, strict=True))
    return tuple(channel / shine for channel in light)  # type: ignore[return-value]


def smoothstep(t: float) -> float:
    return t * t * (3 - 2 * t)


def close_share(light: tuple[float, float, float], point: tuple[float, float], centre: tuple[float, float],
                beam: tuple[float, float]) -> float:
    """A close light's light at `point` of the wall relative to at `centre`, where it is aimed: the
    inverse square with the angle onto the wall, (d0 / d)**3, times the cone: phi the angle between the
    aim and the point, 1 within `beam`[0] (radians off the aim), 0 from `beam`[1], smoothstep of
    (outer - phi) / (outer - inner) between. `light`: its place, out from the wall last; mm."""
    lx, ly, out = light
    aim = (centre[0] - lx, centre[1] - ly, -out)
    ray = (point[0] - lx, point[1] - ly, -out)
    d0, d = math.hypot(*aim), math.hypot(*ray)
    phi = math.acos(min(1.0, max(-1.0, sum(a * b for a, b in zip(aim, ray, strict=True)) / (d0 * d))))
    inner, outer = beam
    if phi <= inner:
        cone = 1.0
    elif phi >= outer:
        cone = 0.0
    else:
        cone = smoothstep((outer - phi) / (outer - inner))
    return (d0 / d) ** 3 * cone


__all__ = ["LUMA", "Linear", "close_share", "colour_light", "drawn_kelvin", "light_colour", "luminance", "smoothstep"]
