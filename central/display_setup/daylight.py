"""Daylight with no sensor: a virtual sun, with a spread (decision 0041 §6). Pure.

- **Where the sun is** (`sun_position`): NOAA's solar position equations (declination, equation of
  time, hour angle), degrees; within a few tenths of a degree, which is far inside the bins below.
- **The clear sky** (`clear_sky_lux`): Haurwitz's clear-sky global irradiance, 1098 sin(h)
  exp(-0.057 / sin(h)) W/m2, as illuminance at LUMENS_PER_WATT; 0 below the horizon.
- **The virtual sun** (`VirtualSun`): the room's window gain, the card's light over the clear sky's,
  per bin of sun direction (AZIMUTH_BIN by ELEVATION_BIN degrees), learned from clear samples only
  (`is_clear`): the weather's cloud cover at most CLEAR_CLOUD, or, with no weather, a sample within
  CLEAR_RATIO of the brightest its bin has seen (a clear sky is the brightest a direction gets). The
  validation: window gains and cloudiness cannot be told apart from cloudy samples, and two clear
  days a season apart give 0.04 stops with the sky known.
- **An estimate now** (`estimate`): the gain at the sun's bin (the nearest learned bin, a bin's
  distance widening the spread) x the clear sky x the cloud factor (Kasten and Czeplak, 1 - 0.75
  c^3.4) when the weather states a cloud cover, with its spread in stops: WITH_WEATHER_STOPS or
  WITHOUT_WEATHER_STOPS (the validation's 95th percentiles), plus the bin's own scatter.
- **The shrink** (`shrunk`): the estimate pulled toward the typical daylight for that sun (the gain
  x the clear sky x TYPICAL_CLOUD_FACTOR), in stops, weight 1 / (1 + (spread / SHRINK_STOPS)^2), so
  a wild guess moves the picture little.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Final

from central.display_setup.linear import median
from central.display_setup.meter_colour import card_lux
from central.display_setup.model import DaylightSample

LUMENS_PER_WATT: Final = 110.0
AZIMUTH_BIN: Final = 15.0
ELEVATION_BIN: Final = 10.0
CLEAR_CLOUD: Final = 0.2
CLEAR_RATIO: Final = 0.95
WITH_WEATHER_STOPS: Final = 0.7
WITHOUT_WEATHER_STOPS: Final = 1.2
NEIGHBOUR_STOPS: Final = 0.3          # each bin away from the sun's own adds this much spread
SHRINK_STOPS: Final = 0.5
TYPICAL_CLOUD_FACTOR: Final = 0.6


def sun_position(latitude: float, longitude: float, at: float) -> tuple[float, float]:
    """(elevation, azimuth clockwise from north), degrees, at `at` (epoch seconds, UTC)."""
    moment = datetime.fromtimestamp(at, UTC)
    day = moment.timetuple().tm_yday
    hours = moment.hour + moment.minute / 60 + moment.second / 3600
    gamma = 2 * math.pi / 365 * (day - 1 + (hours - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
                       - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma))
    decl = (0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma) - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma) - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma))
    true_minutes = hours * 60 + eqtime + 4 * longitude
    hour_angle = math.radians(true_minutes / 4 - 180)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(hour_angle)
    zenith = math.acos(max(-1.0, min(1.0, cos_zenith)))
    elevation = 90 - math.degrees(zenith)
    azimuth = math.degrees(math.atan2(math.sin(hour_angle),
                                      math.cos(hour_angle) * math.sin(lat) - math.tan(decl) * math.cos(lat))) + 180
    return elevation, azimuth % 360


def clear_sky_lux(elevation: float) -> float:
    """Haurwitz's clear sky (module rule), lux; 0 at or below the horizon."""
    if elevation <= 0:
        return 0.0
    s = math.sin(math.radians(elevation))
    return 1098 * s * math.exp(-0.057 / s) * LUMENS_PER_WATT


def cloud_factor(cloud: float) -> float:
    """Kasten and Czeplak's share of the clear sky under cloud cover `cloud` (0..1)."""
    cloud = min(1.0, max(0.0, cloud))
    return 1 - 0.75 * cloud ** 3.4


Bin = tuple[int, int]


