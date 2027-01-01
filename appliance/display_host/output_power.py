"""The Pi's display power controller: works each Output toward its Output document and reports back
(roadmap 1b; run ledger .claude/runs/display-1b.md, slice D2; design "Display identity and
power", rule 2 and the PARKED apply rule). Each port has a power timetable, read at the Pi's own wall
clock (appliance/display_host/power_timetable.py), with 1b's console test on top. The Pi works the
timetable out itself from the power setup it holds (decision 0059); without one, a Central of an
older release, the document's own timetable is used.

Pure core, effects at the edges. `in_force` and `next_deadline` are pure functions of the document,
the Pi's own test start and its two clocks. `OutputPowerController` applies them through three
ports: `PowerMethodAdapter` (one per method; appliance/display_host/power_methods.py),
`BlackPicture` (the shell's black curtain; appliance/display_host/weston.py) and `ReportSink` (the
display bus session; appliance/display_host/bus.py). The controller never blocks
the Weston dispatch loop: it runs its adapters on its own worker thread, one Output at a time, and
every adapter call is bounded by its `timeout`.

The rules it owns (one home each):
- **Whose timetable:** with a power setup (`setup`), each port's timetable is the one the Pi works out
  for the Frame its document binds there (rules/power_setup.py), in place of the document's; it is worked
  out again when the setup or the document changes, once a day, and when the wall clock is set back, so it
  never runs out, Central or no Central. A press on the Pi's own page (`pressed`, decision 0061) is part of
  that setup. While the kernel says the wall clock is not synchronised, and nobody pressed, the
  document's timetable is followed instead, as long as it lasts: Central rewrites its `now` at every set
  time, so a Pi with no time source still switches with the house. The console test stays the document's.
- **In force:** the console test while its own count runs, else the timetable at the Pi's wall
  clock. The test starts counting on the Pi's monotonic clock when the Pi first applies it (per
  request id, so a re-put of the same test in a new bus epoch does not restart a running count);
  it has ended when `for_seconds` have passed since then. No document = nothing in force = leave
  the display as it is; past the timetable's `until`, the display is also left as it is
  (TIMETABLE_RAN_OUT), which only a document's own timetable does.
- **When to act:** once at start, on the display (re)appearing on the Output, when the test ends,
  when the wall clock reaches a set time whose power differs from the one carried out (SET_TIME;
  every tick re-reads it, so a wall-clock step is seen within a tick), and on a change-number rise
  only when the new document wants something else at the Pi's clock (`acts_on_new_document`).
  A new setup acts by the same comparison. A rise that wants the same moves the report's `for_change` and keeps its in-force and result.
  Never between those, so it never fights a person with the remote.
- **Black picture** (#83; an opaque black from Display Host, never the Player and never a layer):
  with Darkness.BLACK_PICTURE a timetable off shows the shell's black curtain over the Output and
  runs no power method (the display stays on); its on takes the curtain down. The result is
  CONFIRMED when the shell confirmed the curtain, DID_NOT_ANSWER when it did not (a claim about
  the shell, never about pixels). With Darkness.DISPLAY_OFF, an off no method can carry out
  (NOT_SUPPORTED) or the display did not answer (DID_NOT_ANSWER) shows black instead and keeps its
  result, so the Power tab still says the display was not switched (console design §7: "showing
  black otherwise"). The port says it is off on purpose only once it is dark (`dark`). Every other look
  asks for a curtain still up to come down; one the shell keeps up is said (`covered`), never retried.
- **How to act:** read first and write only when the display reads other than wanted. A display
  that reads as wanted gives `confirmed` with no write; after a DDC/CI standby blip the display
  reappears, reads standby, and is left alone: no loop.
- **A stopped signal comes back at every on,** whatever method that on uses: the method may have
  changed since the off, or a display that was silent then may answer now.
- **Best detected:** a document method of `best-detected` resolves to the first method of
  `METHOD_PRECEDENCE` that answered the read-only check (`read`); none answered gives
  `not-supported`.
- **#118:** with `never_off_on_other_input`, an off is refused with `another-input` when the
  method says the display shows another input; when it cannot tell (None), the off goes ahead.
- **#117:** with `switch_input_on_power_on`, an on is followed by `claim_input` (its failure does
  not change the power result).
- **What the display itself answered** (decision 0038, step 5): kept per display, from the asks
  above alone and never one more: the check's first reading, the read before a write, the confirmed
  read-back, the other-input answer. A signal-off result and a black picture are the Pi's doing,
  never an answer. Another display on the port starts anew. `display_facts` states it;
  appliance/display_host/layer_states.py judges it. A display that leaves its port while the power
  in force has it off is remembered as one that drops its signal when off.
- **An external controller** (decision 0065; contracts/node_switch.py): with the method EXTERNAL this Pi
  switches nothing itself. An off puts the black curtain up first and then asks; the curtain stays until the
  next on, whatever comes of the ask. An on takes it down, restarts a stopped signal and asks. Every trigger
  asks anew but one: a display that reappears wanting what was last carried out is left alone, because being
  switched makes it leave and come back. The look ends when the ask is settled (`switched`, or nobody
  answered: external_switch.py), and only then is its result reported. The display itself is asked nothing,
  so nothing is claimed of it.
- Never DDC/CI "hard off" (VCP D6 = 5); never a retry loop: one attempt per trigger.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Final, Protocol

from appliance.display_host.external_switch import ExternalSwitches, Outcome
from appliance.display_host.layer_states import DisplayAnswer, DisplayFacts
from appliance.display_host.power_timetable import acts_on_new_document, next_set_time, wanted
from appliance.kernel.clock import boottime_ms, wall_clock_state
from contracts.layers import DisplayWord
from contracts.node_output import (
    BEST_DETECTED,
    METHOD_PRECEDENCE,
    Darkness,
    DisplayIdentity,
    DisplayMode,
    InForce,
    InForceKind,
    MethodChoice,
    OutputDocument,
    OutputReport,
    Power,
    PowerAttempt,
    PowerMethod,
    PowerResult,
    decode_set_time,
)
from contracts.node_power import PowerSetup
from contracts.node_switch import SwitchSaid
from rules.power_setup import output_power, still_serves

PROBE_SECONDS: Final = 5.0     # one read-only check of one method on one Output
READ_SECONDS: Final = 5.0      # one read-back
WRITE_SECONDS: Final = 10.0    # one power write, its read-back included
TICK_SECONDS: Final = 1.0      # the worker's longest sleep: a test end or a set time is seen within it

log = logging.getLogger(__name__)


class Clock(Protocol):
    def monotonic(self) -> float: ...   # the test's count; the Pi's own clock, never compared elsewhere

    def time(self) -> float: ...        # the Pi's wall clock, UTC seconds; compared only with set times

    def time_known(self) -> bool: ...   # False while the kernel says no time client keeps the wall clock right

    def wait(self, condition: threading.Condition, seconds: float) -> None:
        """The worker's sleep: wait on `condition` (held) for at most `seconds` of this clock."""
        ...


