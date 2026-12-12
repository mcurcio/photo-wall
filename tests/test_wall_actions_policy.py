"""What may be asked of a Frame's photo now (decision 0036, As built: slice 3;
central/wall_actions/policy.py): one rule for Home's menu (`asks`) and every command (`refusal`)."""

from __future__ import annotations

from typing import get_args
from uuid import UUID

import pytest

from central.wall_actions.model import CurrentPhoto, FrameNow, Pause, WallActionRefusal, WallAsk
from central.wall_actions.policy import asks, cut_anchor, pause_until, refusal, successor_id

R = WallActionRefusal
PHOTO = CurrentPhoto(assignment_id="assignment-1", asset_id="asset-1", run_id="run-1", start=0, end=60, secured=False)
PAUSE = Pause(pause_id=UUID(int=1), frame_ids=("hall",), held=(), started_at=10, ends_at=100,
              by="person:op_abcdefghijklmnop")


def frame(**facts) -> FrameNow:
    return FrameNow(frame_id="hall", **facts)


SHOWING = frame(photo=PHOTO, previous="asset-0")
# Each case: the Frame's facts, then each ask's refusal (None: accepted). The order is the rule's:
# nothing planned (or continuing) before resting, resting before paused, paused before secured.
CASES = [
    ("showing", SHOWING, {"skip": None, "previous": None, "pause": None, "carry-on": R.NOT_PAUSED, "never-show": None}),
    ("nothing planned", frame(), {"skip": R.NOTHING_PLANNED, "previous": R.NOTHING_PLANNED,
                                  "pause": R.NOTHING_PLANNED, "carry-on": R.NOT_PAUSED,
                                  "never-show": R.NOTHING_PLANNED}),
    ("continuing", frame(continuing=True, dark=True), {"skip": R.CONTINUING, "previous": R.CONTINUING,
                                                      "pause": R.CONTINUING, "carry-on": R.NOT_PAUSED,
                                                      "never-show": R.CONTINUING}),
    ("resting, paused", frame(photo=PHOTO, dark=True, pause=PAUSE), {
        "skip": R.RESTING, "previous": R.RESTING, "pause": R.RESTING, "carry-on": None, "never-show": R.RESTING}),
    ("paused and hand-placed", frame(photo=PHOTO.model_copy(update={"secured": True}), pause=PAUSE), {
        "skip": R.PAUSED, "previous": R.PAUSED, "pause": R.PAUSED, "carry-on": None, "never-show": None}),
    ("hand-placed", frame(photo=PHOTO.model_copy(update={"secured": True})), {
        "skip": R.SECURED, "previous": R.SECURED, "pause": None, "carry-on": R.NOT_PAUSED, "never-show": None}),
    ("nothing earlier", frame(photo=PHOTO), {
        "skip": None, "previous": R.NO_PREVIOUS, "pause": None, "carry-on": R.NOT_PAUSED, "never-show": None}),
]


@pytest.mark.parametrize(("case", "now", "expected"), CASES, ids=[case for case, _, _ in CASES])
def test_refusal_order(case, now, expected):
    assert {ask: refusal(ask, now) for ask in get_args(WallAsk)} == expected


@pytest.mark.parametrize(("case", "now", "expected"), CASES, ids=[case for case, _, _ in CASES])
def test_asks_are_exactly_the_unrefused(case, now, expected):
    assert asks(now) == tuple(sorted(ask for ask, code in expected.items() if code is None))


def test_a_pause_ends_at_the_first_of_its_end_carry_on_and_a_later_show_now():
    assert pause_until(PAUSE, "hall", ()) == 100
    assert pause_until(PAUSE, "hall", (5, 60, 80)) == 60      # a Show now before the pause does not end it
    assert pause_until(PAUSE.model_copy(update={"ended_at": 40}), "hall", (60,)) == 40


def test_a_cut_takes_the_next_turn_when_less_than_half_is_left():
    assert cut_anchor(60, 120, 10, 60) == 60
    assert cut_anchor(60, 120, 30, 60) == 60
    assert cut_anchor(60, 120, 31, 60) == 120
    assert cut_anchor(60, None, 59, 60) == 60


def test_successor_id_is_deterministic_and_the_planners_form():
    first = successor_id("assignment-a", "cause")
    assert first == successor_id("assignment-a", "cause") != successor_id("assignment-a", "other")
    assert first.startswith("assignment-") and len(first) == len("assignment-") + 32
