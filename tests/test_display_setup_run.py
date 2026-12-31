"""The setup run end to end on the simulated display, room and meter (decision 0041), and the rules it
is built from (central/display_setup/). Pure: no database, no Pi."""
from __future__ import annotations

import dataclasses
import math
import uuid

import pytest

from central.display_setup import daylight, lamps, tone
from central.display_setup.colour import colour_matrix
from central.display_setup.display_settings import (
    BrightnessReading,
    brightness_choice,
    signal_range_verdict,
)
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
    StepState,
    lamp_part,
)
from central.display_setup.run import RunStart, SetupRun
from central.display_setup.simulated import (
    CARD,
    Lamp,
    SimulatedDisplay,
    SimulatedWorld,
    neutral_world,
)
from central.display_setup.status import CHECK_AFTER_DARK, NO_CORRECTION, setup_status
from contracts.display_correction import IDENTITY_CORRECTION, IDENTITY_MATRIX
from contracts.display_curve import display_decoded
from contracts.node_picture import SignalRange
from contracts.tuning import TestPattern

CHEAP = SimulatedDisplay(exponents=(2.0, 2.4, 2.6), values={"10": 50, "12": 90, "16": 100, "18": 90, "1A": 80})


def run(world: SimulatedWorld, **start):
    begun = RunStart(uuid.UUID(int=42), CARD, **start)
    return SetupRun(begun, picture=world.picture(), meter=world.meter(), lamps=world.lamp_port(),
                    sky=world.sky(), clock=world.clock()).run()


def grey_error(world: SimulatedWorld) -> float:
    """The largest error, as a share of white, of greys through Photo Wall's steps (the correction
    applied) against sRGB, measured on the simulated panel."""
    white = world.display.light_of((1.0, 1.0, 1.0))[1]
    black = world.display.light_of((0.0, 0.0, 0.0))[1]
    worst = 0.0
    for code in range(0, 256, 15):
        world.pattern = (TestPattern.PATCH, (code, code, code))
        y = world._screen_xyz()[1]     # noqa: SLF001 - the simulated panel's own truth
        worst = max(worst, abs((y - black) / (white - black) - display_decoded(code / 255)))
    return worst


def test_a_good_display_needs_no_software_and_says_so():
    """Owner, 2026-12-16: "a high quality display hopefully doesnt need any software calibrations"."""
    world = neutral_world()
    result = run(world)
    assert result.state is RunState.WAITING_FOR_PERSON
    assert result.correction == IDENTITY_CORRECTION
    assert result.found[Part.TONE].note == NO_CORRECTION
    assert setup_status(result.found).display_corrected is False


def test_a_cheap_display_is_set_first_then_corrected_to_the_curve():
    world = neutral_world(display=dataclasses.replace(CHEAP, values=dict(CHEAP.values)))
    before = grey_error(world)
    result = run(world)
    assert result.state is RunState.WAITING_FOR_PERSON
    assert result.steps[Step.DISPLAY].outcome == "contrast,brightness,gains"
    assert world.display.values["12"] <= 70            # contrast no longer clips
    assert result.correction.tone != IDENTITY_CORRECTION.tone
    assert before > 0.05 and grey_error(world) < 0.01   # validation: about 0.2 %, with dither


def test_a_display_that_crushes_the_bottom_gets_the_limited_range():
    world = neutral_world(display=dataclasses.replace(SimulatedDisplay(), expects_limited=True))
    result = run(world)
    assert result.steps[Step.SIGNAL_RANGE].outcome == "limited"
    assert world.display.signal_range is SignalRange.LIMITED


def test_a_black_level_brightness_is_kept_where_black_stays_black():
    world = neutral_world(display=dataclasses.replace(SimulatedDisplay(), backlight_brightness=False))
    run(world)
    assert world.display.values["10"] <= 75


def test_a_backlight_brightness_is_kept_brightest():
    """0028 R7: configured "for the maximum lighting scenario so that the software can artificially dim"."""
    world = neutral_world()
    run(world)
    assert world.display.values["10"] == 100


def test_a_display_that_offers_nothing_is_left_as_it_is():
    world = neutral_world(display=dataclasses.replace(SimulatedDisplay(), ddc=False))
    result = run(world)
    assert result.steps[Step.DISPLAY].outcome == "not-offered"
    assert result.found[Part.DISPLAY].how is How.DEFAULT


def test_each_lamp_is_learned_alone_within_its_bracket_even_as_daylight_drifts():
    world = neutral_world(daylight=40.0, daylight_drift=0.01)
    result = run(world)
    for name, lamp in world.lamps.items():
        table = result.lamp_tables[name]
        truth = [y * 0.18 / math.pi for y in lamp.table]
        for got, want in zip((c[1] for c in table.card), truth, strict=True):
            assert got == pytest.approx(want, rel=0.03, abs=0.02)
        assert result.found[lamp_part(name)].how is How.MEASURED