class PiClock:
    """The Pi's own clocks and a real wait (the production Clock)."""

    def monotonic(self) -> float:
        return boottime_ms() / 1000      # the Node's running clock, as its statements' times are

    def time(self) -> float:
        return time.time()

    def time_known(self) -> bool:
        return wall_clock_state() != "unsynchronised"

    def wait(self, condition: threading.Condition, seconds: float) -> None:
        condition.wait(seconds)


class PowerMethodAdapter(Protocol):
    """One power method on this Pi. Every call returns within its `timeout` (a tool that hangs is
    killed and reads as no answer) and never raises for a display that does not answer."""

    @property
    def method(self) -> PowerMethod: ...

    def read(self, output_id: str, *, timeout: float) -> Power | None:
        """The display's power as this method reads it (CEC: give device power status; DDC/CI: getvcp
        D6); None when it gives no answer. Signal off reads the compositor's own output power, which
        says nothing about the panel (None: the compositor has no such Output)."""
        ...

    def set(self, output_id: str, power: Power, *, timeout: float) -> PowerResult:
        """Write `power` and read it back: CONFIRMED when the read-back matches, SIGNAL_STOPPED for
        signal off once the compositor did it, DID_NOT_ANSWER otherwise. Never D6 = 5."""
        ...

    def showing_other_input(self, output_id: str, *, timeout: float) -> bool | None:
        """Whether the display shows another input than this Pi's (#118); None when it cannot tell."""
        ...

    def claim_input(self, output_id: str, *, timeout: float) -> bool:
        """Ask the display to show this Pi's input (#117); whether it acknowledged."""
        ...


class BlackPicture(Protocol):
    """The shell's opaque black curtain above every view on an Output (WestonBackend in production).
    Every call returns within its `timeout` and never raises."""

    def show(self, output_id: str, black: bool, *, timeout: float) -> bool:
        """Put the curtain up (`black`) or take it down; whether the shell confirmed it."""
        ...

    def shown(self, output_id: str) -> bool | None:
        """Whether the shell last said the curtain is up; None while it has no such Output."""
        ...


class ReportSink(Protocol):
    """Where the controller's results go: the display bus session in production."""

    def put_report(self, report: OutputReport) -> None: ...   # the Output's latest report; never blocks

    def emit_attempt(self, attempt: PowerAttempt) -> None: ...  # one `display.record.power` event; never blocks


class Trigger(StrEnum):
    """Why the controller looked at an Output."""
    START = "start"
    CHANGE = "change"
    APPEARED = "appeared"
    ENDED = "ended"
    SET_TIME = "set-time"


