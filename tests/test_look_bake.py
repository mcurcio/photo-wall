"""What a baked look is read for (decision 0047, player/look_bake.py): the curve table's own error is
never judged smaller than it is, and even light needs no map. Pure; the textures' pixels are held to
the reference in tests/native_fit_pass_harness.py. And the bench's cases (scripts/render_bench/
look_cost.py)."""
from __future__ import annotations

import random

import pytest

from contracts.display_correction import (
    IDENTITY_CORRECTION,
    IDENTITY_MATRIX,
    TONE_KNOTS,
    TONE_MAX,
    DisplayCorrection,
)
from contracts.frame_lighting import (
    AT_FULL,
    SHEET_WHITENESS,
    FarLight,
    FrameLighting,
    Paper,
    WashLight,
)
from contracts.node_frame import PictureOperations
from contracts.node_picture import DisplayLight
from contracts.photo_crop import CENTRED
from contracts.room_light import FixedEntry, KelvinColour, RoomLightsDocument
from player.fit_pass import FitRequest, FitSource
from player.geometry import display_curve, irradiance, picture_lights
from player.look_bake import CURVE_SIZE, CURVE_TOLERANCE, curve_error, even_share
from scripts.render_bench.look_cost import FRAME_SECONDS, Case, cases, report, soaks

ROOM = RoomLightsDocument(change=1, lights={"room": FixedEntry(colour=KelvinColour(kelvin=3000))})
WASH = WashLight(light="room", lux=200, reference=AT_FULL)
FAR = FarLight(light="room", lux=300, reference=AT_FULL, from_degrees=20, steep_degrees=30, softness_degrees=20)


def operations(contrast=1.0, gamma=1.0, tone=None) -> PictureOperations:
    correction = IDENTITY_CORRECTION if tone is None else DisplayCorrection(tone=(tone,) * 3, matrix=IDENTITY_MATRIX)
    return PictureOperations("screen", 1, (1.0, 1.0, 1.0), contrast, gamma, DisplayLight(250, .01), correction=correction)


def true_error(settings: PictureOperations) -> float:
    """The table's error found by looking inside every one of its steps, in levels of 256."""
    last = CURVE_SIZE - 1
    entries = [display_curve((i / last) ** 2, 0, settings) for i in range(CURVE_SIZE)]
    return 255 * max(abs(display_curve(((i + share) / last) ** 2, 0, settings)
                         - (entries[i] + (entries[i + 1] - entries[i]) * share))
                     for i in range(last) for share in (.12, .5, .88))


def test_the_tables_error_is_never_judged_smaller_than_it_is():
    draw = random.Random(47)
    steep = tuple(sorted([0, TONE_MAX, *(draw.randrange(TONE_MAX) for _ in range(TONE_KNOTS - 2))]))
    for settings in (operations(), operations(1.2, .9), operations(2.0, .5), operations(1.6, .5),
                     operations(.4, 2.0), operations(1.904, .5),
                     operations(1.1, 1.1, steep)):
        assert true_error(settings) <= max(curve_error(settings), .05) + .05, settings


@pytest.mark.parametrize("settings, good", [
    (operations(), True), (operations(1.3, .8), True), (operations(.7, 1.25), True), (operations(0), True),
    (operations(1.6, .5), False)])
def test_ordinary_settings_read_the_table_and_extreme_ones_do_not(settings, good):
    assert (curve_error(settings) <= CURVE_TOLERANCE) is good


def request(*lights) -> FitRequest:
    lighting = FrameLighting(mat_depth_mm=5, paper=Paper(whiteness=0.8, ink_density=1.8), lights=lights)
    settings = operations()
    return FitRequest(FitSource(1, True, (1920, 1080), "bt709", False), CENTRED, 4 / 3, (800, 600), 0, settings,
                      picture_lights(lighting, ROOM, (400, 300), settings.light), None)


def test_even_light_is_one_colour_and_any_other_light_needs_a_map():
    even = request(WASH)
    expected = [value * 0.8 / (SHEET_WHITENESS * 250) for value in irradiance(even.lights, .3, .7)]
    assert even_share(even) == pytest.approx(expected)
    assert even_share(request()) == (0, 0, 0)
    assert even_share(request(WASH, FAR)) is None


def test_the_bench_measures_every_light_count_both_ways_and_two_videos():
    measured = list(cases((2995, 2140)))
    for size in ((1920, 1080), (2995, 2140)):
        assert {(c.lights, c.baked) for c in measured if c.size == size and c.videos == 1 and c.corrected} == {
            (lights, baked) for lights in (1, 2, 3, 4) for baked in (False, True)}
        assert any(c.changing for c in measured if c.size == size)
        assert any(c.videos == 2 and c.baked for c in measured if c.size == size)


def test_the_bench_judges_its_slowest_frames():
    case = Case((1920, 1080), 1, True, True, 1)
    assert report(case, [.01] * 100)["keeps_30"]
    assert not report(case, [.01] * 90 + [FRAME_SECONDS * 1.1] * 10)["keeps_30"]


def test_the_heat_run_plays_the_exact_look_on_both_sides_of_the_baked_one():
    for size in ((1920, 1080), (2995, 2140)):
        assert [case.baked for case in soaks((2995, 2140)) if case.size == size] == [False, True, False]
