"""The look's rules that are no pixel's (decision 0047): the light maps hold every light a Frame may
have, and the picture's black lies on one of the colour table's points. What the look draws is held to
player/geometry.py in tests/native_fit_pass_harness.py. And the bench's cases (scripts/render_bench/
look_cost.py)."""
from __future__ import annotations

import pytest

from contracts.frame_lighting import FRAME_LIGHTS_MAX, INK_DENSITY_MAX, INK_DENSITY_MIN
from player.look_shader import LIGHT_POWER, MAP_LIGHTS, SUM_MAPS, TABLE_SIZE, ink_start
from scripts.render_bench.look_cost import FRAME_SECONDS, Case, cases, report, soaks

LARGE = (2995, 2140)


def test_the_maps_hold_every_light_a_frame_may_have():
    assert SUM_MAPS * MAP_LIGHTS == FRAME_LIGHTS_MAX == 16


@pytest.mark.parametrize("density", [INK_DENSITY_MIN, 1.6, 1.8, 2.0, 2.3, INK_DENSITY_MAX])
def test_the_pictures_black_is_a_point_of_the_table_near_its_own(density):
    ink = 10 ** -density
    point = ink_start(ink) * (TABLE_SIZE - 1)
    assert point == int(point) and 1 <= point < TABLE_SIZE - 1
    assert abs(ink_start(ink) - ink ** LIGHT_POWER) <= 1 / (TABLE_SIZE - 1)


def test_the_bench_measures_one_light_to_the_most_two_videos_and_lights_that_change():
    measured = list(cases(LARGE))
    for size in ((1920, 1080), LARGE):
        here = [case for case in measured if case.size == size]
        assert {1, FRAME_LIGHTS_MAX} <= {case.lights for case in here if case.videos == 1}
        assert any(case.changing for case in here) and any(case.moved for case in here)
        assert any(case.videos == 2 for case in here)
    assert {case.size for case in soaks(LARGE)} == {(1920, 1080), LARGE}


def test_the_bench_judges_its_slowest_frames():
    case = Case((1920, 1080), 1)
    assert report(case, [.01] * 100)["keeps_30"]
    assert not report(case, [.01] * 90 + [FRAME_SECONDS * 1.1] * 10)["keeps_30"]
