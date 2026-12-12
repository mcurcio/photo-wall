"""The Player's word and notes, judged by the program that starts it (decision 0038; the words are
contracts/layers.py's, the statement contracts/node_player.py's).

`PlayerJudge` is the one judge of them: the bus line (appliance/apps/bus.py) and the card
(appliance/health/cards.py) both repeat what it states. It is told facts and the caller's time: what
the Player says on its probe channel (`ProbeFact`), the open files the loop samples, and each known
turn's launch, current run and journal record. Pure: no I/O, no thread, no bus; the `SinceClock` it is
given only words its times.

Which word, first match wins:

- **starting_up** while a person's Restart has stopped the old run and not yet started the new one,
  or Display's own Weston restart has taken the run and the new one is still to be started
  (`AppEffectBroker.display_restarting`): nothing has failed, however long that Weston takes. Once
  Display's restart is given up with no new run started, the Player is stopped at once;
- **stopped** when the Node's start failed before there was a Player to start (`not_prepared`), a
  start of it failed (at once), or the run has been gone ENDED_WINDOW_MS with no restart in progress.
  Inside the window the last statement stands. Which of the three it was is stated with it
  (`PlayerStopped`), in that order;
- **starting_up** before this boot's first run;
- **not_responding** once the run's missed probes have held UNANSWERED_WINDOW_MS. Pinned to the run:
  an answer after that changes nothing, only a new run does;
- **running** once the run has answered;
- **cant_tell** for a run this broker found when it started and has not heard from;
- **starting_up** for any other run that has not answered yet.

A run has one name in a boot, its epoch: the launch record's `UNSEEN_INVOCATION` and the run a later
turn saw of that launch are one run.

What this broker knows of the launch's run that the next one could not find out by itself (`KeptRun`:
since when it is gone or not responding, and that it ran out of open files) is kept in the broker's
boot store (`appliance.apps.broker_runner.RunRecord`), so a broker that starts again within the boot
states a dead or frozen Player as it was, since the same time (issue #137). All else of a run is
heard anew: a found run with nothing kept against it is Can't tell.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final
from uuid import UUID

from appliance.apps.broker import EffectRecord, Restart
from appliance.apps.probe import UNSEEN_INVOCATION, AppRunKey
from appliance.kernel.app_facts import NotDrawnFact
from contracts.layers import PlayerNote, PlayerRestartStep, PlayerStopped, PlayerWord
from contracts.node_player import LastRestart, PlayerState
from contracts.since_clock import SinceClock

ENDED_WINDOW_MS: Final = 5000          # how long a run is gone before the Player is stopped
UNANSWERED_WINDOW_MS: Final = 5000     # how long missed probes hold before it is not responding
DESCRIPTOR_CLEAR_MS: Final = 60_000    # low_on_open_files ends after this long with no sample under pressure
# A run holding at least this share of its soft open-file limit is low on open files (1b P1b). At the
# leak root-caused in 1b (about 240 an hour against 1,024), 80 % left ~50 minutes.
RESOURCE_PRESSURE_PERCENT: Final = 80
# A run within this many descriptors of its soft limit is at it (#123): it can open nothing a photo needs.
DESCRIPTOR_LIMIT_HEADROOM: Final = 16
# Mesa's CPU rasterizers, as GL_RENDERER names them (zink over lavapipe reports "llvmpipe" too).
_SOFTWARE_RENDERERS: Final = ("llvmpipe", "softpipe", "software rasterizer", "swrast")
# The journal's step as the Player states it; `stopping` states nothing new.
_STEPS: Final[Mapping[str, PlayerRestartStep]] = MappingProxyType({
    "app_stopped": PlayerRestartStep.STOPPED, "app_started": PlayerRestartStep.STARTED,
    "not_stopped": PlayerRestartStep.COULD_NOT_STOP, "not_started": PlayerRestartStep.COULD_NOT_START})


@dataclass(frozen=True)
class Answered:
    """The run answered a probe."""
    run: AppRunKey


@dataclass(frozen=True)
class Unanswered:
    """The probe clock ran out of misses, or of the startup budget, for the run."""
    run: AppRunKey


@dataclass(frozen=True)
class RendererNamed:
    """The run named its GL_RENDERER."""
    run: AppRunKey
    renderer: str


@dataclass(frozen=True)
class CannotDraw:
    """The run's newest report says it cannot draw (`holds`), or no longer does."""
    run: AppRunKey
    holds: bool