def bin_of(elevation: float, azimuth: float) -> Bin:
    return int(azimuth // AZIMUTH_BIN), int(max(0.0, elevation) // ELEVATION_BIN)


@dataclass(frozen=True)
class VirtualSun:
    """The learned window gains: per bin, the clear samples' gains (card lux over clear-sky lux)."""
    gains: Mapping[Bin, tuple[float, ...]]

    @property
    def learned(self) -> int:
        return len(self.gains)


def ratio(sample: DaylightSample) -> float | None:
    """The sample's card lux over the clear sky's; None below the horizon."""
    sky = clear_sky_lux(sample.elevation)
    return None if sky <= 0 else card_lux(sample.card) / sky


def is_clear(sample: DaylightSample, brightest: float | None) -> bool:
    """Clear (module rule): the weather's cloud cover at most CLEAR_CLOUD; with no weather, within
    CLEAR_RATIO of the brightest ratio its bin has seen (or the first for its bin)."""
    if sample.cloud is not None:
        return sample.cloud <= CLEAR_CLOUD
    r = ratio(sample)
    return r is not None and (brightest is None or r >= CLEAR_RATIO * brightest)


def learned(samples: Iterable[DaylightSample]) -> VirtualSun:
    """The virtual sun from `samples` (module rule): only clear ones, above the horizon."""
    every = [s for s in samples if s.elevation > 0]
    brightest: dict[Bin, float] = {}
    for sample in every:
        r = ratio(sample)
        if r is not None:
            b = bin_of(sample.elevation, sample.azimuth)
            brightest[b] = max(brightest.get(b, 0.0), r)
    gains: dict[Bin, list[float]] = {}
    for sample in every:
        b = bin_of(sample.elevation, sample.azimuth)
        r = ratio(sample)
        if r is not None and is_clear(sample, brightest.get(b)):
            gains.setdefault(b, []).append(r)
    return VirtualSun(MappingProxyType({b: tuple(v) for b, v in gains.items()}))


@dataclass(frozen=True)
class Estimate:
    """Daylight on the card now: lux (the meter's units), its spread in stops (inf: nothing learned),
    and the typical lux for this sun (no weather), the shrink's anchor."""
    lux: float
    spread: float
    typical: float


def _nearest(sun: VirtualSun, b: Bin) -> tuple[Bin, int] | None:
    if not sun.gains:
        return None

    def distance(other: Bin) -> int:
        da = min(abs(other[0] - b[0]), 360 // int(AZIMUTH_BIN) - abs(other[0] - b[0]))
        return da + abs(other[1] - b[1])
    best = min(sun.gains, key=distance)
    return best, distance(best)


def _scatter_stops(values: tuple[float, ...]) -> float:
    if len(values) < 2:
        return 0.0
    logs = [math.log2(v) for v in values if v > 0]
    mid = median(logs)
    return max(abs(v - mid) for v in logs)


def estimate(sun: VirtualSun, elevation: float, azimuth: float, cloud: float | None) -> Estimate:
    """Daylight now (module rule). Below the horizon: 0 lux, spread 0."""
    sky = clear_sky_lux(elevation)
    if sky <= 0:
        return Estimate(0.0, 0.0, 0.0)
    found = _nearest(sun, bin_of(elevation, azimuth))
    if found is None:
        return Estimate(0.0, math.inf, 0.0)
    b, away = found
    gain = median(sun.gains[b])
    weather = WITHOUT_WEATHER_STOPS if cloud is None else WITH_WEATHER_STOPS
    spread = math.hypot(weather, _scatter_stops(sun.gains[b]), NEIGHBOUR_STOPS * away)
    factor = TYPICAL_CLOUD_FACTOR if cloud is None else cloud_factor(cloud)
    return Estimate(gain * sky * factor, spread, gain * sky * TYPICAL_CLOUD_FACTOR)


def shrunk(found: Estimate) -> float | None:
    """The lux the room-lights document states for daylight (module rule); None when nothing is
    learned (the daylight light then reads as not reported)."""
    if math.isinf(found.spread):
        return None
    if found.lux <= 0 or found.typical <= 0:
        return max(0.0, found.lux)
    weight = 1 / (1 + (found.spread / SHRINK_STOPS) ** 2)
    return 2 ** (weight * math.log2(found.lux) + (1 - weight) * math.log2(found.typical))
