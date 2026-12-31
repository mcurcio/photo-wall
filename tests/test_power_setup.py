"""A Pi's power setup and the times it comes to (decision 0059): contracts/node_power.py and
rules/power_setup.py. Pure: the Pi's own times are the times Central works out, on the same rules."""
from __future__ import annotations

from dataclasses import replace
from uuid import UUID

import pytest
from support.house_time import EVERY_DAY, LONDON, at

from contracts.house_time import ClockAt, HouseTime, Place, SunAt
from contracts.node_output import (
    OUTPUT_IDS,
    Darkness,
    Power,
    PowerRequest,
    decode_set_time,
    encode_set_time,
)
from contracts.node_power import (
    FrameHold,
    PowerSetup,
    decode_power_setup,
    encode_power_setup,
)
from contracts.power_policy import (
    AllFrames,
    ChosenFrames,
    Hold,
    HoldSource,
    NightOff,
    PowerPolicy,
)
from rules.power_setup import output_power, same_setup, setup_of, still_serves, timetable_power
from rules.power_timetable import frame_timetable

NOON = at(LONDON, "2026-10-12T12:00")
DAY = 86400


def policy(*holds: Hold, frames=None, confirmed: bool = True, off=None, on=None,
           darkness: Darkness = Darkness.DISPLAY_OFF) -> PowerPolicy:
    night_off = NightOff(off=off or ClockAt(time="23:00"), on=on or ClockAt(time="07:00"), days=EVERY_DAY,
                         frames=frames or AllFrames(), darkness=darkness, revision=7)
    return PowerPolicy(night_off, holds, confirmed, "next-scheduled-change")


def hold(power: Power, *frame_ids: str, started: float = NOON - 60, ends: float | None = None) -> Hold:
    return Hold(hold_id=UUID(int=1), power=power, frame_ids=frame_ids, source=HoldSource(), started_at=started,
                ends_at=ends)


@pytest.mark.parametrize("wanted", [
    policy(),
    policy(darkness=Darkness.BLACK_PICTURE),
    policy(confirmed=False),
    policy(frames=ChosenFrames(frame_ids=("hall",))),
    policy(frames=ChosenFrames(frame_ids=("study",))),
    policy(hold(Power.OFF, "hall", "study", ends=NOON + 3600.4)),
    policy(hold(Power.ON, "hall")),
    policy(off=SunAt(at="sunset", offset_minutes=90), on=SunAt(at="sunrise")),
], ids=["night-off", "black", "zone-not-confirmed", "chosen", "not-chosen", "held-off", "held-on", "sun"])
@pytest.mark.parametrize("day", [0, 12, 13, 170])    # an ordinary day, and either side of a clock change
def test_the_pis_own_times_are_centrals(wanted, day):
    """Mutation probe: give the Pi another zone (`_UNCONFIRMED` always) -> the night moves an hour."""
    house = HouseTime(zone="Europe/London", place=Place(latitude=51.5, longitude=-0.1))
    now = NOON + day * DAY
    setup = setup_of(wanted, house, {"hall"}, NOON)
    ours = output_power(decode_power_setup(encode_power_setup(setup)), "hall", now)
    centrals = timetable_power(frame_timetable("hall", wanted, house, now), None)
    if not wanted.zone_confirmed:      # the horizon alone differs: the Pi is not told a zone nobody confirmed
        ours = replace(ours, until=centrals.until)
    assert ours == centrals


def test_a_setup_never_runs_out():
    setup = setup_of(policy(), LONDON, {"hall"}, NOON)
    for later in (0, 30 * DAY, 400 * DAY):
        power = output_power(setup, "hall", NOON + later)
        assert decode_set_time(power.until) > NOON + later + 7 * DAY
        assert power.changes


def test_an_output_with_no_frame_is_on_and_keeps_the_test_on_top():
    asked = PowerRequest("17", Power.OFF, 300)
    power = output_power(setup_of(policy(hold(Power.OFF, "hall")), LONDON, {"hall"}, NOON), None, NOON, asked)
    assert (power.now, power.changes, power.test) == (Power.ON, (), asked)


def test_a_pi_is_given_only_what_concerns_its_own_frames():
    ours = setup_of(policy(hold(Power.OFF, "hall", "study"), frames=ChosenFrames(frame_ids=("hall", "study"))),
                    LONDON, {"hall"}, NOON)
    assert ours.night_off.frames == ChosenFrames(frame_ids=("hall",))
    assert [each.frame_id for each in ours.holds] == ["hall"]
    # Another Pi's Frame leaves Night off: nothing here changes.
    assert setup_of(policy(hold(Power.OFF, "hall"), frames=ChosenFrames(frame_ids=("hall",))), LONDON, {"hall"},
                    NOON) == ours


def test_an_ended_hold_is_no_difference_and_one_in_force_is():
    held = setup_of(policy(hold(Power.OFF, "hall", ends=NOON + 60)), LONDON, {"hall"}, NOON)
    after = setup_of(policy(), LONDON, {"hall"}, NOON)
    assert not same_setup(held, after, NOON)
    assert same_setup(held, after, NOON + 60)


def test_times_are_worked_out_again_after_a_day_and_when_the_clock_goes_back():
    assert still_serves(NOON, NOON) and still_serves(NOON, NOON + DAY - 1)
    assert not still_serves(NOON, NOON + DAY) and not still_serves(NOON, NOON - 1)


def test_the_largest_setup_fits_and_a_bad_one_is_refused():
    frames = [letter * 96 for letter in "abcd"]
    full = PowerSetup(
        house=HouseTime(zone="America/Argentina/ComodRivadavia", place=Place(latitude=-45.123456, longitude=-67.123456)),
        night_off=setup_of(policy(), LONDON, (), NOON).night_off.model_copy(
            update={"frames": ChosenFrames(frame_ids=tuple(frames))}),
        holds=tuple(FrameHold(frame_id=each, hold_id=UUID(int=2**128 - 1), power=Power.OFF,
                              until=encode_set_time(int(NOON))) for each in frames))
    assert len(frames) == len(OUTPUT_IDS)
    raw = encode_power_setup(full)
    assert decode_power_setup(raw) == full
    for bad in (raw.replace(b"ComodRivadavia", b"Nowhere"), raw.replace(b"night_off", b"night"), b"{}",
                raw.replace(b'"holds":[', b'"holds":[' + raw.split(b'"holds":[')[1].split(b"},")[0] + b"},")):
        with pytest.raises(ValueError, match="^power_setup$"):
            decode_power_setup(bad)
