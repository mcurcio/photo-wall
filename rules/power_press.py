"""A press of All off, All on or Resume schedule on a Pi's own page, pure (decision 0061).

Rules this module owns (one home each):
- **What a press says** (`press_of`): every Frame of the Pi, each held until its own end by the one rule for a
  hold's end (rules/power_timetable.py `hold_end`), as Central's own All off and All on do. While the Pi's
  clock is not known to be right it says neither when it was pressed nor when it ends.
- **What it does to the Pi's setup** (`with_press`): it takes the place of whatever Central last said of a hold
  on its Frames, for as long as the Pi has it: a hold that ended leaves the schedule, never the older hold it
  replaced.
"""
from __future__ import annotations

import math
from collections.abc import Collection
from uuid import UUID

from contracts.node_output import Power, encode_set_time
from contracts.node_power import FrameHold, PowerSetup
from contracts.node_press import PowerPress, PressedFrame
from contracts.power_policy import HoldLasts
from rules.power_setup import house_of, policy_of
from rules.power_timetable import hold_end


def press_of(press_id: UUID, power: Power | None, setup: PowerSetup, hold_lasts: HoldLasts,
             frame_ids: Collection[str], wall_now: float | None) -> PowerPress:
    """The press at the Pi's wall clock `wall_now` (None: not known to be right) on `frame_ids`, at least one."""
    def until(frame_id: str) -> str | None:
        if power is None or wall_now is None:
            return None
        ends_at = hold_end(frame_id, policy_of(setup, hold_lasts), house_of(setup), wall_now)
        return None if ends_at is None else encode_set_time(math.ceil(ends_at))

    return PowerPress(press_id=press_id, power=power, at=None if wall_now is None else int(wall_now * 1000),
                      frames=tuple(PressedFrame(frame_id=each, until=until(each)) for each in sorted(set(frame_ids))))


def with_press(setup: PowerSetup, press: PowerPress | None) -> PowerSetup:
    """The setup the Pi carries out: Central's with `press` in place of the holds on its Frames."""
    if press is None:
        return setup
    pressed = {frame.frame_id for frame in press.frames}
    holds = [hold for hold in setup.holds if hold.frame_id not in pressed]
    if press.power is not None:
        holds += [FrameHold(frame_id=frame.frame_id, hold_id=press.press_id, power=press.power, until=frame.until)
                  for frame in press.frames]
    return setup.model_copy(update={"holds": tuple(sorted(holds, key=lambda hold: hold.frame_id))})


__all__ = ["press_of", "with_press"]