@dataclass(frozen=True)
class Decision:
    """What one look at an Output decided: what is in force (None: no document) and the power to
    carry out (None: leave the display as it is: no document, or the timetable ran out)."""
    in_force: InForce | None
    power: Power | None


def in_force(document: OutputDocument | None, started: Mapping[str, float], monotonic_now: float,
             wall_now: float) -> Decision:
    """The test while its own count runs (a test absent from `started` has not started, so it is
    running), else `power_timetable.wanted` at the Pi's wall clock. `started` maps the test's id to
    the monotonic second the Pi first applied it. Pure."""
    if document is None:
        return Decision(None, None)
    test = document.power.test
    if test is not None:
        start = started.get(test.request_id)
        left = test.for_seconds if start is None else start + test.for_seconds - monotonic_now
        if left > 0:
            remaining = min(test.for_seconds, math.ceil(left))
            return Decision(InForce(InForceKind.TEST, test.power, test.request_id, remaining, None), test.power)
    timetable = wanted(document.power, wall_now)
    return Decision(InForce(timetable.kind, timetable.power, None, None, timetable.since), timetable.power)


def next_deadline(document: OutputDocument | None, started: Mapping[str, float], monotonic_now: float,
                  wall_now: float) -> float | None:
    """Seconds until the running test ends or the timetable's next set time, whichever is first
    (None: neither). The worker sleeps min(TICK_SECONDS, this). Pure."""
    if document is None:
        return None
    waits: list[float] = []
    test = document.power.test
    if test is not None and (start := started.get(test.request_id)) is not None:
        left = start + test.for_seconds - monotonic_now
        if left > 0:
            waits.append(left)
    following = next_set_time(document.power, wall_now)
    if following is not None:
        waits.append(following - wall_now)
    return min(waits, default=None)


def _carried(in_force: InForce | None) -> tuple[object, ...] | None:
    """What a look carried out, for comparing with what is wanted now: the kind, the power and the
    test's id (never the count or `since`)."""
    return None if in_force is None else (in_force.kind, in_force.power, in_force.request_id)


def _resolve(choice: MethodChoice, answers: tuple[PowerMethod, ...]) -> PowerMethod | None:
    """The method a document's choice names on this display: best detected is the first that
    answered (`answers` keeps METHOD_PRECEDENCE order); a named method only if it answered."""
    if choice == BEST_DETECTED:
        return answers[0] if answers else None
    return choice if choice in answers else None


_WORDS: Final = {Power.ON: DisplayWord.ON, Power.OFF: DisplayWord.OFF}
_WENT_DARK: Final = frozenset({PowerResult.CONFIRMED, PowerResult.SIGNAL_STOPPED})     # an off that was done
_STILL_LIT: Final = frozenset({PowerResult.DID_NOT_ANSWER, PowerResult.NOT_SUPPORTED})   # one to show black for
_Heard = Callable[[DisplayWord | None], None]      # what the display answered to one ask; None: nothing


@dataclass
class _Display:
    """The display on one port, as the controller has heard it; guarded by the controller's lock.
    Another display taking its place is another `_Display`, so a look still under way on the old one
    says nothing of the new."""
    identity: DisplayIdentity | None = None
    answer: DisplayAnswer | None = None
    asked_in_vain: bool = False
    drops_signal: bool = False
    last_change: PowerResult | None = None


@dataclass(frozen=True, slots=True)
class _Asking:
    """A look that asked an external controller: what it carried out. `no_picture`: an on whose signal stayed
    stopped or whose curtain stayed up, so whatever the switch does, no photo is seen; never of a port whose
    display is away, which is looked at again when it is back. `done`: what the switch did (None: not settled)."""
    document: OutputDocument
    in_force: InForce
    display: _Display
    no_picture: bool
    done: PowerResult | None = None


@dataclass
class _Port:
    """One Output as the controller knows it; guarded by the controller's lock."""
    connected: bool = False
    display: _Display = field(default_factory=_Display)      # the one there now, else the last one seen
    identity: DisplayIdentity | None = None
    modes: tuple[DisplayMode, ...] = ()
    size_mm: tuple[int, int] | None = None
    current_mode: tuple[int, int] | None = None
    sent: OutputDocument | None = None        # the document as Central sent it
    document: OutputDocument | None = None    # the same, with the timetable this Pi carries out
    worked_out_at: float | None = None        # the wall clock its timetable was worked out at; None: Central's
    started: dict[str, float] = field(default_factory=dict)   # the test's id -> first apply
    acted: tuple[object, ...] | None = None   # `_carried` of the last look's in-force
    answers: tuple[PowerMethod, ...] = ()
    method: PowerMethod | None = None
    for_change: int | None = None
    result: PowerResult | None = None
    in_force: InForce | None = None
    off: bool = False                         # the last look that asked for a power asked for off
    went_off: bool = False                    # and that off was done by the display or its signal
    asking: _Asking | None = None             # the last look that asked an external controller


