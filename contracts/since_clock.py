"""Since when, in a statement: a moment of a Node program's running clock as a set time people read
(contracts/node_output.py `encode_set_time`). Stdlib and contracts only. The app broker, the display
controller and the Player each state their times through one (decision 0038, step 5), so no reader
compares clocks: a set time is shown, or compared with another of the same Node's one wall clock.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from contracts.node_output import encode_set_time

WALL_STEP_MS: Final = 2000   # the wall clock moved by more than this against the running clock: a step


class SinceClock:
    """Moments of the Node's running clock as set times, for statements. The distance between the
    running clock and the wall clock is taken once and kept until the wall clock has moved by more than
    WALL_STEP_MS against it (the time client setting it), so a statement's time does not flicker by a
    second, and is stated anew after a step."""

    def __init__(self, *, running_ms: Callable[[], int], wall_ms: Callable[[], int]) -> None:
        self._running_ms, self._wall_ms = running_ms, wall_ms
        self._distance: int | None = None

    def set_time(self, at_ms: int) -> str:
        """`at_ms` of the running clock as contracts.node_output.encode_set_time's text. A wall clock
        not set yet can place it before 1970: it then reads as that year's first second."""
        distance = self._wall_ms() - self._running_ms()
        if self._distance is None or abs(distance - self._distance) > WALL_STEP_MS:
            self._distance = distance
        return encode_set_time(max(0, at_ms + self._distance) // 1000)


__all__ = ["WALL_STEP_MS", "SinceClock"]