def test_a_dim_lamp_against_bright_drifting_daylight_is_checked_after_dark():
    world = neutral_world(lamps={"candle": Lamp((0.0, 0.5, 1.0, 1.5, 2.0), (1.1, 0.4))},
                          daylight=400.0, daylight_drift=0.3)
    result = run(world)
    assert result.found[lamp_part("candle")].note == CHECK_AFTER_DARK
    assert setup_status(result.found).lamps_after_dark == 1


def test_light_that_does_not_add_is_caught_by_the_additivity_check():
    result = run(neutral_world(nonadditive=0.10))
    assert result.steps[Step.ADDITIVITY].outcome == "off"
    assert setup_status(result.found).additivity_off


def test_lamps_are_put_back_as_they_were():
    world = neutral_world(lamp_levels={"overheads": 60.0})
    run(world)
    assert world.lamp_levels == {"overheads": 60.0}


def test_exact_colour_fits_a_matrix_when_a_colorimeter_is_there():
    wide = SimulatedDisplay(primaries=((48.0, 23.0, 0.5), (27.0, 69.0, 7.0), (20.0, 8.0, 101.0)))
    result = run(neutral_world(display=wide, colorimeter=True))
    assert result.correction.matrix != IDENTITY_MATRIX
    assert result.found[Part.COLOUR].how is How.COLORIMETER
    assert result.camera_correction is not None
    assert setup_status(result.found).how == "colorimeter"


def test_without_a_meter_the_measured_steps_are_skipped():
    world = neutral_world()

    class NoMeter:
        def present(self):
            return False

        def read_after(self, at):
            raise AssertionError

    begun = RunStart(uuid.uuid4(), CARD)
    result = SetupRun(begun, picture=world.picture(), meter=NoMeter(), lamps=world.lamp_port(),
                      sky=world.sky(), clock=world.clock()).run()
    assert result.state is RunState.WAITING_FOR_PERSON
    assert all(result.steps[s].state is StepState.SKIPPED for s in (Step.STEADY, Step.TONE, Step.LAMPS))


def test_a_session_that_ends_stops_the_run_and_puts_the_lamps_back():
    world = neutral_world(lamp_levels={})
    picture = world.picture()

    class Ending(type(picture)):
        calls = 0

        def still_live(self):
            Ending.calls += 1
            return Ending.calls < 4
    result = SetupRun(RunStart(uuid.uuid4(), CARD), picture=Ending(world), meter=world.meter(),
                      lamps=world.lamp_port(), sky=world.sky(), clock=world.clock()).run()
    assert result.state is RunState.STOPPED
    assert world.lamp_levels == {}


def test_a_card_on_the_screen_is_refused():
    world = neutral_world()
    begun = RunStart(uuid.uuid4(), frozenset({8 * 24 + 10}))
    result = SetupRun(begun, picture=world.picture(), meter=world.meter(), lamps=world.lamp_port(),
                      sky=world.sky(), clock=world.clock()).run()
    assert result.state is RunState.FAILED and result.failure == "card_on_screen"


# ---- the rules ----

def test_a_lamp_table_is_its_share_at_each_level():
    table = LampTable("a", ASK_LEVELS, ((0, 0, 0), (1, 10, 1), (2, 30, 2), (3, 60, 3), (4, 100, 4)), 0.0, 0.0)
    assert table.share(0) == 0 and table.share(100) == 1
    assert table.share(50) == pytest.approx(0.3)
    assert table.share(62.5) == pytest.approx(0.45)
    assert lamps.predicted({"a": table}, {"a": 50.0})[1] == pytest.approx(30)


def test_a_bracket_cancels_a_straight_drift():
    before = lamps.StepReading(0, 0.0, (10.0, 10.0, 10.0), 0.1)
    steps = [lamps.StepReading(level, float(i + 1), (10.0 + (i + 1) + level, 10.0 + (i + 1) + level,
                                                     10.0 + (i + 1) + level), 0.1)
             for i, level in enumerate(ASK_LEVELS[1:])]
    after = lamps.StepReading(0, 5.0, (15.0, 15.0, 15.0), 0.1)
    table = lamps.bracketed("a", before, steps, after)
    assert [round(c[1], 6) for c in table.card] == [0, 25, 50, 75, 100]
    assert table.spread == pytest.approx(0.05)


def test_the_tone_fit_is_identity_on_a_panel_that_follows_the_curve_and_inverts_a_power_law():
    levels = tone.LEVELS
    follows = [display_decoded(v / 255) for v in levels]
    primaries = ((41.24, 21.26, 1.93), (35.76, 71.52, 11.92), (18.05, 7.22, 95.05))
    fitted = tone.fit(levels, {"red": follows, "green": follows, "blue": follows}, 0.0, primaries)
    assert not fitted.needed and fitted.tone == IDENTITY_CORRECTION.tone
    power = [(v / 255) ** 2.6 for v in levels]
    fitted = tone.fit(levels, {"red": power, "green": power, "blue": power}, 0.0, primaries)
    assert fitted.needed
    for k in (8, 16, 24):
        drive = fitted.tone[0][k] / 65535
        assert drive ** 2.6 == pytest.approx(display_decoded(k / 32), abs=0.01)


