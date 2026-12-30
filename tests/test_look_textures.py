"""The look's rules that are no pixel's (decision 0047): the light maps hold every light a Frame may
have, and the picture's black lies on one of the colour table's points. What the look draws is held to
player/geometry.py in tests/native_fit_pass_harness.py. And the bench's cases (scripts/render_bench/
look_cost.py)."""
from __future__ import annotations

import pytest

from contracts.frame_lighting import FRAME_LIGHTS_MAX
from player.geometry import decode_channel
from player.look_shader import MAP_LIGHTS, POWERS, SUM_MAPS, TABLE_SIZE, print_curve
from player.look_textures import MAPS_KEPT, SUMS_KEPT, TABLES_KEPT
from scripts.render_bench.look_cost import FRAME_SECONDS, MOVES, Case, cases, report, soaks

LARGE = (2995, 2140)


def test_the_maps_hold_every_light_a_frame_may_have():
    assert SUM_MAPS * MAP_LIGHTS == FRAME_LIGHTS_MAX == 16


@pytest.mark.parametrize("video", [False, True])
def test_the_print_curve_follows_the_print_and_never_jumps(video):
    """Its black, middle and white are the print's own where the power allows; black lies on a point
    of the table; and a slightly darker ink is a slightly different curve."""
    last = None
    for step in range(50, 501):
        ink = 10 ** -(step / 100)
        curve = print_curve(ink, video)
        assert POWERS[0] <= curve.power <= POWERS[1] and curve.start == pytest.approx(ink ** curve.power)
        scale, offset = curve.place
        assert (curve.start * scale + offset) * TABLE_SIZE == pytest.approx(curve.point + .5)
        assert (scale + offset) * TABLE_SIZE == pytest.approx(TABLE_SIZE - .5)
        assert offset * TABLE_SIZE > .5 - 1e-6           # no light at all is in the table
        if POWERS[0] + .001 < curve.power < POWERS[1] - .001:
            shown = (curve.start + (1 - curve.start) * .4) ** (1 / curve.power)
            assert shown == pytest.approx(ink + (1 - ink) * decode_channel(.4, video), rel=1e-4)
        if last is not None:
            assert abs(curve.start - last.start) < .02 and abs(curve.power - last.power) < .01
        last = curve


def test_the_bench_measures_one_light_to_the_most_two_videos_and_lights_that_change():
    measured = list(cases(LARGE))
    for size in ((1920, 1080), LARGE):
        here = [case for case in measured if case.size == size]
        assert {1, FRAME_LIGHTS_MAX} <= {case.lights for case in here if case.videos == 1}
        assert any(case.changing for case in here) and any(case.moved for case in here)
        assert any(case.videos == 2 for case in here)
    assert {case.size for case in soaks(LARGE)} == {(1920, 1080), LARGE}


def test_the_benchs_dragged_light_is_never_one_the_player_has_kept():
    assert MOVES > max(MAPS_KEPT, SUMS_KEPT, TABLES_KEPT)


def test_the_bench_judges_its_slowest_frames():
    case = Case((1920, 1080), 1)
    assert report(case, [.01] * 100)["keeps_30"]
    assert not report(case, [.01] * 90 + [FRAME_SECONDS * 1.1] * 10)["keeps_30"]