class OutputPowerController:
    """Every Output's power, from its document, through the adapters, to the sink."""

    def __init__(self, adapters: Mapping[PowerMethod, PowerMethodAdapter], sink: ReportSink, clock: Clock,
                 black: BlackPicture, switches: ExternalSwitches, *,
                 drops_signal: frozenset[DisplayIdentity] = frozenset()) -> None:
        """`switches` is this controller's alone, called under its lock. `drops_signal`: the displays known to
        leave their port when they are switched off."""
        self._switches = switches
        self._drops_signal = drops_signal
        self._adapters = dict(adapters)
        self._black = black
        self._sink = sink
        self._clock = clock
        self._ports: dict[str, _Port] = {}
        self._setup: PowerSetup | None = None     # what this Pi's times are worked out from; None: none came
        self._pressed = False                     # a person holds this Pi's Frames: whatever its clock says
        self._looking: str | None = None          # the Output the worker is looking at now
        self._due: dict[str, Trigger] = {}        # Outputs waiting for a look, oldest first
        self._reports: dict[str, OutputReport] = {}
        self._wake = threading.Condition()
        self._stopping = False
        self._worker: threading.Thread | None = None

    def start(self) -> None:
        """Start the worker thread; returns at once."""
        with self._wake:
            for output_id in self._ports:
                self._queue(output_id, Trigger.START)
            self._worker = threading.Thread(target=self._run, name="output-power", daemon=True)
            self._worker.start()

    def stop(self, timeout: float = 5.0) -> None:
        with self._wake:
            self._stopping = True
            self._wake.notify_all()
        if self._worker is not None:
            self._worker.join(timeout)

    def document(self, output_id: str, document: OutputDocument) -> None:
        """A document for `output_id` arrived (the desired view's callback); acts when its change
        rose and it wants something else at the Pi's clock. Thread-safe, never blocks."""
        if document.output_id != output_id:
            raise ValueError("output_document_output")
        with self._wake:
            port = self._ports.setdefault(output_id, _Port())
            seen, carried = port.sent, port.document
            port.sent = document
            current = self._work_out(port, document)
            # A count belongs to its request id: a re-put (a new bus epoch) keeps it running.
            test = document.power.test
            port.started = {test.request_id: port.started[test.request_id]} if (
                test is not None and test.request_id in port.started) else {}
            if document.method is not PowerMethod.EXTERNAL and port.asking is not None:
                unsettled = self._switches.awaiting(output_id)
                self._switches.forget(output_id)
                port.asking = None
                if unsettled:                       # nobody will answer it: the method chosen now does it
                    self._queue(output_id, Trigger.CHANGE)
            if seen is not None and document.change <= seen.change:
                return
            if carried is None or port.acted is None or acts_on_new_document(
                    carried.power, current.power, self._clock.time()):
                self._queue(output_id, Trigger.CHANGE)
            elif (port.for_change is not None and output_id != self._looking and output_id not in self._due
                  and not self._switches.awaiting(output_id)):
                # The same wanted power: answer the new change with what is already carried out. (A look
                # waiting or under way, or an ask not settled, answers it when it ends.)
                port.for_change = document.change
                self._put(output_id, port)

    def setup(self, setup: PowerSetup | None, *, pressed: bool = False) -> None:
        """The setup to carry out (None: one this Pi cannot read, so it holds none): every port's timetable is
        worked out from it, and a port that now wants something else is acted on. `pressed`: it holds All off or
        All on pressed on this Pi, which stands whatever the Pi's clock says. Thread-safe, never blocks."""
        with self._wake:
            if (setup, pressed) == (self._setup, self._pressed):
                return
            self._setup, self._pressed = setup, pressed
            for output_id, port in self._ports.items():
                carried = port.document
                if port.sent is None or carried is None:
                    continue
                current = self._work_out(port, port.sent)
                if port.acted is not None and acts_on_new_document(carried.power, current.power, self._clock.time()):
                    self._queue(output_id, Trigger.CHANGE)

    def placed_frames(self) -> frozenset[str]:
        """The Frames Central's documents place on this Pi. Thread-safe, never blocks."""
        with self._wake:
            return frozenset(port.sent.binding.frame_id for port in self._ports.values()
                             if port.sent is not None and port.sent.binding is not None)

    def _work_out(self, port: _Port, sent: OutputDocument) -> OutputDocument:
        """Under the lock: the port's document with the timetable to carry out: this Pi's own from its
        setup at its wall clock, or Central's as sent (`_own`)."""
        now = self._clock.time()
        if self._setup is None or not self._own(sent, now):
            port.document, port.worked_out_at = sent, None
            return sent
        frame_id = None if sent.binding is None else sent.binding.frame_id
        port.document = replace(sent, power=output_power(self._setup, frame_id, now, sent.power.test))
        port.worked_out_at = now
        return port.document

    def _own(self, sent: OutputDocument, wall_now: float) -> bool:
        """Under the lock: whether this Pi works the times out itself: it holds a setup, and a person pressed,
        its clock is known to be right or Central's own times have run out."""
        return self._setup is not None and (
            self._pressed or self._clock.time_known() or wall_now >= decode_set_time(sent.power.until))

    def _serves(self, port: _Port, sent: OutputDocument, wall_now: float) -> bool:
        """Under the lock: whether the port's timetable is still the one to carry out."""
        if not self._own(sent, wall_now):
            return port.worked_out_at is None
        return port.worked_out_at is not None and still_serves(port.worked_out_at, wall_now)

    def output(self, output_id: str, *, connected: bool, identity: DisplayIdentity | None,
               modes: tuple[DisplayMode, ...], size_mm: tuple[int, int] | None = None,
               current_mode: tuple[int, int] | None = None) -> None:
        """What the compositor and the EDID say about `output_id` now (`size_mm`: the EDID's picture
        size, None when it states none; `current_mode`: the mode Weston runs, as built, None when not
        known); a disconnected-then-connected Output is APPEARED. Re-puts the Output's report.
        Thread-safe, never blocks."""
        with self._wake:
            first = output_id not in self._ports
            port = self._ports.setdefault(output_id, _Port())
            appeared = connected and not port.connected
            if connected and identity != port.display.identity:
                port.display = _Display(identity, drops_signal=identity in self._drops_signal)
            elif port.connected and not connected and self._switched_off(output_id, port):
                port.display.drops_signal = True
            port.connected, port.identity, port.modes, port.size_mm = connected, identity, modes, size_mm
            port.current_mode = current_mode
            if first:
                self._queue(output_id, Trigger.START)
            elif appeared:
                self._queue(output_id, Trigger.APPEARED)
            self._put(output_id, port)

    def switched(self, said: SwitchSaid) -> None:
        """What the external controller says of a port's switch. Thread-safe, never blocks."""
        with self._wake:
            outcome = self._switches.hear(said, self._clock.monotonic())
            if outcome is not None:
                self._settle(outcome)

    def report(self, output_id: str) -> OutputReport | None:
        """The Output's latest report as last put (None before the first)."""
        with self._wake:
            return self._reports.get(output_id)

    def display_facts(self, output_id: str) -> DisplayFacts:
        """What the Display on the Output has answered so far (`connected` None: no such Output yet).
        Thread-safe, never blocks; asks nothing."""
        with self._wake:
            port = self._ports.get(output_id)
            if port is None:
                return DisplayFacts(output_id, None, None, None, False, False, None)
            display = port.display
            return DisplayFacts(output_id, port.connected, display.identity, display.answer, display.asked_in_vain,
                                display.drops_signal, display.last_change)

    def dark(self, output_id: str) -> bool:
        """Whether the Output is dark on purpose: the display confirmed its off, the Pi stopped its signal,
        or the shell says its black curtain is up for that off. An off that did none of these left the
        photos up. Thread-safe."""
        covered = self.covered(output_id)       # asked outside the lock: the shell has its own
        with self._wake:
            port = self._ports.get(output_id)
            return port is not None and port.off and (port.went_off or covered)

    def covered(self, output_id: str) -> bool:
        """Whether the shell says its black curtain is up over the Output now, wanted there or not."""
        return self._black.shown(output_id) is True

    def _switched_off(self, output_id: str, port: _Port) -> bool:
        """Under the lock: the power in force now has the display itself off (a black picture leaves it
        on). Read now and not from the last look: the write that turns it off may still be under way."""
        if port.document is None or (port.off and not port.went_off and not self._switches.awaiting(output_id)):
            return False                      # its off was looked at, and not done
        decision = in_force(port.document, port.started, self._clock.monotonic(), self._clock.time())
        return decision.power is Power.OFF and not _black_picture(port.document, decision.in_force)

    def _hear(self, display: _Display, word: DisplayWord | None) -> None:
        """What `display` itself answered to the newest thing asked of it (None: nothing)."""
        with self._wake:
            display.asked_in_vain = word is None
            if word is not None:
                display.answer = DisplayAnswer(word, int(self._clock.monotonic() * 1000))

    # -- the worker: one look at a time, never under the lock ------------------------------

    def _queue(self, output_id: str, trigger: Trigger) -> None:
        """Under the lock: one pending look per Output (a look reads the latest document)."""
        self._due.setdefault(output_id, trigger)
        self._wake.notify_all()

    def _put(self, output_id: str, port: _Port) -> None:
        """Under the lock: the Output's report, put only when it differs from the last."""
        report = OutputReport(output_id, port.connected, port.identity, port.modes, port.answers,
                              port.method, port.for_change, port.result, port.in_force, port.size_mm,
                              port.current_mode)
        if self._reports.get(output_id) != report:
            self._reports[output_id] = report
            self._sink.put_report(report)

    def _run(self) -> None:
        while True:
            with self._wake:
                while not self._stopping and not self._due:
                    self._clock.wait(self._wake, self._sleep())
                    self._ended()
                if self._stopping:
                    return
                output_id = next(iter(self._due))
                trigger = self._due.pop(output_id)
            try:
                self._act(output_id, trigger)
            except Exception:
                log.exception("output power: %s look at %s failed", trigger.value, output_id)
                with self._wake:
                    self._looking = None

    def _sleep(self) -> float:
        """Under the lock: until the next test end or set time, never past TICK_SECONDS."""
        monotonic_now, wall_now = self._clock.monotonic(), self._clock.time()
        waits = [wait for port in self._ports.values()
                 if (wait := next_deadline(port.document, port.started, monotonic_now, wall_now)) is not None
                 and wait > 0]
        return min([TICK_SECONDS, *waits])

    def _ended(self) -> None:
        """Under the lock: an Output whose in-force is no longer the one it carried out (the test
        ended, or the wall clock reached a set time with another power). A timetable that no longer serves is
        worked out again first."""
        monotonic_now, wall_now = self._clock.monotonic(), self._clock.time()
        for outcome in self._switches.overdue(monotonic_now):
            self._settle(outcome)
        for output_id, port in self._ports.items():
            if port.sent is not None and not self._serves(port, port.sent, wall_now):
                self._work_out(port, port.sent)
            if port.acted is None:
                continue
            current = _carried(in_force(port.document, port.started, monotonic_now, wall_now).in_force)
            if current is not None and current != port.acted:
                ended = port.acted[0] is InForceKind.TEST
                self._queue(output_id, Trigger.ENDED if ended else Trigger.SET_TIME)

    def _act(self, output_id: str, trigger: Trigger) -> None:
        """One look at one Output: probe every method (reads only), then carry out the request in
        force. One attempt, never a retry. A disconnected Output is still looked at: some displays
        drop hot-plug for the whole of standby and still answer DDC/CI or CEC."""
        began = self._clock.monotonic()
        with self._wake:
            self._looking = output_id
            port = self._ports.setdefault(output_id, _Port())
            display, external = port.display, _external(port.document)
        if external:
            self._ask(output_id, trigger)
            return
        read = {method: self._adapters[method].read(output_id, timeout=PROBE_SECONDS)
                for method in METHOD_PRECEDENCE if method in self._adapters}
        answers = tuple(method for method, power in read.items() if power is not None)
        asked = [power for method, power in read.items() if method is not PowerMethod.SIGNAL_OFF]
        if asked:
            self._hear(display, next((_WORDS[power] for power in asked if power is not None), None))
        with self._wake:
            port = self._ports[output_id]
            if _external(port.document):         # chosen while this look probed: that is another look
                self._queue(output_id, trigger)
                self._looking = None
                return
            found = self._to_carry_out(output_id, port)
            if found is None:
                port.answers = answers
                if port.method not in answers:
                    port.method = None
                self._put(output_id, port)
                return
            document, carried, power = found
        method = _resolve(document.method, answers)
        black_picture = _black_picture(document, carried)
        signal = self._adapters.get(PowerMethod.SIGNAL_OFF)
        stuck = False                            # an on whose signal, stopped by an earlier off, stays stopped
        if (power is Power.ON and method is not PowerMethod.SIGNAL_OFF and signal is not None
                and read.get(PowerMethod.SIGNAL_OFF) is Power.OFF):
            stuck = signal.set(output_id, Power.ON, timeout=WRITE_SECONDS) is not PowerResult.SIGNAL_STOPPED
        changed: PowerResult | None = None       # what the power change itself came to; None: none was made
        if black_picture and power is Power.OFF:
            # Black picture's off: the curtain is the whole of it; no power method runs.
            confirmed = self._black.show(output_id, True, timeout=WRITE_SECONDS)
            result = PowerResult.CONFIRMED if confirmed else PowerResult.DID_NOT_ANSWER
        elif black_picture and method is None:
            # Its on with no method to check the display: the curtain comes down, and that is all.
            confirmed = self._black.show(output_id, False, timeout=WRITE_SECONDS)
            result = PowerResult.CONFIRMED if confirmed else PowerResult.DID_NOT_ANSWER
        elif power is Power.OFF:
            # The curtain moves only once the result is in, so no photo flashes up on the way.
            result = changed = (
                _carry_out(self._adapters[method], output_id, power, document,
                           lambda word: self._hear(display, word)) if method is not None
                else PowerResult.DID_NOT_ANSWER if answers else PowerResult.NOT_SUPPORTED)
            black = result in _STILL_LIT
            if self._curtain(output_id, black) is False and black:
                result = PowerResult.DID_NOT_ANSWER      # nothing turned it off: the photos stay up
        elif method is None:
            result = changed = PowerResult.DID_NOT_ANSWER if answers else PowerResult.NOT_SUPPORTED
            self._curtain(output_id, False)
        else:
            # Every on, black picture's too, brings the display itself on (read first, write only
            # when it reads off): a test, or a night with displays turned off, may have left it off.
            lowered = (self._black.show(output_id, False, timeout=WRITE_SECONDS) if black_picture
                       else self._curtain(output_id, False))
            result = changed = _carry_out(self._adapters[method], output_id, power, document,
                                          lambda word: self._hear(display, word))
            if lowered is False:
                result = PowerResult.DID_NOT_ANSWER      # the display is on; the shell kept black up
        if stuck:
            result = PowerResult.DID_NOT_ANSWER          # no picture reaches the display
        elapsed_ms = max(0, round((self._clock.monotonic() - began) * 1000))
        with self._wake:
            port.answers, port.method = answers, method
            port.for_change, port.result = document.change, result
            port.in_force, port.acted = carried, _carried(carried)
            port.off, port.went_off = power is Power.OFF, power is Power.OFF and changed in _WENT_DARK
            if changed is not None:
                display.last_change = changed
            self._looking = None
            self._came_meanwhile(output_id, port, document)
            self._put(output_id, port)
        self._sink.emit_attempt(PowerAttempt(output_id, document.change, carried, method, result, elapsed_ms))

    def _to_carry_out(self, output_id: str, port: _Port) -> tuple[OutputDocument, InForce, Power] | None:
        """Under the lock: what this look carries out, from the latest document. None: nothing (no document, or
        its timetable ran out); the display is left as it is, the look is over and the caller reports it."""
        document, now = port.document, self._clock.monotonic()
        # This look reads the latest document, so a change that arrived while it probed is
        # carried out here: its pending look would be a second attempt for the same change.
        # (A pending APPEARED stays: the display came back after this look's probes.)
        if self._due.get(output_id) is Trigger.CHANGE:
            del self._due[output_id]
        decision = in_force(document, port.started, now, self._clock.time())
        carried, power = decision.in_force, decision.power
        if document is None or carried is None or power is None:
            if document is not None:          # ran out: say so for this change; no attempt
                port.for_change, port.in_force, port.acted = document.change, carried, _carried(carried)
            self._looking = None
            return None
        if carried.kind is InForceKind.TEST and carried.request_id is not None:
            port.started.setdefault(carried.request_id, now)
        return document, carried, power

    def _ask(self, output_id: str, trigger: Trigger) -> None:
        """One look at an Output an external controller switches: the picture's own part here, then the ask. Black
        picture's off leaves the display on, so it asks for nothing, takes back an ask still open and is done at
        once. A display that came back wanting what was last carried out gets its picture's part only."""
        began = self._clock.monotonic()
        with self._wake:
            port = self._ports[output_id]
            found = self._to_carry_out(output_id, port)
            if found is None:
                self._put(output_id, port)
                return
            document, carried, power = found
        off = power is Power.OFF
        signal = self._adapters.get(PowerMethod.SIGNAL_OFF)
        stuck = (not off and signal is not None and signal.read(output_id, timeout=PROBE_SECONDS) is Power.OFF
                 and signal.set(output_id, Power.ON, timeout=WRITE_SECONDS) is not PowerResult.SIGNAL_STOPPED)
        curtain = self._curtain(output_id, off)
        asks = not (off and _black_picture(document, carried))
        with self._wake:
            if not _external(port.document):     # another method was chosen during this look: that is another look
                self._queue(output_id, Trigger.CHANGE)
                self._looking = None
                return
            again = trigger is Trigger.APPEARED and port.acted == _carried(carried)
            no_picture = not off and port.connected and (stuck or curtain is False)
            port.acted, port.off, port.went_off = _carried(carried), off, off and asks and port.went_off
            # Nothing the display itself once answered still stands: something else switches it now.
            port.display.answer, port.display.asked_in_vain = None, False
            self._looking = None
            if asks:
                asking = port.asking
                if again and asking is not None and self._switches.asked(output_id) is power:
                    port.asking = replace(asking, document=document, in_force=carried, display=port.display,
                                          no_picture=no_picture)
                    self._report_asked(output_id, port, port.asking)
                    return
                port.went_off = False
                port.asking = _Asking(document, carried, port.display, no_picture)
                self._switches.ask(output_id, power, self._clock.monotonic())
                return
            self._switches.forget(output_id)
            port.asking = None
            result = PowerResult.CONFIRMED if curtain else PowerResult.DID_NOT_ANSWER
            self._report_external(output_id, port, document, carried, result)
        self._sink.emit_attempt(PowerAttempt(output_id, document.change, carried, PowerMethod.EXTERNAL, result,
                                             max(0, round((self._clock.monotonic() - began) * 1000))))

    def _settle(self, outcome: Outcome) -> None:
        """Under the lock: an ask came to something, or nobody answered it in time; its look ends here."""
        port = self._ports[outcome.output_id]
        asking = port.asking
        if asking is None:
            return
        done = PowerResult.CONFIRMED if outcome.followed else PowerResult.DID_NOT_ANSWER
        port.went_off = outcome.power is Power.OFF and outcome.followed
        asking.display.last_change = done
        port.asking = asking = replace(asking, done=done)
        result = self._report_asked(outcome.output_id, port, asking)
        if result is not None:
            self._sink.emit_attempt(PowerAttempt(outcome.output_id, asking.document.change, asking.in_force,
                                                 PowerMethod.EXTERNAL, result, outcome.elapsed_ms))

    def _report_asked(self, output_id: str, port: _Port, asking: _Asking) -> PowerResult | None:
        """Under the lock: what a settled ask came to, its picture's part included (None: not settled)."""
        if asking.done is None:
            return None
        result = PowerResult.DID_NOT_ANSWER if asking.no_picture else asking.done
        self._report_external(output_id, port, asking.document, asking.in_force, result)
        return result

    def _report_external(self, output_id: str, port: _Port, document: OutputDocument, carried: InForce,
                         result: PowerResult) -> None:
        """Under the lock: what a look with an external controller came to."""
        port.method, port.for_change, port.result, port.in_force = PowerMethod.EXTERNAL, document.change, result, carried
        self._came_meanwhile(output_id, port, document)
        self._put(output_id, port)

    def _came_meanwhile(self, output_id: str, port: _Port, carried_out: OutputDocument) -> None:
        """Under the lock, a look at `carried_out` just ended: a document or setup that came during it is
        looked at next when it wants something else, else this look answers it."""
        newest = port.document
        if newest is None or output_id in self._due:
            return
        if acts_on_new_document(carried_out.power, newest.power, self._clock.time()):
            self._queue(output_id, Trigger.CHANGE)
        else:
            port.for_change = newest.change

    def _curtain(self, output_id: str, black: bool) -> bool | None:
        """Up when `black`; else down when the shell may have it up (it said so, or cannot say).
        Whether the shell confirmed; None when nothing was asked of it."""
        if black or self._black.shown(output_id) is not False:
            return self._black.show(output_id, black, timeout=WRITE_SECONDS)
        return None