@dataclass(frozen=True)
class NotDrawn:
    """Why the run draws nothing on a port, as its newest report has it: every port it names, whole."""
    run: AppRunKey
    frames: tuple[NotDrawnFact, ...]


ProbeFact = Answered | Unanswered | RendererNamed | CannotDraw | NotDrawn


def run_id(boot: UUID, run: AppRunKey) -> str:
    """`"<boot>.<app_epoch>"`, contracts/node_player.py RunId."""
    return f"{boot}.{run.app_epoch}"


def software_renderer(renderer: str) -> bool:
    """True iff `renderer` (a GL_RENDERER string) names a CPU rasterizer, not a GPU."""
    lowered = renderer.lower()
    return any(name in lowered for name in _SOFTWARE_RENDERERS)


def descriptor_pressure(open_descriptors: int, soft_limit: int) -> bool:
    """True iff `open_descriptors` is at least RESOURCE_PRESSURE_PERCENT of `soft_limit`, in integer
    arithmetic. ValueError("descriptor_fact") for a non-int, a negative count or a limit below 1."""
    if (type(open_descriptors) is not int or type(soft_limit) is not int
            or open_descriptors < 0 or soft_limit < 1):
        raise ValueError("descriptor_fact")
    return open_descriptors * 100 >= RESOURCE_PRESSURE_PERCENT * soft_limit


def descriptor_at_limit(open_descriptors: int, soft_limit: int) -> bool:
    """True iff `open_descriptors` is within DESCRIPTOR_LIMIT_HEADROOM of `soft_limit`; refuses what
    `descriptor_pressure` refuses."""
    descriptor_pressure(open_descriptors, soft_limit)
    return open_descriptors + DESCRIPTOR_LIMIT_HEADROOM >= soft_limit


@dataclass(frozen=True, slots=True)
class KeptRun:
    """What outlives the broker of the launch's run: facts that stand until another run starts, or,
    of `gone_ms`, until a turn finds the run current again. Times are the Node's boot clock's."""
    run: AppRunKey
    gone_ms: int | None = None           # known turns have found it not current since
    unanswered_ms: int | None = None     # it is not responding: its probes have gone unanswered since
    at_limit_ms: int | None = None       # it is out of open files: the first sample that found it so

    def document(self) -> dict:
        return {"run": self.run.document(), "gone_ms": self.gone_ms, "unanswered_ms": self.unanswered_ms,
                "at_limit_ms": self.at_limit_ms}

    @classmethod
    def of_document(cls, document: object) -> KeptRun:
        """`document()` read back; ValueError for anything else."""
        times = ("gone_ms", "unanswered_ms", "at_limit_ms")
        if (type(document) is not dict or set(document) != {"run", *times}
                or any(document[name] is not None and (type(document[name]) is not int or document[name] < 0)
                       for name in times)):
            raise ValueError("kept_run")
        return cls(AppRunKey.of_document(document["run"]), *(document[name] for name in times))


@dataclass(slots=True)
class _Run:
    """What is known of the launch's run; dropped with it."""
    key: AppRunKey
    found: bool = False              # the broker found it at its own start
    answered: bool = False
    missed_ms: int | None = None     # its probes have gone unanswered since
    not_responding: bool = False
    gone_ms: int | None = None       # known turns have found it not current since
    software: bool = False
    cannot_draw: bool = False
    at_limit_ms: int | None = None   # pinned: an app out of open files does not recover by itself
    pressure: bool = False
    relief_ms: int | None = None     # no sample under pressure since
    frames: tuple[NotDrawnFact, ...] = ()    # why it draws nothing on a port, as it last said

    def notes(self) -> tuple[PlayerNote, ...]:
        holds = {PlayerNote.LOW_ON_OPEN_FILES: self.pressure, PlayerNote.OUT_OF_OPEN_FILES: self.at_limit_ms is not None,
                 PlayerNote.NO_GRAPHICS_PROCESSOR: self.software, PlayerNote.CANNOT_DRAW: self.cannot_draw}
        return tuple(note for note in PlayerNote if holds[note])


