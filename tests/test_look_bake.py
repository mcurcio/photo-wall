"""What a baked look is read for (decision 0047, player/look_bake.py): the curve table's own error is
never judged smaller than it is, and even light needs no map. Pure; the textures' pixels are held to
the reference in tests/native_fit_pass_harness.py. And the bench's cases (scripts/render_bench/
look_cost.py)."""
from __future__ import annotations

import math
import random
from dataclasses import replace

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
from player.geometry import NO_LIGHT, LitLight, _reached, display_curve, irradiance, picture_lights
from player.look_bake import (
    CURVE_SIZES,
    CURVE_TOLERANCE,
    curve_error,
    curve_size,
    is_even,
    light_shares,
    shadow_edges,
)
from scripts.render_bench.look_cost import FRAME_SECONDS, Case, cases, report, soaks

ROOM = RoomLightsDocument(change=1, lights={"room": FixedEntry(colour=KelvinColour(kelvin=3000))})
WASH = WashLight(light="room", lux=200, reference=AT_FULL)
FAR = FarLight(light="room", lux=300, reference=AT_FULL, from_degrees=20, steep_degrees=30, softness_degrees=20)


def operations(contrast=1.0, gamma=1.0, tone=None) -> PictureOperations:
    correction = IDENTITY_CORRECTION if tone is None else DisplayCorrection(tone=(tone,) * 3, matrix=IDENTITY_MATRIX)
    return PictureOperations("screen", 1, (1.0, 1.0, 1.0), contrast, gamma, DisplayLight(250, .01), correction=correction)


def true_error(settings: PictureOperations, size: int) -> float:
    """A table's error found by looking inside every one of its steps, in levels of 256."""
    last, worst = size - 1, 0.0
    for channel in range(3):
        entries = [display_curve((i / last) ** 2, channel, settings) for i in range(size)]
        worst = max(worst, *(abs(display_curve(((i + share) / last) ** 2, channel, settings)
                                 - (entries[i] + (entries[i + 1] - entries[i]) * share))
                             for i in range(last) for share in (.12, .5, .88)))
    return 255 * worst


STEEP = tuple(sorted([0, TONE_MAX, *(random.Random(47).randrange(TONE_MAX) for _ in range(TONE_KNOTS - 2))]))
WARM = tuple(round(TONE_MAX * (k / (TONE_KNOTS - 1)) ** 1.15) for k in range(TONE_KNOTS))


@pytest.mark.parametrize("settings", [
    operations(), operations(.9), operations(1.2, .9), operations(2.0, .5), operations(1.6, .5), operations(.4, 2.0),
    operations(1.904, .5), operations(1.1, 1.1, STEEP), operations(.9, 1.0, WARM)])
def test_a_tables_error_is_never_judged_smaller_than_it_is(settings):
    for size in CURVE_SIZES[:2]:
        assert true_error(settings, size) <= max(curve_error(settings, size), .05) + .05, size


@pytest.mark.parametrize("settings, size", [
    (operations(), 256), (operations(.9), 256), (operations(0), 256), (operations(.9, 1.0, WARM), 256),
    (operations(1.3, .8), 4096), (operations(1.6, .5), None)])
def test_the_smallest_table_that_is_good_enough_is_chosen(settings, size):
    assert curve_size(settings) == size
    assert size is None or curve_error(settings, size) <= CURVE_TOLERANCE


# What the paper (whiteness .8, ink 1.8) and the panel (matched light 250, black .01) make of a lux.
GAIN = 0.8 * (1 - 10 ** -1.8) / (SHEET_WHITENESS * 250 * (1 - .01))


def request(*lights) -> FitRequest:
    lighting = FrameLighting(mat_depth_mm=5, paper=Paper(whiteness=0.8, ink_density=1.8), lights=lights)
    settings = operations()
    return FitRequest(FitSource(1, True, (1920, 1080), "bt709", False), CENTRED, 4 / 3, (800, 600), 0, settings,
                      picture_lights(lighting, ROOM, (400, 300), settings.light), None)


