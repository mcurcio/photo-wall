"""Settings › House as Central keeps it (#2-#5), and how Central words an instant for the house. The
vocabulary of house time itself (HouseTime, When) is contracts/house_time.py's, and every time of day is
worked out by rules/house_time.py."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from contracts.house_time import HouseModel, HouseTime

Units = Literal["cm", "in"]                       # setting #4
ClockFormat = Literal["12h", "24h"]               # setting #5


class HouseSettingsDraft(HouseModel):
    """Settings › House (#2-#5): what the operator saves."""
    time: HouseTime
    units: Units
    clock: ClockFormat


class HouseSettings(HouseSettingsDraft):
    """Settings › House as stored, with the moment it was last saved (Central's clock).
    `zone_confirmed` is false until the operator first saves it: until then the zone is Central's
    own, which need not be the house's, and Night off switches no display (rules/power_timetable.py)."""
    updated_at: Annotated[float, Field(allow_inf_nan=False)]
    zone_confirmed: bool


@dataclass(frozen=True, slots=True)
class HouseClock:
    """How Central words an instant for the house: its zone (#2) and its 12- or 24-hour clock (#5),
    as the console's timeWords.js `clockWords` does."""
    zone: ZoneInfo
    clock: ClockFormat

    def instant_words(self, at: float) -> str:
        """`at` (epoch seconds) in the house's zone on its clock: "29 Oct 18:05" or "29 Oct 6:05 pm"."""
        moment = datetime.fromtimestamp(at, self.zone)
        if self.clock == "24h":
            return f"{moment.day} {moment:%b %H:%M}"
        hour = moment.hour % 12 or 12
        return f"{moment.day} {moment:%b} {hour}:{moment:%M} {'am' if moment.hour < 12 else 'pm'}"


__all__ = ["ClockFormat", "HouseClock", "HouseSettings", "HouseSettingsDraft", "Units"]
