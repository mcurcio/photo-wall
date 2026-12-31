"""A Pi's power setup and the times it comes to, pure (decision 0059): Central makes the setup from the
house's policy (`setup_of`), the Pi works its times out from it (`output_power`). Both sides read the one
timetable (rules/power_timetable.py), so a Pi's own times are the times Central shows.

Rules this module owns (one home each):
- **What a Pi is given:** the policy as far as it concerns the Pi's own Frames: chosen Frames that are
  another Pi's are left out, so an edit about them does not change this Pi's setup.
- **What a Pi works out:** the Output's timetable at the Pi's wall clock, as the wire's power part
  (`timetable_power`, the one conversion of a Timetable to set times). An Output no Frame is bound to is on.
- **How long that holds:** the timetable reaches HORIZON_DAYS ahead and is worked out again once a day
  (`still_serves`), so with a setup it never runs out.
- **The same setup:** two setups are the same at a moment when they differ only in holds that have
  ended (`same_setup`): a Pi that was off while a hold ended has missed nothing.
"""
from __future__ import annotations

import math
from collections.abc import Collection
from typing import Final

from contracts.house_time import HouseTime
from contracts.node_output import (
    OutputPower,
    PowerChange,
    PowerRequest,
    decode_set_time,
    encode_set_time,
)
from contracts.node_power import FrameHold, PowerSetup
from contracts.power_policy import (
    AllFrames,
    ChosenFrames,
    Hold,
    HoldLasts,
    HoldSource,
    NightOff,
    PowerPolicy,
)
from rules.power_timetable import Timetable, frame_timetable, hold_in_force, unbound_timetable

WORK_OUT_AGAIN_SECONDS: Final = 24 * 3600     # well inside the HORIZON_DAYS every timetable covers
_UNCONFIRMED: Final = HouseTime(zone="UTC")   # only the horizon is read in it: Night off is not in force
_FIRST_REVISION: Final = 1                    # Night off's revision is Central's; the timetable reads none


def setup_of(policy: PowerPolicy, house: HouseTime, frame_ids: Collection[str], now: float) -> PowerSetup:
    """The setup of the Pi whose bound Frames are `frame_ids`, from the house's policy at Central's `now`."""
    frames = policy.night_off.frames
    if not isinstance(frames, AllFrames):
        frames = ChosenFrames(frame_ids=tuple(each for each in frames.frame_ids if each in frame_ids))
    held = ((frame_id, hold_in_force(frame_id, policy, now)) for frame_id in sorted(frame_ids))
    night_off = policy.night_off.model_dump(exclude={"revision", "frames"})
    return PowerSetup.model_validate({
        "house": house if policy.zone_confirmed else None, "night_off": {**night_off, "frames": frames},
        "holds": tuple(FrameHold(frame_id=frame_id, hold_id=hold.hold_id, power=hold.power,
                                 until=None if hold.ends_at is None else encode_set_time(math.ceil(hold.ends_at)))
                       for frame_id, hold in held if hold is not None)})


def output_power(setup: PowerSetup, frame_id: str | None, wall_now: float,
                 test: PowerRequest | None = None) -> OutputPower:
    """The power part of the Output `frame_id` is bound to (None: unbound) at the wall clock `wall_now`,
    with `test` on top."""
    house = house_of(setup)
    timetable = (unbound_timetable(house, wall_now) if frame_id is None
                 else frame_timetable(frame_id, policy_of(setup), house, wall_now))
    return timetable_power(timetable, test)


def house_of(setup: PowerSetup) -> HouseTime:
    """The house's time as the Pi reads it."""
    return setup.house or _UNCONFIRMED


def timetable_power(timetable: Timetable, test: PowerRequest | None) -> OutputPower:
    """A timetable as the wire's power part: its moments as set times (whole seconds, rounded up)."""
    return OutputPower(
        now=timetable.now,
        changes=tuple(PowerChange(encode_set_time(math.ceil(change.at)), change.power) for change in timetable.changes),
        until=encode_set_time(math.ceil(timetable.until)), darkness=timetable.darkness, test=test)


def still_serves(worked_out_at: float, wall_now: float) -> bool:
    """Whether times worked out at `worked_out_at` still serve at `wall_now`: not once a day has passed,
    nor after the clock was set back."""
    return worked_out_at <= wall_now < worked_out_at + WORK_OUT_AGAIN_SECONDS


def same_setup(one: PowerSetup, other: PowerSetup, now: float) -> bool:
    """Whether the two want the same from `now` on (holds that have ended aside)."""
    return _live(one, now) == _live(other, now)


def _live(setup: PowerSetup, now: float) -> PowerSetup:
    return setup.model_copy(update={"holds": tuple(
        hold for hold in setup.holds if hold.until is None or decode_set_time(hold.until) > now)})


def policy_of(setup: PowerSetup, hold_lasts: HoldLasts = "next-scheduled-change") -> PowerPolicy:
    """The setup as the timetable reads a policy. Every hold in it is in force already, whatever this
    clock says of when it was pressed. `hold_lasts` is read only for a new hold's end."""
    return PowerPolicy(
        night_off=NightOff(**dict(setup.night_off), revision=_FIRST_REVISION),
        holds=tuple(Hold(hold_id=hold.hold_id, power=hold.power, frame_ids=(hold.frame_id,), source=HoldSource(),
                         started_at=0.0, ends_at=None if hold.until is None else float(decode_set_time(hold.until)))
                    for hold in setup.holds),
        zone_confirmed=setup.house is not None, hold_lasts=hold_lasts)


__all__ = ["WORK_OUT_AGAIN_SECONDS", "house_of", "output_power", "policy_of", "same_setup", "setup_of", "still_serves",
           "timetable_power"]
