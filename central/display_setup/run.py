"""The setup run (decision 0041 §7): the display first, then the lamps, then the software for what is
left, then the daylight. Pure: it drives only its ports.

    steady -> locate -> signal range -> display (contrast, brightness, gains) -> lamps -> additivity
           -> tone -> colour (with a colorimeter) -> daylight, then the person: Shadows and Check

Each step reports its record through `progress` as it starts and ends, so the console's task list
follows. The run measures with the correction at the identity and the display at its own settings;
every change it makes goes into the live picture session (so Revert puts the Display back, and the
person's Done keeps it). What belongs to the house (each lamp's table, each daylight sample) is the
result's, kept by the caller as soon as the run ends whatever the person does with the picture.

A step that cannot run is SKIPPED with its reason (no meter, the display offers nothing, no lamps,
no colorimeter). A port's timeout fails the step and the run; `RunStopped` stops it.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Final
from uuid import UUID

from central.display_setup import colour as colour_fit
from central.display_setup import display_settings as ds
from central.display_setup import lamps as lamp_rules
from central.display_setup import tone as tone_fit
from central.display_setup.daylight import learned as learned_sun
from central.display_setup.meter_colour import card_lux, patch, screen_cells
from central.display_setup.model import (
    ASK_LEVELS,
    Against,
    DaylightSample,
    Found,
    How,
    LampTable,
    Part,
    RunState,
    Step,
    StepRecord,
    StepState,
    Xyz,
    lamp_part,
)
from central.display_setup.ports import Clock, Lamps, Meter, Picture, PortTimeout, RunStopped, Sky
from central.display_setup.status import ADDITIVITY_OFF, CHECK_AFTER_DARK, NO_CORRECTION
from central.display_setup.steadiness import STEADY_READINGS, STEADY_SECONDS, steadiness
from contracts.display_correction import IDENTITY_CORRECTION, DisplayCorrection
from contracts.frame_lighting import SHEET_WHITENESS
from contracts.meter import MeterReading
from contracts.node_picture import (
    MATCHED_LUX_MAX,
    MATCHED_LUX_MIN,
    PANEL_BLACK_MAX,
    PANEL_BLACK_MIN,
    DisplayLight,
    SignalRange,
    WriteResult,
)
from contracts.tuning import Level, TestPattern

SETTLE_SECONDS: Final = 1.0             # after the Pi presents, before a reading counts (the panel settles)
STEADY_RETRIES: Final = 3
STEADY_WAIT: Final = 60.0
CONTRAST: Final = "12"
BRIGHTNESS: Final = "10"
GAINS: Final = ("16", "18", "1A")
BRIGHTNESS_PROBES: Final = 5
DAYLIGHT_BINS_LEARNED: Final = 6        # bins with clear samples before daylight reads as learned

STEPS: Final = (Step.STEADY, Step.LOCATE, Step.SIGNAL_RANGE, Step.DISPLAY, Step.LAMPS, Step.ADDITIVITY,
                Step.TONE, Step.COLOUR, Step.DAYLIGHT, Step.SHADOWS, Step.CHECK)


@dataclass(frozen=True)
class RunStart:
    """What a run starts from: its id; the grey card's cells on the meter's picture (the person
    tapped them); which lamps to learn (None: every light the Lamps port offers; () none); the
    daylight samples learned before (the virtual sun is refitted over them and the new ones); the
    display model (for Exact colour's camera correction); and a camera correction already known for
    it (None: the camera's own matrix)."""
    run_id: UUID
    card_cells: frozenset[int]
    lamps: tuple[str, ...] | None = None
    daylight_before: tuple[DaylightSample, ...] = ()
    display_model: str | None = None
    camera_correction: tuple[tuple[float, ...], ...] | None = None


@dataclass
class RunResult:
    """What a run found. `found`: each part's record (the display's are kept by the person's Done;
    the lamps' and daylight's at once). `lamp_tables`, `daylight_samples`: the house's. `camera_
    correction`: Exact colour's for `display_model`. `light`: the Display's light measured."""
    state: RunState = RunState.RUNNING
    steps: dict[Step, StepRecord] = field(default_factory=lambda: {s: StepRecord(s, StepState.WAITING) for s in STEPS})
    found: dict[str, Found] = field(default_factory=dict)
    lamp_tables: dict[str, LampTable] = field(default_factory=dict)
    daylight_samples: list[DaylightSample] = field(default_factory=list)
    camera_correction: tuple[tuple[float, ...], ...] | None = None
    light: DisplayLight | None = None
    correction: DisplayCorrection = IDENTITY_CORRECTION
    failure: str | None = None


class SetupRun:
    """One run over its ports (module rules). `run()` does every measured step and returns the
    result in WAITING_FOR_PERSON (or STOPPED, FAILED)."""

    def __init__(self, start: RunStart, *, picture: Picture, meter: Meter, lamps: Lamps, sky: Sky, clock: Clock,
                 progress: Callable[[RunResult], None] = lambda _result: None) -> None:
        self._start = start
        self._picture = picture
        self._meter = meter
        self._lamps = lamps
        self._sky = sky
        self._clock = clock
        self._progress = progress
        self.result = RunResult()
        self._screen: frozenset[int] = frozenset()
        self._noise = 0.0

    # ---- the frame of a run ----

    def run(self) -> RunResult:
        try:
            if not self._meter.present():
                self._skip_all("no-meter")
                self.result.state = RunState.WAITING_FOR_PERSON
                return self.result
            self._picture.set_correction(IDENTITY_CORRECTION)
            for step, body in ((Step.STEADY, self._steady), (Step.LOCATE, self._locate),
                               (Step.SIGNAL_RANGE, self._signal_range), (Step.DISPLAY, self._display),
                               (Step.LAMPS, self._lamps_step), (Step.ADDITIVITY, self._additivity),
                               (Step.TONE, self._tone), (Step.COLOUR, self._colour), (Step.DAYLIGHT, self._daylight)):
                self._check_live()
                self._begin(step)
                outcome = body()
                if self.result.steps[step].state is StepState.RUNNING:
                    self._end(step, StepState.DONE, outcome)
            self.result.state = RunState.WAITING_FOR_PERSON
        except RunStopped:
            self.result.state = RunState.STOPPED
        except PortTimeout as timeout:
            self._fail(f"timeout:{timeout.what}")
        except ValueError as error:
            self._fail(str(error) or "value")
        finally:
            self._show(None, None, wait=False)
            try:
                self._lamps.release()
            except PortTimeout:
                pass
            self._progress(self.result)
        return self.result

    def _fail(self, why: str) -> None:
        running = [s for s, r in self.result.steps.items() if r.state is StepState.RUNNING]
        for step in running:
            self._end(step, StepState.FAILED, why)
        self.result.state = RunState.FAILED
        self.result.failure = why

    def _skip_all(self, why: str) -> None:
        for step in STEPS[:-2]:
            self.result.steps[step] = StepRecord(step, StepState.SKIPPED, why)
        self._progress(self.result)

    def _begin(self, step: Step) -> None:
        self.result.steps[step] = StepRecord(step, StepState.RUNNING)
        self._progress(self.result)

    def _end(self, step: Step, state: StepState, outcome: str | None = None,
             numbers: Mapping[str, float] | None = None) -> None:
        record = self.result.steps[step]
        self.result.steps[step] = replace(record, state=state, outcome=outcome,
                                          numbers=dict(numbers or record.numbers))
        self._progress(self.result)

    def _numbers(self, step: Step, **numbers: float) -> None:
        record = self.result.steps[step]
        self.result.steps[step] = replace(record, numbers={**record.numbers, **numbers})

    def _check_live(self) -> None:
        if not self._picture.still_live():
            raise RunStopped

    def _found(self, part: str, how: How, against: Against, spread: float | None, note: str | None = None) -> None:
        self.result.found[part] = Found(how, against, spread, self._start.run_id, self._clock.now(), note)

    # ---- measuring ----

    def _show(self, pattern: TestPattern | None, level: Level | None, *, wait: bool = True) -> float:
        presented = self._picture.show(pattern, level)
        if wait:
            self._clock.sleep(SETTLE_SECONDS)
        return presented

    def _read(self, after: float) -> MeterReading:
        return self._meter.read_after(after + SETTLE_SECONDS)

    def _measure(self, level: Level, *, raw: bool = True) -> tuple[Xyz, Xyz, MeterReading]:
        """(screen XYZ, card XYZ, the reading) with a patch at `level` on the screen."""
        at = self._show(TestPattern.PATCH_RAW if raw else TestPattern.PATCH, level)
        reading = self._read(at)
        correction = self._start.camera_correction
        return patch(reading, self._screen, correction), patch(reading, self._start.card_cells, correction), reading

    def _y(self, level: Level, *, raw: bool = True) -> float:
        return self._measure(level, raw=raw)[0][1]

    # ---- the steps ----

    def _steady(self) -> str | None:
        for attempt in range(STEADY_RETRIES):
            at = self._show(TestPattern.PATCH_RAW, (255, 255, 255))
            whites: list[float] = []
            cards: list[float] = []
            for _ in range(STEADY_READINGS):
                reading = self._read(at)
                screen = self._screen or _bright_cells(reading)
                whites.append(patch(reading, screen)[1])
                cards.append(patch(reading, self._start.card_cells)[1])
                at = reading.taken_at
                self._clock.sleep(STEADY_SECONDS / STEADY_READINGS)
            judged = steadiness(whites, cards)
            self._numbers(Step.STEADY, screen_spread=judged.screen_spread, room_spread=judged.room_spread)
            self._noise = judged.screen_spread
            if judged.screen_steady:
                return None if judged.room_steady else "room-moving"
            if attempt + 1 < STEADY_RETRIES:
                self._clock.sleep(STEADY_WAIT)
        raise ValueError("display_unsteady")

    def _locate(self) -> str | None:
        white_at = self._show(TestPattern.PATCH_RAW, (255, 255, 255))
        white = self._read(white_at)
        black_at = self._show(TestPattern.PATCH_RAW, (0, 0, 0))
        black = self._read(black_at)
        self._screen = screen_cells(white, black)
        if not self._screen:
            raise ValueError("screen_not_seen")
        if self._screen & self._start.card_cells:
            raise ValueError("card_on_screen")
        self._numbers(Step.LOCATE, screen_cells=float(len(self._screen)))
        return None

    def _signal_range(self) -> str | None:
        black = self._y((0, 0, 0))
        limited = self._y((ds.LIMITED_BLACK,) * 3)
        white = self._y((255, 255, 255))
        verdict = ds.signal_range_verdict(black, limited, white, self._noise * white)
        self._picture.set_signal_range(SignalRange.FULL if verdict == "full" else SignalRange.LIMITED)
        self._found(Part.SIGNAL_RANGE, How.MEASURED, Against.GREY_CARD, None)
        return verdict

    def _display(self) -> str | None:
        offered = self._picture.offered()
        did = []
        if CONTRAST in offered:
            did.append(self._contrast(offered[CONTRAST].maximum))
        if BRIGHTNESS in offered:
            did.append(self._brightness(offered[BRIGHTNESS].maximum))
        if all(code in offered for code in GAINS):
            did.append(self._gains([offered[code] for code in GAINS]))
        black, white = self._y((0, 0, 0)), self._y((255, 255, 255))
        panel = min(PANEL_BLACK_MAX, max(PANEL_BLACK_MIN, black / white if white > 0 else PANEL_BLACK_MAX))
        matched = min(MATCHED_LUX_MAX, max(MATCHED_LUX_MIN, math.pi * white / SHEET_WHITENESS))
        self.result.light = DisplayLight(matched_lux=matched, black=panel)
        self._picture.set_light(self.result.light)
        self._numbers(Step.DISPLAY, panel_black=panel, matched_lux=matched)
        if not did:
            self._found(Part.DISPLAY, How.DEFAULT, Against.NOTHING, None, "not-offered")
            return "not-offered"
        self._found(Part.DISPLAY, How.MEASURED, Against.GREY_CARD, self._noise)
        return ",".join(did)

    def _write(self, code: str, value: int) -> None:
        if self._picture.set_hardware(code, value) is not WriteResult.TAKEN:
            raise ValueError(f"not_taken:{code}")

    def _contrast(self, maximum: int) -> str:
        ok: dict[int, bool] = {}
        low, high = 0, maximum
        for _ in range(ds.CONTRAST_STEPS + 8):
            if low >= high:
                break
            mid = (low + high + 1) // 2
            self._write(CONTRAST, mid)
            black = self._y((0, 0, 0))
            top = {name: (self._y(_channel(index, 245)), self._y(_channel(index, 255)))
                   for index, name in enumerate(tone_fit.CHANNELS)}
            ok[mid] = ds.contrast_ok(top, black)
            low, high = ds.bisect_highest(low, high, ok)
        self._write(CONTRAST, low)
        self._numbers(Step.DISPLAY, contrast=float(low))
        return "contrast"

    def _brightness(self, maximum: int) -> str:
        readings = []
        for i in range(BRIGHTNESS_PROBES):
            value = round(maximum * i / (BRIGHTNESS_PROBES - 1))
            self._write(BRIGHTNESS, value)
            readings.append(ds.BrightnessReading(value, self._y((255, 255, 255)), self._y((0, 0, 0)),
                                                 self._y((ds.NEAR_BLACK,) * 3)))
        chosen = ds.brightness_choice(readings, self._noise * max(r.white for r in readings))
        self._write(BRIGHTNESS, chosen)
        self._numbers(Step.DISPLAY, brightness=float(chosen))
        return "brightness"

    def _gains(self, offered: Sequence) -> str:
        current = [o.value if o.value is not None else o.maximum for o in offered]
        maximum = [o.maximum for o in offered]
        for _ in range(ds.GAIN_STEPS):
            primaries = [self._measure(_channel(index, 255))[0] for index in range(3)]
            if tone_fit.white_error(tone_fit.xyz_sum(primaries)) <= tone_fit.WHITE_TOLERANCE:
                break
            following = list(ds.gains_step(current, maximum, primaries))
            if following == current:
                break
            for code, value in zip(GAINS, following, strict=True):
                self._write(code, value)
            current = following
        self._numbers(Step.DISPLAY, gain_red=float(current[0]), gain_green=float(current[1]),
                      gain_blue=float(current[2]))
        return "gains"

    def _off_reading(self, lights: Sequence[str]) -> lamp_rules.StepReading:
        self._lamps.ask(dict.fromkeys(lights, 0.0))
        screen, card, reading = self._measure((0, 0, 0))
        self._daylight_sample(card, reading)
        return lamp_rules.StepReading(0, self._clock.now(), card, screen[1])

    def _daylight_sample(self, card: Xyz, reading: MeterReading) -> None:
        now = self._clock.now()
        sun = self._sky.sun(now)
        if sun is None:
            return
        elevation, azimuth = sun
        self.result.daylight_samples.append(DaylightSample(now, card, elevation, azimuth, self._sky.cloud()))
        del reading

    def _lamps_step(self) -> str | None:
        lights = self._lamps.lights() if self._start.lamps is None else self._start.lamps
        if not lights:
            self._end(Step.LAMPS, StepState.SKIPPED, "no-lamps")
            return None
        after_dark = 0
        for light in lights:
            self._check_live()
            before = self._off_reading(lights)
            steps = []
            for level in ASK_LEVELS[1:]:
                self._lamps.ask({**dict.fromkeys(lights, 0.0), light: float(level)})
                screen, card, _ = self._measure((0, 0, 0))
                steps.append(lamp_rules.StepReading(level, self._clock.now(), card, screen[1]))
            after = self._off_reading(lights)
            table = lamp_rules.bracketed(light, before, steps, after, noise=self._noise * steps[-1].card[1])
            self.result.lamp_tables[light] = table
            dark = lamp_rules.needs_dark(table)
            after_dark += dark
            self._found(lamp_part(light), How.MEASURED, Against.GREY_CARD, table.spread,
                        CHECK_AFTER_DARK if dark else None)
        self._numbers(Step.LAMPS, lamps=float(len(lights)), after_dark=float(after_dark))
        return "check-after-dark" if after_dark else None

    def _additivity(self) -> str | None:
        tables = self.result.lamp_tables
        if len(tables) < 2:
            self._end(Step.ADDITIVITY, StepState.SKIPPED, "too-few-lamps")
            return None
        lights = tuple(tables)
        worst = 0.0
        for combo in lamp_rules.combinations(lights, lamp_rules.ADDITIVITY_CHECKS, self._start.run_id.int):
            before = self._off_reading(lights)
            self._lamps.ask({**dict.fromkeys(lights, 0.0), **combo})
            _, card, _ = self._measure((0, 0, 0))
            middle = self._clock.now()
            after = self._off_reading(lights)
            t = 0.5 if after.at == before.at else (middle - before.at) / (after.at - before.at)
            daylight = tuple(b + (a - b) * t for b, a in zip(before.card, after.card, strict=True))
            error = lamp_rules.additivity_error(card, lamp_rules.predicted(tables, combo), daylight)  # type: ignore[arg-type]
            worst = max(worst, error)
        self._lamps.release()
        off = worst > lamp_rules.ADDITIVITY_LIMIT
        self._numbers(Step.ADDITIVITY, worst=worst)
        self._found(Part.ROOM, How.MEASURED, Against.GREY_CARD, worst, ADDITIVITY_OFF if off else None)
        return "off" if off else None

    def _tone(self) -> str | None:
        black = self._y((0, 0, 0))
        channels = {name: [self._y(_channel(index, level)) for level in tone_fit.LEVELS]
                    for index, name in enumerate(tone_fit.CHANNELS)}
        primaries = [self._measure(_channel(index, 255))[0] for index in range(3)]
        fitted = tone_fit.fit(tone_fit.LEVELS, channels, black, primaries, noise=self._noise)
        self._numbers(Step.TONE, residual=fitted.residual, white=fitted.white)
        if not fitted.needed:
            self._found(Part.TONE, How.MEASURED, Against.GREY_CARD, fitted.residual, NO_CORRECTION)
            self._found(Part.WHITE, How.MEASURED, Against.GREY_CARD, fitted.white, NO_CORRECTION)
            return NO_CORRECTION
        self.result.correction = DisplayCorrection(tone=fitted.tone, matrix=self.result.correction.matrix)
        self._picture.set_correction(self.result.correction)
        self._found(Part.TONE, How.MEASURED, Against.GREY_CARD, fitted.residual)
        self._found(Part.WHITE, How.MEASURED, Against.GREY_CARD, fitted.white)
        return "corrected"

    def _colour(self) -> str | None:
        readings = {}
        for name, level in (("red", (255, 0, 0)), ("green", (0, 255, 0)), ("blue", (0, 0, 255)),
                            ("white", (255, 255, 255))):
            screen, _, reading = self._measure(level, raw=False)
            if reading.colorimeter is None:
                self._end(Step.COLOUR, StepState.SKIPPED, "no-colorimeter")
                return None
            readings[name] = (screen, reading.colorimeter)
        matrix = colour_fit.colour_matrix(readings["red"][1], readings["green"][1], readings["blue"][1])
        self.result.correction = DisplayCorrection(tone=self.result.correction.tone, matrix=matrix)
        self._picture.set_correction(self.result.correction)
        names = ("red", "green", "blue", "white")
        self.result.camera_correction = colour_fit.camera_correction([readings[n][0] for n in names],
                                                                     [readings[n][1] for n in names])
        self._found(Part.COLOUR, How.COLORIMETER, Against.COLORIMETER, None)
        return None

    def _daylight(self) -> str | None:
        if self._sky.sun(self._clock.now()) is None:
            self._end(Step.DAYLIGHT, StepState.SKIPPED, "no-place")
            return None
        if not self.result.daylight_samples:
            _, card, reading = self._measure((0, 0, 0))
            self._daylight_sample(card, reading)
        sun = learned_sun((*self._start.daylight_before, *self.result.daylight_samples))
        how = How.MEASURED if sun.learned >= DAYLIGHT_BINS_LEARNED else How.LEARNING
        self._found(Part.DAYLIGHT, how, Against.SKY, None)
        last = self.result.daylight_samples[-1]
        self._numbers(Step.DAYLIGHT, bins=float(sun.learned), lux=card_lux(last.card))
        return None if how is How.MEASURED else "learning"


def _channel(index: int, level: int) -> Level:
    values = [0, 0, 0]
    values[index] = level
    return (values[0], values[1], values[2])


def _bright_cells(reading: MeterReading) -> frozenset[int]:
    """Before the screen is located: the brightest tenth of the cells (the white screen)."""
    lit = sorted(range(len(reading.cells)), key=lambda i: -sum(reading.cells[i]))
    return frozenset(lit[: max(1, len(lit) // 10)])
