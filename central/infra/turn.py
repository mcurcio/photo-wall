"""`Turn`: how one delivery of a job runs, carried by its queue row and never by the job.

Its attempt (the backoff's place), whether it runs `alone` in its type's lane (`Delivery.lane`),
and how many workers died while it ran (`deaths`). A job that dies with its worker is tried once
more, alone, so only a job that was alone can be blamed for the second death (decision 0045).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Final

# A delivery that has lost this many workers is not run again: it ends `WORKER_DIED`.
DEATHS_ALLOWED: Final = 2
WORKER_DIED: Final = "worker_died"


@dataclass(frozen=True, slots=True)
class Turn:
    attempt: int = 0
    alone: bool = False
    deaths: int = 0

    def __post_init__(self) -> None:
        if type(self.attempt) is not int or self.attempt < 0:
            raise ValueError("invalid_attempt")
        if type(self.alone) is not bool:
            raise ValueError("invalid_alone")
        if type(self.deaths) is not int or self.deaths < 0:
            raise ValueError("invalid_deaths")

    def retry(self) -> Turn:
        """The next attempt, from the start."""
        return replace(self.waiting(), attempt=self.attempt + 1)

    def waiting(self) -> Turn:
        """This turn at a later time: a copy that waits for one never holds the lane."""
        return replace(self, alone=False)

    def in_lane(self) -> Turn:
        return replace(self, alone=True)

    def after_death(self, *, lane: bool) -> Turn:
        """The turn after its worker died: a type with a lane is tried again alone and the death
        is counted; any other type runs again as it was (a dead worker is not its failure)."""
        return replace(self, alone=True, deaths=self.deaths + 1) if lane else self