def _external(document: OutputDocument | None) -> bool:
    return document is not None and document.method is PowerMethod.EXTERNAL


def _black_picture(document: OutputDocument, carried: InForce | None) -> bool:
    """Whether what is in force is carried out by the shell's black curtain, the display left on."""
    return (carried is not None and carried.kind is InForceKind.TIMETABLE
            and document.power.darkness is Darkness.BLACK_PICTURE)


def _carry_out(adapter: PowerMethodAdapter, output_id: str, power: Power, document: OutputDocument,
               heard: _Heard) -> PowerResult:
    """Read first; write only when the display reads other than `power`. `heard` is told what the
    display itself answered to each ask; signal off asks it nothing."""
    if adapter.method is PowerMethod.SIGNAL_OFF:
        heard = _nothing
    if (power is Power.OFF and document.never_off_on_other_input
            and adapter.showing_other_input(output_id, timeout=READ_SECONDS) is True):
        heard(DisplayWord.ANOTHER_INPUT)
        return PowerResult.ANOTHER_INPUT
    reads = adapter.read(output_id, timeout=READ_SECONDS)
    heard(None if reads is None else _WORDS[reads])
    if reads is power:
        return PowerResult.SIGNAL_STOPPED if adapter.method is PowerMethod.SIGNAL_OFF else PowerResult.CONFIRMED
    result = adapter.set(output_id, power, timeout=WRITE_SECONDS)
    heard(_WORDS[power] if result is PowerResult.CONFIRMED else None)
    # #117 only after a write: an input write may bounce hot-plug, and a bounce is a new look.
    if (power is Power.ON and document.switch_input_on_power_on
            and result in (PowerResult.CONFIRMED, PowerResult.SIGNAL_STOPPED)):
        adapter.claim_input(output_id, timeout=WRITE_SECONDS)
    return result


def _nothing(_word: DisplayWord | None) -> None:
    """Signal off's `heard`: the compositor answered, not the display."""


__all__ = ["PROBE_SECONDS", "READ_SECONDS", "TICK_SECONDS", "WRITE_SECONDS", "BlackPicture", "Clock", "Decision",
           "OutputPowerController", "PiClock", "PowerMethodAdapter", "ReportSink", "Trigger", "in_force", "next_deadline"]