def test_even_light_is_one_colour_and_any_other_light_needs_a_map():
    even = request(WASH)
    expected = [value * GAIN for value in irradiance(even.lights, .3, .7)]
    washes, placed = light_shares(even)
    assert is_even(even.lights) and washes == pytest.approx(expected) and placed == ()
    assert is_even(request().lights) and light_shares(request()) == ((0, 0, 0), ())
    assert not is_even(request(WASH, FAR).lights)


def test_a_lamp_that_is_off_keeps_its_place_and_its_map():
    """What the map is drawn from does not change with the room's light, so no lamp needs a new one."""
    lamp = FAR.model_copy(update={"light": "lamp"})
    lighting = FrameLighting(mat_depth_mm=5, paper=Paper(whiteness=0.8, ink_density=1.8), lights=(WASH, lamp))
    off = request(WASH)
    room = ROOM.model_copy(update={"lights": {**ROOM.lights, "lamp": FixedEntry(colour=KelvinColour(kelvin=2700))}})
    dark, lit = (replace(off, lights=picture_lights(lighting, document, (400, 300), off.operations.light))
                 for document in (ROOM, room))
    assert is_even(dark.lights) and not is_even(lit.lights)
    assert dark.lights.placed == lit.lights.placed != ()
    assert light_shares(dark)[1] == ((0, 0, 0),)
    washes, (share,) = light_shares(lit)
    middle = irradiance(lit.lights, .5, .5)                 # a far light reaches the middle in full
    assert [wash + part for wash, part in zip(washes, share, strict=True)] == pytest.approx(
        [value * GAIN for value in middle])


@pytest.mark.parametrize("seed", range(40))
def test_a_mats_shadow_is_two_lines_and_a_smoothstep(seed):
    """`shadow_edges` against the reference, for a light anywhere: above, beside, in front of the Frame."""
    draw = random.Random(seed)
    size, depth = (draw.uniform(200, 1300), draw.uniform(200, 900)), draw.uniform(0, 20)
    if seed % 2:
        turn = math.radians(draw.choice((0, 90, 180, 270, draw.uniform(0, 360))))
        dark = draw.uniform(0, 60)
        light = LitLight("far", NO_LIGHT, toward=(math.sin(turn), -math.cos(turn)),
                         band_mm=(dark, dark + draw.choice((0, 1, 30))))
    else:
        light = LitLight("close", NO_LIGHT, beam=(.1, .2), position_mm=(
            draw.uniform(-1500, 1500), draw.uniform(-1500, 1500), draw.uniform(21, 900)))
    (across, start_x), (down, start_y) = shadow_edges(light, size, depth)
    for _ in range(400):
        u, v = draw.random(), draw.random()
        t = max(0.0, min(1.0, across * u + start_x, down * v + start_y))
        assert t * t * (3 - 2 * t) == pytest.approx(_reached(light, (u * size[0], v * size[1]), size, depth), abs=1e-6)


def test_a_lamp_within_the_mats_depth_has_no_such_shadow():
    assert shadow_edges(LitLight("close", NO_LIGHT, position_mm=(0, 0, 8)), (400, 300), 8) is None


def test_the_bench_measures_every_light_count_both_ways_and_two_videos():
    measured = list(cases((2995, 2140)))
    for size in ((1920, 1080), (2995, 2140)):
        assert {(c.lights, c.baked) for c in measured if c.size == size and c.videos == 1 and c.corrected} == {
            (lights, baked) for lights in (1, 2, 3, 4) for baked in (False, True)}
        assert any(c.changing for c in measured if c.size == size)
        assert any(c.moved for c in measured if c.size == size)
        assert any(c.videos == 2 and c.baked for c in measured if c.size == size)


def test_the_bench_judges_its_slowest_frames():
    case = Case((1920, 1080), 1, True, True, 1)
    assert report(case, [.01] * 100)["keeps_30"]
    assert not report(case, [.01] * 90 + [FRAME_SECONDS * 1.1] * 10)["keeps_30"]


def test_the_heat_run_plays_the_exact_look_on_both_sides_of_the_baked_one():
    for size in ((1920, 1080), (2995, 2140)):
        assert [case.baked for case in soaks((2995, 2140)) if case.size == size] == [False, True, False]
