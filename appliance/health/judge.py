"""The health judge: node facts in, one sequenced verdict out. Pure (no I/O, no clock of its own).

The caller passes every fact with the judge's own observation time (`now_ms`, one node clock, the
boot clock); facts carry no time the judge compares, but for the one the broker keeps on that same
clock: since when the Player has been stopped or not responding (the statement's `since_ms`).

The Player's word and notes are judged by the program that starts it (decision 0038;
`appliance.apps.player_state`), which hands its statement to this judge and to the bus alike
(`appliance.kernel.app_facts` PLAYER_STATED). This judge judges nothing about the Player: it maps the
statement to the catalogue's codes (`_STATE_CODES`, `_NOTE_CODES`), raised the moment the statement
says so and cleared the moment it no longer does, with no window of its own. `cannot_draw` maps to no
code: the Output's own `frame_no_renderer` says it; nor does a Player stopped because its software was
never prepared (`not_prepared`): there was no run to lose, and the Output's own `screen_not_told` says the
screen is dark. Each condition names the launch's run, also once
that run has ended (None: the launch never named one). `app_absent` and `app_unresponsive` hold since
the statement's `since_ms`; any other code, and a statement without one, since the judge first read it,
while the code stands. The statement is whole on every page of the broker's feed and handed over on
every read (`appliance.health.runner.BrokerFeedReader`, `observe_player`), so a repeat changes nothing,
and a feed gap, or a judge or broker that starts again, brings the card back with its first time
(issue #137).

`nothing_to_show` (display-affecting, issue #123) is per Output, in its own map keyed by the
Output's name: a connected Output whose power in force is not off (Display's snapshot `power`:
Night off and Resting are power off) and that no run holds (nothing admitted, or the shell's
`holding` false: no picture plane and no drawing of Display's own) opens it pending; it is raised
after its code's window and withdrawn (pending) or cleared (raised) once the Output is held
again, powered off or gone. Its transitions name the Output as their `run` (`{"output": name}`).
Authored black is the Player's black layer, a picture plane, so it holds; so is a Frame with
nothing kept and nothing playing, drawn as the Player's dark plane (player/planes.py `compose`).
The condition takes the cause Display states for the Output (its snapshot's `not_handed_off`,
appliance/display_host/handoff.py `not_handed_off`), never re-deriving the handoff: `no_frame`
is `no_frame_placed` (its Output document binds no Frame), `no_run` is `screen_not_told` (Display
holds no current run: the broker could not tell it); with no cause stated it stays
`nothing_to_show`. A changed cause keeps the condition's since and takes the new code
(`cause_changed`).

The Frame-black codes (`FRAME_BLACK_CODES`, display-affecting, one per `FrameBlackCause`) are per
Output too, in `_black`, from the Player's own statement (`app_frames_black`, the probe channel's
run): a Frame black while content is wanted, drawing only its fallback, or drawing nothing at all
(`frame_no_renderer`). The latest report of each run stands until a newer one (a feed gap keeps
it, pending and raised); it counts only for the run admitted on the Output, else the run it is
offered to (the snapshot's `offered`: a run that never draws is never admitted), while the Output
is connected and its power not off. A named Output opens pending and is raised after its row's
window; a changed cause keeps the condition's since and takes the new code. An Output the report
no longer names is withdrawn or cleared at once (`drawing`); a run stated stopped, another run's start,
power off, disconnection or the run's loss of the Output end it (`released`).
Authored black, Night off, a pattern and Central's card are the Player's or Display's to tell apart
(player/frame_black.py); the judge only judges the statement.

Every other feed kind (the probe channel's state, an app the broker could not observe) is ignored, never a fault.
A code outside the catalogue is refused (`ValueError`).

Per Output (B10b): Display's `outputs` snapshot (every display feed read carries one) names the
connected Outputs and each one's admitted app run, the run it is offered to while none is
admitted, its hold, why it is handed to no run and its power; display events only refine it until
the next snapshot (an invalidation drops that Output's admission and offer). Each connected
Output's underlay is `slate` (nothing admitted), `held` (the admitted run is the raised
unresponsive run) or `live`; its codes are the raised codes (node-wide in M1: one app drives every
Output) and its own `nothing_to_show` (or that condition's cause) and Frame-black code. The
underlay is taken from `admitted` only (E-B10a-7: the snapshot carries no Display fault). Its card is the first display-affecting raised code in CARD_PRECEDENCE, with its age.
The projection to Display's `OverlayInstruction` per connected Output: tint on iff it has a card;
line 1 `"{household line} · since {HH:MM}"`, the time the condition's evidence began on
the Pi's own clock (`evidence_wall_s`, `card_time`), line 2
`"{code} · Output {output}"`; the serial (one judge-wide counter) bumps
whenever an Output's tint or lines change. A
`PresentedReport` for a serial the judge projected is kept in the ring as `presented`.
"""