class PlayerJudge:
    """The one judge of the Player's word and notes (this module's docstring). Called on the
    broker's loop thread alone."""

    def __init__(self, *, boot: UUID, version: str, found: AppRunKey | None, restart: Restart | None,
                 clock: SinceClock, kept: KeptRun | None = None, could_not_start: bool = False) -> None:
        """`found`: the run of this boot the broker finds at its own start (Can't tell until it
        answers or stops responding); None: the boot has not started one. `restart`: the journal's.
        `kept`: what the broker before this one kept; if it is another run's, it is over.
        `could_not_start`: the journal says the newest start failed. `clock`: the caller's running
        clock (`now_ms`) as set times."""
        self._boot, self._version, self._clock = boot, version, clock
        self._run = None if found is None else _Run(found, found=True)
        if found is not None and kept is not None and kept.run.app_epoch == found.app_epoch:
            self._run = _Run(kept.run if found.invocation_id == UNSEEN_INVOCATION else found, found=True,
                             gone_ms=kept.gone_ms, missed_ms=kept.unanswered_ms,
                             not_responding=kept.unanswered_ms is not None, at_limit_ms=kept.at_limit_ms)
        self._stopped = False        # the launch's run ended, or its start failed
        self._could_not_start = could_not_start
        self._not_prepared = False   # the Node's start failed, and no launch has named a run since
        self._never_ran_ms: int | None = None   # stopped with no run ever named, told first then
        self._restart = restart
        self._display_restarting = False   # Display's own restart took the run; the new one is to come
        self._last_restart: LastRestart | None = None
        self._restarted()

    @property
    def last_run(self) -> AppRunKey | None:
        """The launch's run, ended or not."""
        return None if self._run is None else self._run.key

    @property
    def kept(self) -> KeptRun | None:
        """What the next broker of this boot must know of the launch's run; None: there is none yet."""
        run = self._run
        return None if run is None else KeptRun(
            run.key, run.gone_ms, run.missed_ms if run.not_responding else None, run.at_limit_ms)

    @property
    def since_ms(self) -> int | None:
        """When the fault last stated began, the earliest where two hold: a Stopped Player's run was
        first found gone (no run was ever named: the Player was first told so), a Not responding one's
        probes first went unanswered, the run reached its limit of open files. None: no such fault."""
        run, word = self._stated_run(), self._word()
        times = [None if run is None else run.at_limit_ms]
        if word is PlayerWord.STOPPED:
            times.append(self._never_ran_ms if self._run is None else self._run.gone_ms)
        elif word is PlayerWord.NOT_RESPONDING and run is not None:
            times.append(run.missed_ms)
        return min((time for time in times if time is not None), default=None)

    @property
    def frames(self) -> tuple[NotDrawnFact, ...]:
        """Why the current run draws nothing on a port, as it last said; none once that run has ended or
        the Player is not Running: nobody can take a reason back then."""
        run = self._run
        if run is None or run.gone_ms is not None or self._word() is not PlayerWord.RUNNING:
            return ()
        return run.frames

    def not_prepared(self, now_ms: int) -> None:
        """The Node's start failed, so there is no Player to start: Stopped until a launch names a run."""
        self._not_prepared = True
        self._never_ran(now_ms)

    def _never_ran(self, now_ms: int) -> None:
        if self._never_ran_ms is None:
            self._never_ran_ms = now_ms

    def heard(self, fact: ProbeFact, now_ms: int) -> None:
        """What the probe thread heard of a run; of one that is not the launch's, nothing changes."""
        self._advance(now_ms)        # an answer past the window is too late to withdraw it
        run = self._run
        if run is None or fact.run.app_epoch != run.key.app_epoch:
            return
        match fact:
            case Answered():
                run.answered = True
                if not run.not_responding:
                    run.missed_ms = None
            case Unanswered():
                run.missed_ms = now_ms if run.missed_ms is None else run.missed_ms
            case RendererNamed(renderer=renderer):
                run.software = software_renderer(renderer)
            case CannotDraw(holds=holds):
                run.cannot_draw = holds
            case NotDrawn(frames=frames):
                run.frames = frames

    def descriptors(self, run: AppRunKey, open_descriptors: int, soft_limit: int, now_ms: int) -> None:
        """A sample of the run's open files against its soft limit."""
        known = self._run
        if known is None or run.app_epoch != known.key.app_epoch:
            return
        if descriptor_at_limit(open_descriptors, soft_limit) and known.at_limit_ms is None:
            known.at_limit_ms = now_ms
        if descriptor_pressure(open_descriptors, soft_limit):
            known.pressure, known.relief_ms = True, None
        elif known.pressure and known.relief_ms is None:
            known.relief_ms = now_ms

    def turn(self, *, launched: AppRunKey | None, current: AppRunKey | None, record: EffectRecord | None,
             now_ms: int, display_restarting: bool = False) -> None:
        """A known turn: the launch's run, the run found now, the journal's record, and whether an
        absent run is to be started again for Display (`AppEffectBroker.display_restarting`)."""
        self._advance(now_ms)
        run = self._run
        given_up = (self._display_restarting and not display_restarting and run is not None
                    and launched is not None and launched.app_epoch == run.key.app_epoch)
        if launched is not None:
            self._not_prepared = False
            if run is None or launched.app_epoch != run.key.app_epoch:
                run = self._run = _Run(launched)
                self._stopped = False
            elif run.key.invocation_id == UNSEEN_INVOCATION:
                run.key = launched   # the same launch, seen at last
        self._restart = None if record is None else record.restart
        self._display_restarting = display_restarting
        self._restarted()
        self._could_not_start = current is None and record is not None and record.phase == "effect_unknown"
        if current is not None:
            self._stopped = False
            if run is not None:
                run.gone_ms = None
            return
        if run is not None and run.gone_ms is None:
            run.gone_ms = now_ms
        if given_up:
            self._stopped = True     # Display took the run and starts no new one: nothing is to come
        if self._could_not_start:
            self._stopped = True     # the start failed: nothing starts it again
            if run is None:
                self._never_ran(now_ms)

    def state(self, now_ms: int) -> PlayerState:
        """The Player's statement now."""
        self._advance(now_ms)
        word, run, since = self._word(), self._stated_run(), self.since_ms
        return PlayerState(state=word, boot=str(self._boot), run=None if run is None else run_id(self._boot, run.key),
                           version=self._version, notes=() if run is None else run.notes(),
                           last_restart=self._last_restart,
                           why_stopped=self._why() if word is PlayerWord.STOPPED else None,
                           wrong_since=None if since is None else self._clock.set_time(since))

    def _stated_run(self) -> _Run | None:
        """The run the statement is about: none while stopped or between two runs."""
        return None if self._word() is PlayerWord.STOPPED or self._between_runs else self._run

    def _why(self) -> PlayerStopped:
        """Why a Stopped Player has no run."""
        if self._not_prepared:
            return PlayerStopped.NOT_PREPARED
        return PlayerStopped.COULD_NOT_START if self._could_not_start else PlayerStopped.ENDED

    @property
    def _between_runs(self) -> bool:
        """The old run is gone on purpose and the new one is still to be started."""
        return self._display_restarting or (self._restart is not None and self._restart.step == "app_stopped")

    def _word(self) -> PlayerWord:
        run = self._run
        if self._between_runs:
            return PlayerWord.STARTING_UP
        if self._stopped or self._not_prepared:
            return PlayerWord.STOPPED
        if run is None:
            return PlayerWord.STARTING_UP
        if run.not_responding:
            return PlayerWord.NOT_RESPONDING
        if run.answered:
            return PlayerWord.RUNNING
        return PlayerWord.CANT_TELL if run.found else PlayerWord.STARTING_UP

    def _advance(self, now_ms: int) -> None:
        """What the passing of time alone decides of the launch's run."""
        run = self._run
        if run is None:
            return
        if run.missed_ms is not None and now_ms - run.missed_ms >= UNANSWERED_WINDOW_MS:
            run.not_responding = True
        if run.relief_ms is not None and now_ms - run.relief_ms >= DESCRIPTOR_CLEAR_MS:
            run.pressure, run.relief_ms = False, None
        restarting = self._display_restarting or (self._restart is not None and self._restart.in_flight)
        if run.gone_ms is not None and not restarting and now_ms - run.gone_ms >= ENDED_WINDOW_MS:
            self._stopped = True

    def _restarted(self) -> None:
        """Take the journal's restart into `last_restart`, its new run named when it first started."""
        restart = self._restart
        step = None if restart is None else _STEPS.get(restart.step)
        last = self._last_restart
        if step is None or (last is not None and (last.request_id, last.step) == (restart.request_id, step)):
            return
        new_run = None
        if step is PlayerRestartStep.STARTED:
            if self._run is None:
                return
            new_run = run_id(self._boot, self._run.key)
        self._last_restart = LastRestart(request_id=restart.request_id, step=step, new_run=new_run)


__all__ = ["DESCRIPTOR_CLEAR_MS", "DESCRIPTOR_LIMIT_HEADROOM", "ENDED_WINDOW_MS", "RESOURCE_PRESSURE_PERCENT",
           "UNANSWERED_WINDOW_MS", "Answered", "CannotDraw", "KeptRun", "NotDrawn", "PlayerJudge", "ProbeFact", "RendererNamed",
           "Unanswered", "descriptor_at_limit", "descriptor_pressure", "run_id", "software_renderer"]
