"""A statement's times (contracts/since_clock.py): steady while the wall clock is, stated anew once it
is set. Mutation probe: take the distance at every call -> the first test's times flicker."""
from __future__ import annotations

from contracts.since_clock import WALL_STEP_MS, SinceClock

SET = 1_791_842_400_000          # 2026-10-12T22:00:00Z


class Clocks:
    def __init__(self, wall: int = SET) -> None:
        self.running, self.wall = 100_000, wall
        self.since = SinceClock(running_ms=lambda: self.running, wall_ms=lambda: self.wall)

    def pass_(self, ms: int, *, wall: int | None = None) -> None:
        self.running += ms
        self.wall += ms if wall is None else wall


def test_a_time_does_not_move_while_the_wall_clock_drifts_by_less_than_a_step():
    clocks = Clocks()
    assert clocks.since.set_time(100_000) == "2026-10-12T22:00:00Z"
    clocks.pass_(60_000, wall=60_000 - WALL_STEP_MS)
    assert clocks.since.set_time(100_000) == "2026-10-12T22:00:00Z"
    assert clocks.since.set_time(160_000) == "2026-10-12T22:01:00Z"


def test_a_wall_clock_that_is_set_states_the_time_anew():
    clocks = Clocks()
    clocks.since.set_time(100_000)
    clocks.pass_(1000, wall=3_601_000)
    assert clocks.since.set_time(100_000) == "2026-10-12T23:00:00Z"


def test_a_clock_never_set_still_states_a_time():
    assert Clocks(wall=5).since.set_time(0) == "1970-01-01T00:00:00Z"