from __future__ import annotations

import datetime
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

from appliance.display_host.handoff_cause import NotHandedOff
from appliance.display_host.overlay.instruction import (
    MAX_TEXT,
    OverlayInstruction,
    PresentedReport,
)
from appliance.feed import FeedEvent
from appliance.kernel.app_facts import (
    APP_FRAMES_BLACK,
    RUN_FIELDS,
    PlayerStated,
    run_document,
)
from contracts.layers import PlayerNote, PlayerStopped, PlayerWord
from contracts.node_app_link import FrameBlackCause
from contracts.node_faults import FRAME_BLACK_CODES, Fault

APP_UNRESPONSIVE = "app_unresponsive"
SOFTWARE_RENDERER = "software_renderer"
APP_ABSENT = "app_absent"  # the Player is stated Stopped
APP_RESOURCE_EXHAUSTED = "app_resource_exhausted"  # the run near its open-file limit
APP_DESCRIPTOR_LIMIT = "app_descriptor_limit"  # #123: the run at its open-file limit
NOTHING_TO_SHOW = "nothing_to_show"  # #123: an Output on that no run holds, per Output
NO_FRAME_PLACED = "no_frame_placed"  # nothing_to_show's cause: the Output binds no Frame
SCREEN_NOT_TOLD = "screen_not_told"  # nothing_to_show's cause: Display holds no current run
# The code of each cause Display states for an Output it hands to no run.
_NOT_HANDED_OFF_CODES: Final = {NotHandedOff.NO_FRAME: NO_FRAME_PLACED, NotHandedOff.NO_RUN: SCREEN_NOT_TOLD}
# The code of each word and note the Player's starter states. The words and notes absent here show
# nothing: Starting up, Running, Can't tell, a Player never prepared (`PlayerStopped`), and `cannot_draw`, which the Output's own
# `frame_no_renderer` says.
_STATE_CODES: Final = {PlayerWord.STOPPED: APP_ABSENT, PlayerWord.NOT_RESPONDING: APP_UNRESPONSIVE}
_NOTE_CODES: Final = {PlayerNote.LOW_ON_OPEN_FILES: APP_RESOURCE_EXHAUSTED,
                      PlayerNote.OUT_OF_OPEN_FILES: APP_DESCRIPTOR_LIMIT,
                      PlayerNote.NO_GRAPHICS_PROCESSOR: SOFTWARE_RENDERER}
# Which raised display-affecting code an Output's card shows: the first of these it has.
# The causes of a dark Output come before `nothing_to_show`, which says only that it is dark.
CARD_PRECEDENCE: Final = (APP_ABSENT, APP_UNRESPONSIVE, APP_DESCRIPTOR_LIMIT, *FRAME_BLACK_CODES.values(),
                          *_NOT_HANDED_OFF_CODES.values(), NOTHING_TO_SHOW)
RING_CAPACITY = 256
MAX_OUTPUTS = 64  # a snapshot naming more Outputs is refused (Display ships 16)


@dataclass(frozen=True, slots=True)
class Condition:
    code: str
    run: dict | None  # the AppRunKey document of the run that holds the condition (None: no launch named one)
    state: Literal["pending", "raised"]
    age_ms: int  # since the condition opened (pending), on the judge's clock


