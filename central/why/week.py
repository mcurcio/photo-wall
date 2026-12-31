"""The week page's data, pure (Power and the week, slice S3): every Program's windows and every
Frame's power spans over seven house days, worked out once in Central (the console's repeat helper,
a second evaluator in the browser's timezone, is deleted in slice T).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, timedelta
from typing import Final

from central.runtime import Program
from central.why.model import PowerBand, Week, WeekWindow
from contracts.house_time import HouseTime, Window
from contracts.power_policy import PowerPolicy
from rules import house_time
from rules.power_timetable import spans

DAYS: Final = 7


def week(*, programs: Mapping[str, Program], plays: Callable[[Program, float, float], tuple[tuple[Window, bool], ...]],
         default_scene_id: str | None, policy: PowerPolicy, frame_ids: tuple[str, ...], house: HouseTime,
         first_day: date) -> Week:
    """Seven house days from `first_day`'s start (house_time `day_start`) to the start of the day
    seven days later: each Program's windows overlapping them, each marked whether Runtime plays it
    (`plays`: Runtime.program_windows_between; a saved rule applies from its next window, R10),
    in start order; each Frame's power spans (rules/power_timetable.py `spans`), by Frame then start."""
    start = house_time.day_start(house, first_day)
    end = house_time.day_start(house, first_day + timedelta(days=DAYS))

    def local(at: float) -> str:
        return house_time.local_date_time(house, at)

    windows = []
    for program in programs.values():
        found = plays(program, start, end)
        windows.extend(WeekWindow(program_id=program.program_id, name=program.name, scene_id=program.scene_id,
                                  priority=program.priority, start_at=window.start, end_at=window.end,
                                  start=local(window.start), end=local(window.end), plays=window_plays)
                       for window, window_plays in found)
    windows.sort(key=lambda window: (window.start_at, window.program_id))
    power = tuple(PowerBand(frame_id=frame_id, power=span.power, because=span.because, start_at=span.start,
                            end_at=span.end, start=local(span.start), end=local(span.end), hold_id=span.hold_id,
                            source=span.source)
                  for frame_id in sorted(frame_ids) for span in spans(frame_id, policy, house, start, end))
    return Week(first_day=first_day, zone=house.zone, default_scene_id=default_scene_id, windows=tuple(windows),
                power=power)


__all__ = ["week"]
