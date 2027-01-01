"""The pad: where it ends for an eye that judges right, wrong at random, or never satisfied."""
from __future__ import annotations

import random

import pytest

from central.frame_setup.pad import (
    FIRST_STEP,
    ROUGH_PRESSES,
    Closeness,
    enough,
    gone,
    opened,
    opened_grey,
    pressed,
)


def judged(pad, target, noise=0.0, seed=1):
    eye = random.Random(seed)
    while not pad.done:
        pad = pressed(pad, brighter=pad.value < target * (1 + eye.gauss(0, noise)))
        assert pad.presses < 60
    return pad


@pytest.mark.parametrize("target", [3.0, 20.0, 75.0, 180.0])
def test_a_good_eye_lands_within_the_smallest_step_in_about_a_dozen_presses(target):
    pad = judged(opened(60, 900), target)
    assert pad.kept == pytest.approx(target, rel=.05) and pad.closeness is Closeness.CLOSE
    assert pad.presses <= ROUGH_PRESSES


def test_dimmer_at_the_screens_own_black_ends_the_pad():
    pad = judged(opened(60, 900, bottom=.7), .1)
    assert pad.kept == .7 and pad.closeness is Closeness.ROUGH and pad.presses < 20


def test_an_unsure_eye_lands_near_and_a_long_one_is_marked_rough():
    kept = [judged(opened(60, 900), 75, noise=.05, seed=seed).kept / 75 for seed in range(60)]
    assert sum(kept) / len(kept) == pytest.approx(1, abs=.03)
    assert max(kept) < 1.2 and min(kept) > .8
    assert judged(opened(60, 90000), 80000).closeness is Closeness.ROUGH


def test_a_card_brighter_than_the_screen_can_go_ends_at_full():
    pad = judged(opened(200, 300), 1000)
    assert (pad.kept, pad.closeness) == (300, Closeness.BEYOND)


def test_the_first_press_is_a_clear_one_and_an_ended_pad_takes_no_press():
    pad = opened(100, 900)
    assert pressed(pad, brighter=True).value == pytest.approx(40 * (1 + FIRST_STEP))
    ended = gone(opened_grey(.5))
    assert ended.kept == ended.value and pressed(ended, brighter=True) == ended


def test_close_enough_is_rough_until_the_steps_are_small():
    pad = opened(60, 900)
    assert enough(pad).kept == pad.value and enough(pad).closeness is Closeness.ROUGH
    for brighter in (True, False, True, False):
        pad = pressed(pad, brighter=brighter)
    assert enough(pad).closeness is Closeness.CLOSE and enough(enough(pad)) == enough(pad)