@dataclass(frozen=True, slots=True)
class OutputVerdict:
    output: str  # OutputKey.output_id: the name the health layer is taken for
    underlay: Literal["live", "held", "slate"]
    codes: tuple[str, ...]  # raised codes this Output shows
    card: str | None  # the first display-affecting raised code by CARD_PRECEDENCE; None: no tint
    card_age_ms: int | None  # now minus the card's condition's opening, on the judge's clock


@dataclass(frozen=True, slots=True)
class Verdict:
    sequence: int  # bumps on every transition and every change of an Output's verdict
    conditions: tuple[Condition, ...]
    outputs: tuple[OutputVerdict, ...] = ()  # each connected Output of the latest snapshot


@dataclass(frozen=True, slots=True)
class DisplayOutput:
    """One Output of Display's `outputs` snapshot, as the judge keeps it."""

    output: str
    connected: bool
    admitted: dict | None  # the admitted app run's AppRunKey document
    offered: dict | None  # the AppRunKey document of the run it is offered to (not yet drawn on)
    holding: bool  # the shell's hold: a picture plane or Display's own drawing keeps the Output
    not_handed_off: NotHandedOff | None  # why Display hands it to no run (None: no such cause)
    power: Literal["on", "off"] | None  # the power in force (None: no report or none in force)


@dataclass(frozen=True, slots=True)
class Presented:
    sequence: int  # the verdict sequence in force when the report arrived
    output: str
    serial: int
    at_ms: int


@dataclass(frozen=True, slots=True)
class Transition:
    sequence: int  # the verdict sequence this transition produced
    code: str
    run: dict | None
    state: Literal["pending", "raised", "cleared", "withdrawn"]
    reason: str  # a Player's: its PlayerWord or PlayerNote value (cleared: the word it is in now) or
    # run_changed; an Output's: not_held | frame_black | window_elapsed | cause_changed | held
    # | powered_off | disconnected | drawing | released
    at_ms: int


@dataclass(slots=True)
class _Open:
    run: dict | None
    since_ms: int
    raised: bool = False


@dataclass(slots=True)
class _Unheld(_Open):
    """One Output's dark condition: `run` names the Output (`{"output": name}`), `code` its cause."""

    code: str = field(kw_only=True)


@dataclass(slots=True)
class _Black(_Unheld):
    """One Output's Frame-black condition, `holder` the app run whose report it stands on."""

    holder: dict = field(kw_only=True)


def _run_key(run: dict) -> tuple:
    """A run document as a dict key."""
    return tuple(run[key] for key in RUN_FIELDS)


def _frames_black_codes(frames: object) -> dict[str, str] | None:
    """An `app_frames_black` report's frames as {Output: code}; None if malformed or naming a
    cause this catalogue has no row for (the report is ignored)."""
    if not isinstance(frames, list):
        return None
    codes: dict[str, str] = {}
    for entry in frames:
        if not isinstance(entry, dict) or set(entry) != {"output", "cause"}:
            return None
        output, cause = entry["output"], entry["cause"]
        if not isinstance(output, str) or not output or output in codes or not isinstance(cause, str):
            return None
        try:
            codes[output] = FRAME_BLACK_CODES[FrameBlackCause(cause)]
        except (ValueError, KeyError):
            return None
    return codes


def _card_order(codes: tuple[str, ...]) -> tuple[str, ...]:
    """`codes` in CARD_PRECEDENCE, then any other code by name."""
    return (tuple(code for code in CARD_PRECEDENCE if code in codes)
            + tuple(code for code in codes if code not in CARD_PRECEDENCE))


def evidence_wall_s(since_ms: int, now_ms: int, wall_ms: int) -> int:
    """PURE. The Pi's wall-clock second at which evidence that began at `since_ms` on the judge's
    boot clock began, given that the boot clock reads `now_ms` while the wall clock reads
    `wall_ms`: (wall_ms - (now_ms - since_ms)) // 1000. Only the boot clock's own interval is
    used; the wall clock is read once, now."""
    return (wall_ms - (now_ms - since_ms)) // 1000


def card_time(wall_s: int, zone: datetime.tzinfo) -> str:
    """PURE. `wall_s` (seconds since the epoch) as the card shows it in `zone`: "HH:MM"."""
    return datetime.datetime.fromtimestamp(wall_s, zone).strftime("%H:%M")


