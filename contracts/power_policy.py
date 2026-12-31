"""Display power's vocabulary (Power and the week; frame "Display power: Night off and holds").

Night off (#80-#83) is one stored rule for the house: off and on times, the nights it starts on,
which Frames follow it and how a display is dark. A hold (All off, All on: F5) is pressed now and
lasts, by the house's one stored "a hold lasts" setting (#90, `HoldLasts`), until each Frame's own
next change (rules/power_timetable.py `hold_end`) or until resumed. The newest hold on a Frame
wins; Night off is underneath; a Frame that follows neither is on.

Invariants the validators enforce:
- `NightOffDraft.days` unique in WEEKDAYS order; empty is the problem "no-days"
  (rules/house_time.py `when_problems`, through `NightOffDraft.when`).
- `ChosenFrames.frame_ids` unique and sorted.
- `Hold.frame_ids` non-empty, unique and sorted; `ends_at` is None exactly when it lasts until
  resumed, else `ends_at > started_at`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from contracts.house_time import (
    WEEKDAYS,
    ClockAt,
    HouseModel,
    TimeOfDay,
    Weekday,
    When,
    canonical_days,
)
from contracts.identifiers import Identifier
from contracts.node_output import Darkness, Power

HoldLasts = Literal["next-scheduled-change", "until-resumed"]       # #90, stored once; one rule for every hold
PowerBecause = Literal["night-off", "hold", "test", "on-underneath"]  # why a display is wanted on or off

NIGHT_OFF_OFF: Final = ClockAt(time="23:00")    # #80 defaults (owner's roadmap E2)
NIGHT_OFF_ON: Final = ClockAt(time="07:00")
EVERY_DAY: Final[tuple[Weekday, ...]] = WEEKDAYS


class ChosenFrames(HouseModel):
    """Frames chosen one by one (#82; the default: every Frame there was at deploy)."""
    kind: Literal["frames"] = "frames"
    frame_ids: tuple[Identifier, ...]

    @field_validator("frame_ids")
    @classmethod
    def _sorted(cls, frame_ids: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted(frame_ids, "frame_ids")


class AllFrames(HouseModel):
    """The "All Frames" group: a Frame added later follows Night off too (R11: chosen explicitly)."""
    kind: Literal["all-frames"] = "all-frames"


NightOffFrames = Annotated[ChosenFrames | AllFrames, Field(discriminator="kind")]


class NightOffDraft(HouseModel):
    """What the Power lane's Night off editor saves."""
    off: TimeOfDay
    on: TimeOfDay                                   # at or before `off`: the next day
    days: tuple[Weekday, ...]                       # the nights it starts on
    frames: NightOffFrames
    darkness: Darkness

    @field_validator("days")
    @classmethod
    def _canonical(cls, days: tuple[Weekday, ...]) -> tuple[Weekday, ...]:
        return canonical_days(days)

    @property
    def when(self) -> When:
        """Night off as a When: When(days, start=off, end=on). The calculator's one shape."""
        return When(days=self.days, start=self.off, end=self.on)


class NightOff(NightOffDraft):
    """Night off as stored; `revision` rises by one per save."""
    revision: Annotated[int, Field(ge=1)]


class HoldSource(HouseModel):
    """Where a hold was pressed (#91): the console, or a Pi's own page (decision 0061), which asks nobody who
    they are. Roadmap 3 adds Home Assistant."""
    kind: Literal["console", "pi"] = "console"


class Hold(HouseModel):
    """A hold on some Frames. `hold_id` is the press's id (the console's request id, so a double tap makes one
    hold; a Pi's own press id).
    `started_at` and `ends_at` are Central's clock, compared only with Central's clock: Central
    drops the hold when its own clock passes `ends_at`; the Pi follows the timetable's set time."""
    hold_id: UUID
    power: Power
    frame_ids: tuple[Identifier, ...]
    source: HoldSource
    started_at: Annotated[float, Field(allow_inf_nan=False)]
    ends_at: Annotated[float, Field(allow_inf_nan=False)] | None

    @field_validator("frame_ids")
    @classmethod
    def _frames(cls, frame_ids: tuple[str, ...]) -> tuple[str, ...]:
        if not frame_ids:
            raise ValueError("frame_ids")
        return _unique_sorted(frame_ids, "frame_ids")

    @model_validator(mode="after")
    def _ends_after_start(self) -> Hold:
        if self.ends_at is not None and not self.ends_at > self.started_at:
            raise ValueError("ends_at")
        return self


def _unique_sorted(values: tuple[str, ...], code: str) -> tuple[str, ...]:
    if list(values) != sorted(set(values)):
        raise ValueError(code)
    return values


@dataclass(frozen=True, slots=True)
class PowerPolicy:
    """Everything the timetable is worked out from, read in one transaction: Night off, the holds
    live at the read (each Hold's `ends_at` after it), whether the operator has confirmed the
    house's zone (Settings › House `zone_confirmed`) and how long a new hold lasts."""
    night_off: NightOff
    holds: tuple[Hold, ...]
    zone_confirmed: bool
    hold_lasts: HoldLasts


__all__ = ["EVERY_DAY", "NIGHT_OFF_OFF", "NIGHT_OFF_ON", "AllFrames", "ChosenFrames", "Hold", "HoldLasts",
           "HoldSource", "NightOff", "NightOffDraft", "NightOffFrames", "PowerBecause", "PowerPolicy"]