def test_the_signal_range_verdict_and_the_brightness_rule():
    assert signal_range_verdict(0.1, 1.6, 300.0, 0.0) == "full"      # code 16 is 0.5 % of white
    assert signal_range_verdict(0.1, 0.1, 300.0, 0.0) == "limited"
    backlight = [BrightnessReading(v, 100.0 + 2 * v, (100.0 + 2 * v) / 1000, (100.0 + 2 * v) / 300) for v in (0, 50, 100)]
    assert brightness_choice(backlight, 0.0) == 100
    lifting = [BrightnessReading(v, 300.0, 0.3 + 0.01 * v, 1.0) for v in (0, 50, 100)]
    assert brightness_choice(lifting, 0.0) == 0


def test_the_colour_matrix_keeps_white_and_is_identity_on_srgb_primaries():
    srgb = ((41.24, 21.26, 1.93), (35.76, 71.52, 11.92), (18.05, 7.22, 95.05))
    m = colour_matrix(*srgb)
    assert m == pytest.approx(IDENTITY_MATRIX, abs=1e-3)
    wide = colour_matrix((48.0, 23.0, 0.5), (27.0, 69.0, 7.0), (20.0, 8.0, 101.0))
    for r in range(3):
        assert sum(wide[r * 3:r * 3 + 3]) == pytest.approx(1.0)


def test_the_sun_is_where_noaa_puts_it():
    # 2026-06-21 17:00 UTC near Boston (42.36 N, 71.06 W): local solar noon, about 71 degrees up, south.
    elevation, azimuth = daylight.sun_position(42.36, -71.06, 1782061200.0)
    assert elevation == pytest.approx(71, abs=1.5)
    assert azimuth == pytest.approx(180, abs=12)
    assert daylight.sun_position(42.36, -71.06, 1782061200.0 + 12 * 3600)[0] < 0


def sample(at, elevation, azimuth, lux, cloud):
    y = lux * 0.18 / math.pi
    return DaylightSample(at, (y * 0.95, y, y * 1.09), elevation, azimuth, cloud)


def test_the_virtual_sun_learns_only_from_clear_samples_and_carries_a_spread():
    gain = 0.02
    clear = [sample(i, 40, 180, gain * daylight.clear_sky_lux(40), 0.0) for i in range(3)]
    cloudy = [sample(10 + i, 40, 180, gain * daylight.clear_sky_lux(40) * 0.3, 0.9) for i in range(5)]
    sun = daylight.learned(clear + cloudy)
    assert sun.learned == 1 and len(sun.gains[daylight.bin_of(40, 180)]) == 3
    now = daylight.estimate(sun, 40, 180, 0.0)
    assert now.lux == pytest.approx(gain * daylight.clear_sky_lux(40), rel=0.01)
    assert now.spread == pytest.approx(daylight.WITH_WEATHER_STOPS, abs=0.01)
    blind = daylight.estimate(sun, 40, 180, None)
    assert blind.spread == pytest.approx(daylight.WITHOUT_WEATHER_STOPS, abs=0.01)
    assert daylight.estimate(daylight.VirtualSun({}), 40, 180, 0.0).spread == math.inf
    assert daylight.shrunk(daylight.estimate(daylight.VirtualSun({}), 40, 180, 0.0)) is None


def test_the_shrink_pulls_a_wild_guess_toward_the_typical():
    sure = daylight.Estimate(1000.0, 0.0, 400.0)
    wild = daylight.Estimate(1000.0, 3.0, 400.0)
    assert daylight.shrunk(sure) == pytest.approx(1000.0)
    assert 400.0 < daylight.shrunk(wild) < 430.0


def test_the_status_reads_the_records_alone():
    run_id = uuid.uuid4()
    found = {Part.TONE: Found(How.MEASURED, Against.GREY_CARD, 0.001, run_id, 5.0, NO_CORRECTION),
             lamp_part("a"): Found(How.MEASURED, Against.GREY_CARD, 0.01, run_id, 6.0),
             lamp_part("b"): Found(How.MEASURED, Against.GREY_CARD, 0.2, run_id, 6.0, CHECK_AFTER_DARK),
             Part.DAYLIGHT: Found(How.LEARNING, Against.SKY, None, run_id, 7.0)}
    status = setup_status(found)
    assert (status.how, status.display_corrected, status.lamps_learned, status.lamps_after_dark, status.daylight,
            status.set_at) == ("measured", False, 2, 1, "learning", 7.0)
    assert setup_status({}).how == "not-set-up"