def _positive(*values: object) -> bool:
    return all(type(value) is int and value > 0 for value in values)


_REASONS = frozenset(reason.value for reason in NotHandedOff)
# Every field the judge reads from a snapshot entry; an entry missing any one is refused.
_SNAPSHOT_FIELDS = ("output_id", "connected", "admitted", "offered", "holding", "not_handed_off", "power")


def _snapshot_run(value: object) -> dict | None:
    """A snapshot entry's `admitted` or `offered`: None, or its AppRunKey document
    (`ValueError("display_snapshot")` when malformed)."""
    if value is None:
        return None
    run = run_document({key: value.get(key) for key in RUN_FIELDS} if isinstance(value, dict) else None)
    if run is None:
        raise ValueError("display_snapshot")
    return run


def display_outputs(snapshot: object) -> tuple[DisplayOutput, ...]:
    """Display's `outputs` snapshot, checked: `ValueError("display_snapshot")` if malformed (an
    entry without any of `_SNAPSHOT_FIELDS`, or a `not_handed_off` outside `NotHandedOff`,
    included)."""
    if not isinstance(snapshot, list) or len(snapshot) > MAX_OUTPUTS:
        raise ValueError("display_snapshot")
    outputs: dict[str, DisplayOutput] = {}
    for entry in snapshot:
        if not isinstance(entry, dict) or not all(key in entry for key in _SNAPSHOT_FIELDS):
            raise ValueError("display_snapshot")
        name, connected, holding, power = (entry["output_id"], entry["connected"], entry["holding"],
                                           entry["power"])
        reason = entry["not_handed_off"]
        if (not (isinstance(name, str) and name and type(connected) is bool) or name in outputs
                or type(holding) is not bool or power not in ("on", "off", None)
                or not (reason is None or (type(reason) is str and reason in _REASONS))):
            raise ValueError("display_snapshot")
        outputs[name] = DisplayOutput(name, connected, _snapshot_run(entry["admitted"]),
                                      _snapshot_run(entry["offered"]), holding,
                                      None if reason is None else NotHandedOff(reason), power)
    return tuple(outputs.values())


