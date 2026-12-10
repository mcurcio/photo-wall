"""Progress-probe timing for one app run: pure rules, published constants.

The broker's probe thread sends a nonce every T and asks this clock, once per turn, what
the run's unanswered time amounts to. Only an answer to a nonce this clock sent counts.
Unanswered time runs from when the run was first seen (its launch, or broker start for a
run already running) or from the last answer; an interval whose turn ran more than T/2
late is the broker's own stall, not the app's, and is not counted. No miss is reported
before the startup budget S has passed, so "no channel since launch" is judged against S.

Nothing kills an unanswered run (issue #125): the judge raises `app_unresponsive` from these
facts and the run stays as it is until a person acts.

Stdlib only: the judge (B9) imports these constants and must not pull in the broker.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from appliance.kernel.probe_timing import (
    MISS_LIMIT,
    OUTSTANDING_LIMIT,
    PROBE_PERIOD_MS,
    SHIPPED_TIMING,
    STARTUP_BUDGET_MS,
    ProbeTiming,
)

# The invocation of a launch's run that no observation saw (`AppRunKey.of_launch`): systemd
# names none it could have had, so a run document naming it is never another run's.
UNSEEN_INVOCATION = UUID(int=0)


@dataclass(frozen=True, slots=True)
class AppRunKey:
    """One app run: its systemd invocation, kernel process birth and app epoch."""

    invocation_id: UUID
    pid: int
    start_ticks: int
    app_epoch: int

    @classmethod
    def of(cls, running) -> AppRunKey:
        """From a `RunningApp` (attribute access; this module imports no broker)."""
        process = running.process
        return cls(process.invocation_id, process.pid, process.start_ticks, running.app_epoch)

    @classmethod
    def of_launch(cls, launch) -> AppRunKey:
        """The run a launch (`appliance.apps.broker.Launch`) started: the run the driver saw it
        spawn or adopt, else its epoch alone (`UNSEEN_INVOCATION`, pid 0, start ticks 0): a
        spawn no observation saw still started a run, one that is not running."""
        if launch.run is not None:
            return cls.of(launch.run)
        return cls(UNSEEN_INVOCATION, 0, 0, launch.epoch)

    def document(self) -> dict:
        return {"invocation_id": str(self.invocation_id), "pid": self.pid,
                "start_ticks": self.start_ticks, "app_epoch": self.app_epoch}

    @classmethod
    def of_document(cls, document: object) -> AppRunKey:
        """`document()` read back; ValueError("app_run_document") for anything else."""
        if type(document) is not dict or set(document) != {"invocation_id", "pid", "start_ticks", "app_epoch"}:
            raise ValueError("app_run_document")
        numbers = (document["pid"], document["start_ticks"], document["app_epoch"])
        if type(document["invocation_id"]) is not str or any(type(number) is not int for number in numbers):
            raise ValueError("app_run_document")
        try:
            return cls(UUID(document["invocation_id"]), *numbers)
        except ValueError:
            raise ValueError("app_run_document") from None


@dataclass(frozen=True, slots=True)
class ProbeFact:
    kind: str  # probe_unanswered
    value: dict


class ProbeClock:
    def __init__(self, run: AppRunKey, started_ms: int, *, timing: ProbeTiming = SHIPPED_TIMING):
        self.run, self.started_ms, self.timing = run, started_ms, timing
        self.last_rtt_ms: int | None = None
        self._mark = started_ms  # start of the interval the next turn judges
        self._counted_ms = 0  # unanswered time since the reference, late intervals excluded
        self._misses = 0
        self._answered = False  # an answer arrived since the previous turn
        self._outstanding: dict[str, int] = {}  # nonce -> sent_ms, oldest first

    @property
    def unanswered_ms(self) -> int:
        """Counted unanswered time (late intervals excluded) since the reference."""
        return self._counted_ms

    def sent(self, nonce: str, now_ms: int) -> None:
        self._outstanding[nonce] = now_ms
        while len(self._outstanding) > OUTSTANDING_LIMIT:
            del self._outstanding[next(iter(self._outstanding))]

    def answered(self, nonce: str, now_ms: int) -> bool:
        """True only for a nonce sent on this run and newer than the last answered one."""
        if nonce not in self._outstanding:
            return False
        for sent in list(self._outstanding):  # drop it and every older nonce
            sent_ms = self._outstanding.pop(sent)
            if sent == nonce:
                break
        self.last_rtt_ms = max(0, now_ms - sent_ms)
        self._mark, self._counted_ms, self._misses = now_ms, 0, 0
        self._answered = True
        return True

    def turn(self, now_ms: int, *, late: bool) -> tuple[ProbeFact, ...]:
        """Judge the interval since the previous turn (or answer); `late`: not counted."""
        interval = max(0, now_ms - self._mark)
        self._mark = now_ms
        answered, self._answered = self._answered, False
        if not late:
            self._counted_ms += interval
            if not answered:
                self._misses += 1
        if now_ms < self.started_ms + self.timing.startup_ms:
            return ()
        run = self.run.document()
        facts = []
        if self._misses >= self.timing.miss_limit:
            facts.append(ProbeFact("probe_unanswered", {
                "run": run, "unanswered_ms": self._counted_ms, "misses": self._misses}))
        return tuple(facts)


__all__ = [
    "MISS_LIMIT", "PROBE_PERIOD_MS", "SHIPPED_TIMING", "STARTUP_BUDGET_MS", "AppRunKey",
    "UNSEEN_INVOCATION", "ProbeClock", "ProbeFact", "ProbeTiming",
]
