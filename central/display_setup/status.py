"""The one-line status of a Display's setup, from its Found records alone (decision 0041 §2). Pure.

Central states facts; the console words them (central/console/src/domain/display-setup.ts), so no
sentence lives here. For example "Measured · display needed no correction · 6 lamps learned ·
daylight learning" is `SetupStatus(how="measured", display_corrected=False, lamps_learned=6,
daylight="learning", ...)`.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

from central.display_setup.model import LAMP_PART_PREFIX, Found, How, Part

NO_CORRECTION: Final = "no-correction"
CHECK_AFTER_DARK: Final = "check-after-dark"
ADDITIVITY_OFF: Final = "additivity-off"

Overall = Literal["not-set-up", "by-eye", "measured", "colorimeter"]
Daylight = Literal["none", "learning", "learned"]


@dataclass(frozen=True)
class SetupStatus:
    how: Overall
    display_corrected: bool | None        # None: the tone was never measured
    exact_colour: bool
    lamps_learned: int
    lamps_after_dark: int
    additivity_off: bool
    daylight: Daylight
    set_at: float | None                  # the newest record's time


def setup_status(found: Mapping[str, Found]) -> SetupStatus:
    """The status (module rule) of a Display's records by part name."""
    tone = found.get(Part.TONE)
    colour = found.get(Part.COLOUR)
    measured = tone is not None and tone.how in (How.MEASURED, How.COLORIMETER)
    exact = colour is not None and colour.how is How.COLORIMETER
    by_eye = any(record.how is How.BY_EYE for record in found.values())
    how: Overall = ("colorimeter" if exact else "measured" if measured else "by-eye" if by_eye else "not-set-up")
    lamps = [record for part, record in found.items() if part.startswith(LAMP_PART_PREFIX)]
    learned = [record for record in lamps if record.how in (How.MEASURED, How.TYPED)]
    after_dark = [record for record in learned if record.note == CHECK_AFTER_DARK]
    room = found.get(Part.ROOM)
    daylight_record = found.get(Part.DAYLIGHT)
    daylight: Daylight = ("none" if daylight_record is None or daylight_record.how is How.DEFAULT
                          else "learning" if daylight_record.how is How.LEARNING else "learned")
    times = [record.at for record in found.values() if record.how is not How.DEFAULT]
    return SetupStatus(how=how, display_corrected=None if not measured else tone.note != NO_CORRECTION,  # type: ignore[union-attr]
                       exact_colour=exact, lamps_learned=len(learned), lamps_after_dark=len(after_dark),
                       additivity_off=room is not None and room.note == ADDITIVITY_OFF, daylight=daylight,
                       set_at=max(times) if times else None)