class HealthJudge:
    def __init__(self, *, period_ms: int, miss_limit: int, startup_ms: int,
                 pulse_deadline_ms: int, catalogue: Mapping[str, Fault]):
        if not _positive(period_ms, miss_limit, startup_ms, pulse_deadline_ms):
            raise ValueError("judge_timing")
        if not all(isinstance(fault, Fault) and fault.code == code
                   for code, fault in catalogue.items()):
            raise ValueError("fault_catalogue")
        self.catalogue = catalogue
        for code in (*_STATE_CODES.values(), *_NOTE_CODES.values()):
            self._fault(code)
        for code in (NOTHING_TO_SHOW, *_NOT_HANDED_OFF_CODES.values()):  # judged every turn (`_advance`)
            self._fault(code)
        for code in FRAME_BLACK_CODES.values():
            self._fault(code)
        self.sequence = 0
        self._open: dict[str, _Open] = {}  # the Player's codes, raised while it is stated so
        self._nothing: dict[str, _Unheld] = {}  # nothing_to_show or its cause, by Output name
        self._black: dict[str, _Black] = {}  # the Frame-black codes, by Output name
        self._reports: dict[tuple, dict[str, str]] = {}  # each run's latest {Output: code}
        self._outputs: dict[str, DisplayOutput] = {}  # the latest snapshot, refined by events
        self._projected: dict[str, OverlayInstruction] = {}  # last instruction per Output
        self._serial = 0
        self._presented: dict[str, int] = {}  # last serial recorded presented per Output
        self._ring: deque[Transition | Presented] = deque(maxlen=RING_CAPACITY)
        self.ring_dropped = 0
        self._now = 0

    def _fault(self, code: str) -> Fault:
        try:
            return self.catalogue[code]
        except KeyError:
            raise ValueError("fault_code_unknown") from None

    # -- input --------------------------------------------------------------------------

    def observe(self, event: FeedEvent, now_ms: int) -> None:
        now = self._tick(now_ms)
        value = event.value if isinstance(event.value, dict) else {}
        if event.kind == APP_FRAMES_BLACK and (run := run_document(value.get("run"))) is not None:
            self._frames_black(run, value.get("frames"), now)
        self._advance(now)

    def observe_player(self, stated: PlayerStated, now_ms: int) -> None:
        """The Player as its starter states it now (a `player_stated` document), on every read."""
        now = self._tick(now_ms)
        self._player(stated, now)
        self._advance(now)

    def observe_outputs(self, snapshot: object, now_ms: int) -> None:
        """Display's `outputs` snapshot replaces the Output set (malformed: `display_snapshot`,
        nothing changed). A gap in the display feed needs nothing more: every read has one."""
        outputs = display_outputs(snapshot)
        self._display(now_ms, lambda: {output.output: output for output in outputs})

    def observe_display(self, event: FeedEvent, now_ms: int) -> None:
        """A display event refines the snapshot until the next one: an invalidated surface drops
        its Output's admission. Every other display event (presentations, diagnostics) is
        evidence for the display feed's own readers, not a verdict input."""
        value = event.value if isinstance(event.value, dict) else {}
        output = value.get("output")
        name = output.get("output_id") if isinstance(output, dict) else None
        known = self._outputs.get(name) if isinstance(name, str) else None
        if event.kind != "SurfaceFact" or value.get("state") != "invalidated" or known is None:
            self._tick(now_ms)
            return
        self._display(now_ms, lambda: {**self._outputs,
                                       name: DisplayOutput(name, known.connected, None, None, False,
                                                           known.not_handed_off, known.power)})

    # -- output -------------------------------------------------------------------------

    def verdict(self, now_ms: int) -> Verdict:
        now = self._tick(now_ms)
        self._advance(now)
        return Verdict(self.sequence, tuple(
            Condition(code, None if condition.run is None else dict(condition.run), "raised" if condition.raised else "pending",
                      now - condition.since_ms)
            for code, condition in sorted(self._open.items())), self._output_verdicts())

    def instructions(self, now_ms: int, *, wall_ms: int,
                     zone: datetime.tzinfo = datetime.timezone.utc) -> tuple[OverlayInstruction, ...]:
        """Display's overlay instruction for each connected Output of the latest snapshot; an
        Output keeps its serial while its tint and lines are unchanged. `wall_ms` is the Pi's
        wall clock read with `now_ms` and `zone` its local zone: they place the card's time."""
        projected: dict[str, OverlayInstruction] = {}
        verdict = self.verdict(now_ms)
        for output in verdict.outputs:
            if len(output.output) > MAX_TEXT:
                continue  # a name the health layer protocol cannot carry
            tint, lines = self._card(output, self._now, wall_ms, zone)
            previous = self._projected.get(output.output)
            if previous is None or (previous.tint, previous.lines) != (tint, lines):
                self._serial += 1
                previous = OverlayInstruction(output.output, self._serial, tint, lines)
            projected[output.output] = previous
        self._projected = projected
        self._presented = {name: serial for name, serial in self._presented.items()
                           if name in projected}
        return tuple(projected.values())

    def presented(self, report: PresentedReport, now_ms: int) -> bool:
        """The overlay client presented `serial` on `output`: kept in the ring once, if the judge
        projected that serial (or a later one) for that Output."""
        now = self._tick(now_ms)
        instruction = self._projected.get(report.output)
        if (instruction is None or report.serial > instruction.serial
                or self._presented.get(report.output, -1) >= report.serial):
            return False
        self._presented[report.output] = report.serial
        self._append(Presented(self.sequence, report.output, report.serial, now))
        return True

    def transitions(self) -> tuple[Transition | Presented, ...]:
        """The bounded ring (condition transitions and `presented` reports), oldest first;
        `ring_dropped` counts what fell off."""
        return tuple(self._ring)

    # -- rules --------------------------------------------------------------------------

    def _tick(self, now_ms: int) -> int:
        if type(now_ms) is not int:
            raise ValueError("judge_clock")
        self._now = max(self._now, now_ms)  # one clock, never read backwards
        return self._now

    def _display(self, now_ms: int, outputs) -> None:
        now = self._tick(now_ms)
        self._advance(now)
        before = self._shown()
        self._outputs = outputs()
        self._held(now)
        self._judge_black(now)
        if self._shown() != before:
            self.sequence += 1

    def _shown(self) -> tuple:
        """The Output verdicts without their card's age (which moves with the clock)."""
        return tuple((verdict.output, verdict.underlay, verdict.codes, verdict.card)
                     for verdict in self._output_verdicts())

    def _output_verdicts(self) -> tuple[OutputVerdict, ...]:
        raised = {code: condition for code, condition in sorted(self._open.items())
                  if condition.raised}
        unresponsive = raised.get(APP_UNRESPONSIVE)
        verdicts = []
        for output in sorted(self._outputs.values(), key=lambda output: output.output):
            if not output.connected:
                continue
            if output.admitted is None:
                underlay = "slate"
            elif unresponsive is not None and output.admitted == unresponsive.run:
                underlay = "held"
            else:
                underlay = "live"
            shown = dict(raised)
            nothing = self._nothing.get(output.output)
            if nothing is not None and nothing.raised:
                shown[nothing.code] = nothing
            black = self._black.get(output.output)
            if black is not None and black.raised:
                shown[black.code] = black
            codes = tuple(sorted(shown))
            card = next((code for code in _card_order(codes)
                         if self._fault(code).display_affecting), None)
            verdicts.append(OutputVerdict(
                output.output, underlay, codes, card,
                None if card is None else self._now - shown[card].since_ms))
        return tuple(verdicts)

    def _card(self, output: OutputVerdict, now: int, wall_ms: int,
              zone: datetime.tzinfo) -> tuple[bool, tuple[str, str]]:
        if output.card is None or output.card_age_ms is None:
            return False, ("", "")
        fault = self._fault(output.card)
        since = card_time(evidence_wall_s(now - output.card_age_ms, now, wall_ms), zone)
        return True, (f"{fault.household_line} · since {since}"[:MAX_TEXT],
                      f"{output.card} · Output {output.output}"[:MAX_TEXT])

    def _held(self, now: int) -> None:
        """Open, withdraw, clear or re-code each Output's `nothing_to_show` (or the cause Display
        states for it) from the latest Output set."""
        for name, output in self._outputs.items():
            if (name not in self._nothing and output.connected and output.power != "off"
                    and (output.admitted is None or not output.holding)):
                code = _NOT_HANDED_OFF_CODES.get(output.not_handed_off, NOTHING_TO_SHOW)
                self._nothing[name] = _Unheld({"output": name}, now, code=code)
                self._record(code, {"output": name}, "pending", "not_held", now)
        for name, condition in list(self._nothing.items()):
            output = self._outputs.get(name)
            if output is None or not output.connected:
                reason = "disconnected"
            elif output.power == "off":
                reason = "powered_off"
            elif output.admitted is not None and output.holding:
                reason = "held"
            else:
                code = _NOT_HANDED_OFF_CODES.get(output.not_handed_off, NOTHING_TO_SHOW)
                if code != condition.code:
                    condition.code = code
                    self._record(code, condition.run, "raised" if condition.raised else "pending",
                                 "cause_changed", now)
                continue
            del self._nothing[name]
            self._record(condition.code, condition.run,
                         "cleared" if condition.raised else "withdrawn", reason, now)

    def _frames_black(self, run: dict, frames: object, now: int) -> None:
        """A run's report: it stands (a malformed one is ignored), and every Output is re-judged."""
        codes = _frames_black_codes(frames)
        if codes is not None:
            self._reports[_run_key(run)] = codes
            self._judge_black(now)

    @staticmethod
    def _reporting_run(output: DisplayOutput) -> dict | None:
        """The run whose report counts on `output`: the admitted run, else the run it is offered to
        (a run whose renderer was never made draws nothing, so it is never admitted)."""
        return output.admitted if output.admitted is not None else output.offered

    def _admitted_report(self, output: DisplayOutput) -> dict[str, str] | None:
        """The report that counts on `output`: its reporting run's, while it is connected and its
        power is not off; None when none does."""
        run = self._reporting_run(output)
        if not output.connected or output.power == "off" or run is None:
            return None
        return self._reports.get(_run_key(run))

    def _judge_black(self, now: int) -> None:
        """Bring `_black` in line with the reports and the latest Output set."""
        for name, condition in list(self._black.items()):
            output = self._outputs.get(name)
            codes = None if output is None or self._reporting_run(output) != condition.holder else (
                self._admitted_report(output))
            if codes is None:
                self._end_black(name, condition, "released", now)
            elif name not in codes:
                self._end_black(name, condition, "drawing", now)
        for name, output in self._outputs.items():
            code = (self._admitted_report(output) or {}).get(name)
            if code is None:
                continue
            condition = self._black.get(name)
            if condition is None:
                self._black[name] = _Black({"output": name}, now, code=code,
                                           holder=self._reporting_run(output))
                self._record(code, {"output": name}, "pending", "frame_black", now)
            elif condition.code != code:
                condition.code = code
                self._record(code, condition.run, "raised" if condition.raised else "pending",
                             "cause_changed", now)

    def _end_black(self, name: str, condition: _Black, reason: str, now: int) -> None:
        del self._black[name]
        self._record(condition.code, condition.run, "cleared" if condition.raised else "withdrawn",
                     reason, now)

    def _release_black(self, ended, now: int) -> None:
        """The reports and conditions of each run `ended` says is over are gone: it can say no more."""
        for key in [key for key in self._reports if ended(key)]:
            del self._reports[key]
        for name, condition in list(self._black.items()):
            if ended(_run_key(condition.holder)):
                self._end_black(name, condition, "released", now)

    def _player(self, stated: PlayerStated, now: int) -> None:
        """Bring the Player's codes in line with its statement."""
        run, state = stated["run"], PlayerWord(stated["state"])
        shows = state in _STATE_CODES and stated["why"] != PlayerStopped.NOT_PREPARED
        wanted = {_STATE_CODES[state]: state.value} if shows else {}
        wanted |= {_NOTE_CODES[note]: note for note in stated["notes"] if note in _NOTE_CODES}
        for code, condition in list(self._open.items()):
            if code not in wanted:
                del self._open[code]
                self._record(code, condition.run, "cleared", state.value, now)
        for code, reason in wanted.items():
            dated = stated["since_ms"] if code == _STATE_CODES.get(state) else None
            since = None if dated is None else min(dated, now)
            condition = self._open.get(code)
            if condition is None:
                self._open[code] = _Open(run, now if since is None else since, raised=True)
                self._record(code, run, "raised", reason, now)
                continue
            if since is not None:
                condition.since_ms = since
            if condition.run != run:  # still so, now as another run
                condition.run = run
                self._record(code, run, "raised", "run_changed", now)
        if run is not None:
            over = _run_key(run)
            self._release_black(lambda key: key != over or state is PlayerWord.STOPPED, now)

    def _advance(self, now: int) -> None:
        for condition in (*self._nothing.values(), *self._black.values()):
            if not condition.raised and now - condition.since_ms >= self._fault(condition.code).raise_window_ms:
                condition.raised = True
                self._record(condition.code, condition.run, "raised", "window_elapsed", now)

    def _record(self, code: str, run: dict | None, state: str, reason: str, now: int) -> None:
        self.sequence += 1
        self._append(Transition(self.sequence, code, None if run is None else dict(run), state, reason, now))

    def _append(self, entry: Transition | Presented) -> None:
        if len(self._ring) == self._ring.maxlen:
            self.ring_dropped += 1
        self._ring.append(entry)


__all__ = ["APP_ABSENT", "APP_DESCRIPTOR_LIMIT", "APP_RESOURCE_EXHAUSTED", "APP_UNRESPONSIVE",
           "CARD_PRECEDENCE", "FRAME_BLACK_CODES", "MAX_OUTPUTS", "NOTHING_TO_SHOW", "NO_FRAME_PLACED",
           "RING_CAPACITY", "SCREEN_NOT_TOLD", "SOFTWARE_RENDERER", "Condition", "DisplayOutput", "HealthJudge",
           "OutputVerdict", "Presented", "Transition", "Verdict", "card_time", "display_outputs",
           "evidence_wall_s"]
