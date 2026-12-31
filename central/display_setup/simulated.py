"""A display, a room and a meter in software (decision 0041: "simulated meter and lights where the
hardware is not bought yet"), behind the run's own ports, so the whole run is proven end to end in
tests and can be dry-run on Central with no hardware. Pure (random numbers from a seeded generator).

The display: per-channel primaries (XYZ at full), a per-channel power-law response with its own
exponent, a glow (black as a share of white), a signal-range fault (it expects limited range: codes
under 16 crush), contrast that clips the top past CLIP_AT, brightness that is either a backlight
(scales white and black together) or a black level (lifts black), and red, green and blue gains.
Everything the Player does to a patch is applied as the real Player does (`display_steps` for a
patch through Photo Wall's steps, raw codes for a raw patch).

The room: lamps with a table of their light at each percent, a colour and a glare share; daylight
that drifts slowly; additive in XYZ (with a small non-additive term to exercise the check). The
meter: a 24 x 18 grid; the screen fills a block of cells, the grey card another; each reading adds
noise; clipped is never reached (the meter's merge keeps every cell in range).
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from central.display_setup.linear import inverse3, mat_vec
from central.display_setup.meter_colour import camera_matrix
from central.display_setup.model import Xyz
from central.display_setup.ports import Offered
from contracts.display_correction import IDENTITY_CORRECTION, DisplayCorrection
from contracts.display_curve import display_decoded
from contracts.meter import METER_CELLS, METER_COLUMNS, MeterReading
from contracts.node_frame import PictureOperations
from contracts.node_picture import (
    NEUTRAL_SOFTWARE,
    UPGRADE_DISPLAY_LIGHT,
    DisplayLight,
    SignalRange,
    WriteResult,
)
from contracts.tuning import Level, TestPattern
from player.geometry import display_steps

CLIP_AT = 70                 # contrast past this clips the top
SCREEN = frozenset(r * METER_COLUMNS + c for r in range(4, 13) for c in range(5, 19))     # 14 x 9 cells
CARD = frozenset(r * METER_COLUMNS + c for r in range(14, 17) for c in range(20, 23))     # 3 x 3 cells
GREY = 0.18


@dataclass
class SimulatedDisplay:
    primaries: tuple[Xyz, Xyz, Xyz] = ((41.2, 21.3, 1.9), (35.8, 71.5, 11.9), (18.0, 7.2, 95.0))
    exponents: tuple[float, float, float] | None = None           # the panel's own power law per channel; None: sRGB
    glow: float = 0.0008
    expects_limited: bool = False
    backlight_brightness: bool = True
    gains_offered: bool = True
    ddc: bool = True
    values: dict[str, int] = field(default_factory=lambda: {"10": 50, "12": 50, "16": 100, "18": 100, "1A": 100})
    signal_range: SignalRange = SignalRange.AUTO
    correction: DisplayCorrection = IDENTITY_CORRECTION
    light: DisplayLight = UPGRADE_DISPLAY_LIGHT

    def offered(self) -> dict[str, Offered]:
        if not self.ddc:
            return {}
        codes = ("10", "12", "16", "18", "1A") if self.gains_offered else ("10", "12")
        return {code: Offered(code, 100, self.values[code]) for code in codes}

    def _drive(self, encoded: float) -> float:
        """The panel's input share for an encoded signal value after the Pi's signal range."""
        if self.expects_limited and self.signal_range is not SignalRange.LIMITED:
            # the display reads 16..235 as black..white: everything under 16 is black
            return min(1.0, max(0.0, (encoded * 255 - 16) / 219))
        return encoded

    def light_of(self, rgb_encoded: tuple[float, float, float]) -> Xyz:
        """The screen's XYZ for an encoded drive (after Photo Wall's steps)."""
        brightness = self.values["10"] / 100
        contrast = self.values["12"] / 100
        backlight = 0.3 + 0.7 * brightness if self.backlight_brightness else 1.0
        lift = 0.0 if self.backlight_brightness else max(0.0, brightness - 0.5) * 0.02
        gains = (self.values["16"] / 100, self.values["18"] / 100, self.values["1A"] / 100)
        total = [0.0, 0.0, 0.0]
        for i, value in enumerate(rgb_encoded):
            drive = self._drive(value) * (0.6 + 0.8 * contrast)
            drive = min(1.0, drive) if contrast * 100 > CLIP_AT else min(1.0, drive / (0.6 + 0.8 * CLIP_AT / 100))
            share = (display_decoded(drive) if self.exponents is None else drive ** self.exponents[i]) * gains[i]
            for k in range(3):
                total[k] += self.primaries[i][k] * share * backlight
        white_y = sum(p[1] for p in self.primaries) * backlight
        black = white_y * (self.glow + lift)
        return (total[0] + black * 0.95, total[1] + black, total[2] + black * 1.09)


@dataclass
class Lamp:
    table: tuple[float, ...]               # Y on the card at 0, 25, 50, 75, 100 %
    colour: tuple[float, float]            # x/y and z/y of its light
    glare: float = 0.02


@dataclass
class SimulatedWorld:
    """The display, the room, the meter, the lamps, the sky and the clock, one object behind every
    port (`picture`, `meter`, `lamps`, `sky`, `clock` return the views)."""
    display: SimulatedDisplay = field(default_factory=SimulatedDisplay)
    lamps: dict[str, Lamp] = field(default_factory=dict)
    daylight: float = 0.0                  # Y on the card from daylight now
    daylight_drift: float = 0.0            # its change per second
    noise: float = 0.001
    colorimeter: bool = False
    nonadditive: float = 0.0
    now: float = 1_800_000_000.0
    seed: int = 7
    camera: str = "imx708"
    lamp_levels: dict[str, float] = field(default_factory=dict)
    pattern: tuple[TestPattern | None, Level | None] = (None, None)
    live: bool = True
    sequence: int = 0
    cloud: float | None = None

    def __post_init__(self) -> None:
        self._random = random.Random(self.seed)
        self._to_camera = inverse3(camera_matrix(self.camera))

    # the scene
    def _screen_xyz(self) -> Xyz:
        pattern, level = self.pattern
        if pattern is None or level is None:
            return self.display.light_of((0.0, 0.0, 0.0))
        encoded = tuple(v / 255 for v in level)
        if pattern is TestPattern.PATCH:
            operations = PictureOperations("HDMI-A-1", 1, (1.0, 1.0, 1.0), 1.0, 1.0, self.display.light,
                                           correction=self.display.correction)
            encoded = display_steps(tuple(display_decoded(v) for v in encoded), operations)
        return self.display.light_of(encoded)  # type: ignore[arg-type]

    def _lamp_xyz(self, name: str, percent: float) -> tuple[Xyz, float]:
        lamp = self.lamps[name]
        x = percent / 25
        i = min(int(x), 3)
        y = lamp.table[i] + (lamp.table[i + 1] - lamp.table[i]) * (x - i)
        return (y * lamp.colour[0], y, y * lamp.colour[1]), y * lamp.glare

    def _card_and_glare(self) -> tuple[Xyz, float]:
        total = [self.daylight * 0.95, self.daylight, self.daylight * 1.09]
        glare = 0.0
        on = 0
        for name, percent in self.lamp_levels.items():
            if percent > 0:
                xyz, g = self._lamp_xyz(name, percent)
                total = [a + b for a, b in zip(total, xyz, strict=True)]
                glare += g
                on += 1
        if on > 1:
            total = [v * (1 + self.nonadditive) for v in total]
        return (total[0], total[1], total[2]), glare

    def reading(self) -> MeterReading:
        self.sequence += 1
        screen = self._screen_xyz()
        card, glare = self._card_and_glare()
        cells = []
        for i in range(METER_CELLS):
            if i in SCREEN:
                xyz = (screen[0] + glare * 0.95, screen[1] + glare, screen[2] + glare * 1.09)
            elif i in CARD:
                xyz = tuple(v * GREY / math.pi for v in card)
            else:
                xyz = tuple(v * 0.05 / math.pi for v in card)
            rgb = mat_vec(self._to_camera, xyz)
            cells.append(tuple(max(0.0, v * (1 + self._random.gauss(0, self.noise))) for v in rgb))
        colorimeter = screen if self.colorimeter else None
        return MeterReading(self.camera, self.sequence, self.now, tuple(cells),  # type: ignore[arg-type]
                            colorimeter, self.now if self.colorimeter else None)

    def advance(self, seconds: float) -> None:
        self.now += seconds
        self.daylight = max(0.0, self.daylight + self.daylight_drift * seconds)

    # the ports
    def picture(self) -> SimulatedPicture:
        return SimulatedPicture(self)

    def meter(self) -> SimulatedMeter:
        return SimulatedMeter(self)

    def lamp_port(self) -> SimulatedLamps:
        return SimulatedLamps(self)

    def sky(self) -> SimulatedSky:
        return SimulatedSky(self)

    def clock(self) -> SimulatedClock:
        return SimulatedClock(self)


class SimulatedPicture:
    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world

    def offered(self) -> Mapping[str, Offered]:
        return self._world.display.offered()

    def show(self, pattern: TestPattern | None, level: Level | None = None) -> float:
        self._world.advance(0.5)
        self._world.pattern = (pattern, level)
        return self._world.now

    def set_hardware(self, code: str, value: int) -> WriteResult:
        self._world.advance(0.3)
        self._world.display.values[code] = value
        return WriteResult.TAKEN

    def set_signal_range(self, signal_range: SignalRange) -> None:
        self._world.display.signal_range = signal_range

    def set_correction(self, correction: DisplayCorrection) -> None:
        self._world.display.correction = correction

    def set_light(self, light: DisplayLight) -> None:
        self._world.display.light = light

    def still_live(self) -> bool:
        return self._world.live


class SimulatedMeter:
    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world

    def read_after(self, at: float) -> MeterReading:
        if self._world.now < at:
            self._world.advance(at - self._world.now)
        self._world.advance(0.2)
        return self._world.reading()

    def present(self) -> bool:
        return True


class SimulatedLamps:
    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world
        self._before: dict[str, float] | None = None

    def lights(self) -> tuple[str, ...]:
        return tuple(sorted(self._world.lamps))

    def ask(self, levels: Mapping[str, float]) -> None:
        if self._before is None:
            self._before = dict(self._world.lamp_levels)
        self._world.advance(1.0)
        self._world.lamp_levels.update(levels)

    def release(self) -> None:
        if self._before is not None:
            self._world.lamp_levels = self._before
            self._before = None


class SimulatedSky:
    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world

    def sun(self, at: float) -> tuple[float, float]:
        hour = (at % 86400) / 3600
        return 50 * math.sin(math.pi * (hour - 6) / 12), (hour * 15) % 360

    def cloud(self) -> float | None:
        return self._world.cloud


class SimulatedClock:
    def __init__(self, world: SimulatedWorld) -> None:
        self._world = world

    def now(self) -> float:
        return self._world.now

    def sleep(self, seconds: float) -> None:
        self._world.advance(seconds)


def neutral_world(**changes: object) -> SimulatedWorld:
    """A world with a good display, three lamps and a little daylight."""
    world = SimulatedWorld(
        lamps={"overheads": Lamp((0.0, 30.0, 80.0, 140.0, 200.0), (1.02, 0.62)),
               "bookshelf": Lamp((0.0, 10.0, 25.0, 45.0, 70.0), (1.1, 0.45)),
               "floor": Lamp((0.0, 15.0, 35.0, 60.0, 90.0), (1.0, 0.7))},
        daylight=20.0)
    return replace(world, **changes) if changes else world


__all__ = ["CARD", "SCREEN", "Lamp", "SimulatedDisplay", "SimulatedWorld", "neutral_world"]
del NEUTRAL_SOFTWARE
