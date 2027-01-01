"""Linux base DisplayHost controller with a root-only broker ingress.

This entry point does not accept app self-reported authority or expose a network
listener. It hands each Output to the Player on the Pi alone (`handoff.Handoffs`: the Output
document's Frame binding and the app broker's current run; decision 0034, S4b part 4), never by a
request to Central. The bounded local event feed is observation only and acknowledges no Runtime
commit.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import selectors
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Final, Generic, Protocol, TypeVar
from uuid import UUID

from appliance.feed import Feed, answer_feed_read
from appliance.feed_socket import FEED_READERS, FEEDS_GROUP, FeedListener
from appliance.kernel.app_facts import APP_RUN_OP
from appliance.kernel.clock import boottime_ms, wall_ms
from appliance.kernel.display_paths import (
    CONTROLLER_STATE,
    DISPLAY_UNIT,
    INGRESS_SOCKET,
    RUNTIME,
    SIGNAL_RANGE_REQUEST,
)
from appliance.kernel.unix_credentials import receive_credential_packet
from contracts.node_calibration import decode_trial_document, trial_document_key
from contracts.node_kept_pictures import KEPT_PICTURES_KEY, KeptPictures, decode_kept_pictures
from contracts.node_names import NODE_NAMES_KEY
from contracts.node_output import (
    OUTPUT_IDS,
    CentralCard,
    DisplayIdentity,
    FrameRegion,
    OutputReport,
    Power,
    PowerAttempt,
    decode_output_document,
    decode_region_document,
    output_document_key,
    region_document_key,
)
from contracts.node_picture import decode_picture_document, picture_document_key
from contracts.node_power import POWER_SETUP_KEY, PowerSetup, decode_power_setup
from contracts.node_press import POWER_PRESS_KEY, PressTerms, decode_press_terms
from contracts.node_protocol import OutputKey
from nodeapi.documents import Document

from .bus import (
    DISPLAY_SLICE,
    BusImpededReports,
    BusKeptPicturesSink,
    BusLayerSink,
    BusPictureSink,
    BusPowerSetupSink,
    BusPressSink,
    BusReportSink,
    BusSwitchSink,
    BusTrialSink,
    HoldMethod,
    SwitchMethod,
    display_session,
)
from .central_card import CentralCards
from .ddc import DdcChannel
from .domain import OutputState
from .edid import EdidReading, parse_edid, read_edid
from .external_switch import ExternalSwitches
from .granted_process import GrantedProcess
from .handoff import AppRun, Handoffs
from .last_word import write_last_word
from .layer_statements import KernelPorts, LayerStatements
from .output_power import OutputPowerController, PiClock, ReportSink
from .picture import (
    DdcPictureAdapter,
    FileAppliedPictures,
    PictureController,
    PictureReports,
    PictureShell,
    RestartSignal,
)
from .picture_list import FileOfferedCache, PictureListAsker
from .port_memory import FilePortMemory
from .power_methods import DdcCiAdapter, HdmiCecAdapter, SignalOffAdapter, run_tool
from .presses import FilePressStore, Presses
from .screen_turn import ScreenTurns
from .signal_range import DrmConnectorRanges, FileRangeRequests
from .trials import Trials
from .tried import FileTriedChanges
from .weston import (
    MAX_PACKET,
    CompositorPresentation,
    SurfaceGrant,
    WestonBackend,
    _pairs,
)

log = logging.getLogger(__name__)

# The display feed for node readers (root, pw-health): the `events` op only, over the kernel
# feed socket. The root-only ingress (`<runtime>/ingress.sock`, display_paths.INGRESS_SOCKET) keeps
# its operations (`app_run`, `outputs`, `events`); its mode is INGRESS_MODE (group pw-display, so the app broker, root without
# CAP_DAC_OVERRIDE, can connect through its supplementary group), and any peer not uid 0 is refused.
FEED_SOCKET = Path("/run/photo-wall-display-feed/feed.sock")
INGRESS_MODE: Final = 0o660
# The stop, on systemd's SIGTERM, well inside a second: Weston's restart (a signal range change) waits for
# it, with the screen blank. Every worker is told to stop and none is waited for (`_stopping`), then the
# CEC addresses are given back, each `cec-ctl --clear` (one per CEC device) bounded by CEC_CLEAR_SECONDS.
CEC_CLEAR_SECONDS: Final = 0.25


def _unit(unit: str) -> dict[str, str]:
    result = subprocess.run(
        ["/usr/bin/systemctl", "show", unit, "--property=MainPID,InvocationID,ControlGroup"],
        check=True,
        capture_output=True,
        text=True,
        timeout=2,
    )
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def verify_process(grant: SurfaceGrant) -> bool:
    """Bracket kernel identity with the base-owned service manager invocation. Two `systemctl`
    starts: for a decision, never for each presented frame (`GrantedProcess`)."""
    try:
        before = _unit("photo-wall-node-player.service")
        process = grant.surface.process
        if (
            int(before["MainPID"]) != process.pid
            or UUID(before["InvocationID"]) != process.invocation_id
        ):
            return False

        def kernel_sample():
            proc = Path(f"/proc/{process.pid}")
            stat = (proc / "stat").read_text()
            ticks = int(stat.rpartition(") ")[2].split()[19])
            uid_line = next(
                row for row in (proc / "status").read_text().splitlines() if row.startswith("Uid:")
            )
            return (
                ticks,
                tuple(int(v) for v in uid_line.split()[1:]),
                tuple((proc / "cgroup").read_text().splitlines()),
            )

        sample = kernel_sample()
        after = _unit("photo-wall-node-player.service")
        return (
            sample[0] == process.start_ticks
            and sample[1] == (grant.uid,) * 4
            and f"0::{before['ControlGroup']}" in sample[2]
            and after == before
            and kernel_sample() == sample
        )
    except (OSError, ValueError, KeyError, IndexError, StopIteration, subprocess.SubprocessError):
        return False


def feed_listener(
    controller: Controller, path: Path = FEED_SOCKET, *, owner_uid: int | None = None,
    group: int = FEEDS_GROUP, **seams
) -> FeedListener:
    """The display feed socket: owned by the controller's uid (pw-display), group
    pw-node-feeds, read by root and pw-health only (`seams`: `peer` and `kind`, for tests)."""
    return FeedListener(
        path,
        owner_uid=os.getuid() if owner_uid is None else owner_uid,
        group=group,
        readers=FEED_READERS,
        answer=controller.feed_events,
        max_reply=MAX_PACKET,
        **seams,
    )


class OutputReporter:
    """Each Output the compositor knows, as an Output report on the display line (roadmap 1b, D1).

    The EDID is read again only when the compositor's view of the Output changes (its key: every
    hotplug raises the connection generation, or its connection), and a report is put only when it
    differs from the Output's last, so an unchanged Output costs nothing on the bus. An Output id
    outside the wire's OUTPUT_IDS has no key on the line and is not reported. Power fields stay
    empty here: the power controller (slice D2) fills them. `mode` gives the mode Weston runs on a
    connected Output (WestonBackend.current_mode; issue #124), its `current_mode`; a new mode is a
    new Output key, so it is read again then."""

    def __init__(self, sink: ReportSink, *, read: Callable[[str], bytes | None] = read_edid,
                 mode: Callable[[str], tuple[int, int] | None] = lambda output_id: None) -> None:
        self._sink = sink
        self._read = read
        self._mode = mode
        self._seen: dict[str, tuple[OutputKey, bool]] = {}
        self._reports: dict[str, OutputReport] = {}

    def observe(self, states: Iterable[OutputState]) -> None:
        for state in states:
            output_id = state.key.output_id
            seen = (state.key, state.connected)
            if output_id not in OUTPUT_IDS or self._seen.get(output_id) == seen:
                continue
            self._seen[output_id] = seen
            raw = self._read(output_id) if state.connected else None
            reading = parse_edid(raw) if raw is not None else EdidReading(None, (), None)
            report = OutputReport(output_id, state.connected, reading.identity, reading.modes, answers=(),
                                  method=None, for_change=None, result=None, in_force=None,
                                  size_mm=reading.size_mm,
                                  current_mode=self._mode(output_id) if state.connected else None)
            if self._reports.get(output_id) != report:
                self._reports[output_id] = report
                self._sink.put_report(report)


class PowerObservations:
    """`ReportSink` for the OutputReporter that hands what it saw (connection, EDID identity,
    modes) to the power controller, so the power controller is the one writer of each Output's
    report and the report carries both halves (roadmap 1b, D2); and the connection and identity to
    the picture controller (decision 0022: an identity whose list is not held is asked, another
    identity carries out the picture again); and the connection to the screen turns (render
    redesign S3: the Output appearing connected asks the shell for its turn again)."""

    def __init__(self, power: OutputPowerController, picture: PictureController, turns: ScreenTurns) -> None:
        self._power = power
        self._picture = picture
        self._turns = turns

    def put_report(self, report: OutputReport) -> None:
        self._power.output(report.output_id, connected=report.connected, identity=report.identity,
                           modes=report.modes, size_mm=report.size_mm,
                           current_mode=None if report.current_mode is None else tuple(report.current_mode))
        self._picture.output(report.output_id, connected=report.connected, identity=report.identity)
        self._turns.output(report.output_id, connected=report.connected)

    def emit_attempt(self, attempt: PowerAttempt) -> None:
        raise TypeError("the OutputReporter makes no power attempt")


SHELL_OP_SECONDS: Final = 2.0  # one forwarded op's answer from the shell (`region`, `central_card`)
REGION_SECONDS: Final = SHELL_OP_SECONDS

_Wanted = TypeVar("_Wanted")


class ShellForwarder(Generic[_Wanted]):
    """Carries each Output's newest value of one kept shell op to the shell on its own worker
    thread, so neither the bus's callbacks, the controllers' workers nor the dispatch loop wait on
    the shell. The shell keeps the value per Output and forwards it verbatim to the overlay client.

    Newest wins per Output. The shell (re)creating an Output (a Weston restart or hot-plug;
    WestonBackend.output_listeners) sends that Output's value again, as the picture is. A send the
    shell refuses is not retried: the shell refuses one only for an Output it does not have yet or
    under an Output key since replaced, and every new key arrives with the shell's `output` event,
    which sends it again. Subclasses name the op (`_send`)."""

    _name = "shell-op"

    def __init__(self, *, timeout: float = SHELL_OP_SECONDS) -> None:
        self._timeout = timeout
        self._changed = threading.Condition()
        self._wanted: dict[str, _Wanted | None] = {}
        self._due: dict[str, None] = {}              # Outputs whose value is to be sent, in order
        self._stopping = False
        self._thread: threading.Thread | None = None

    def _send(self, output_id: str, value: _Wanted | None, timeout: float) -> bool:
        raise NotImplementedError

    def start(self) -> None:
        with self._changed:
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, name=f"shell-{self._name}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        with self._changed:
            self._stopping = True
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(timeout)

    def document(self, output_id: str, value: _Wanted | None) -> None:
        """`output_id`'s newest value (None: none). Never blocks."""
        with self._changed:
            if output_id in self._wanted and self._wanted[output_id] == value:
                return
            self._wanted[output_id] = value
            self._due[output_id] = None
            self._changed.notify_all()

    def shell_output(self, output_id: str) -> None:
        """The shell (re)created `output_id`: its value, if any came, is sent again. Never blocks."""
        with self._changed:
            if output_id in self._wanted:
                self._due[output_id] = None
                self._changed.notify_all()

    def _run(self) -> None:
        while True:
            with self._changed:
                while not self._due and not self._stopping:
                    self._changed.wait()
                if self._stopping:
                    return
                output_id = next(iter(self._due))
                del self._due[output_id]
                value = self._wanted[output_id]
            if not self._send(output_id, value, self._timeout):
                log.info("%s for %s not taken by the shell; sent again when it announces the Output",
                         self._name, output_id)


class RegionShell(Protocol):
    """The shell's `region` op, as WestonBackend carries it."""

    def region(self, output_id: str, region: FrameRegion | None, *, timeout: float) -> bool: ...


class ShellRegions(ShellForwarder[FrameRegion]):
    """Each Output's Frame region (issue #124) to the shell's `region` op. An Output whose region
    never reaches the shell keeps the debug overlay on the whole Display, the safe side of the
    rule."""

    _name = "region"

    def __init__(self, shell: RegionShell, *, timeout: float = REGION_SECONDS) -> None:
        super().__init__(timeout=timeout)
        self._shell = shell

    def _send(self, output_id: str, value: FrameRegion | None, timeout: float) -> bool:
        return self._shell.region(output_id, value, timeout=timeout)


class CardShell(Protocol):
    """The shell's `central_card` op, as WestonBackend carries it."""

    def central_card(self, output_id: str, card: CentralCard | None, *, timeout: float) -> bool: ...


class ShellCards(ShellForwarder[CentralCard]):
    """Each Output's Central card (central_card.CentralCards composes it) to the shell's
    `central_card` op. The shell drops an Output's card itself when it invalidates the Output's
    grant (a Player crash, hang or mode change), so a card never outlives its run there even
    before the controller has heard of the end."""

    _name = "central_card"

    def __init__(self, shell: CardShell, *, timeout: float = SHELL_OP_SECONDS) -> None:
        super().__init__(timeout=timeout)
        self._shell = shell

    def _send(self, output_id: str, value: CentralCard | None, timeout: float) -> bool:
        return self._shell.central_card(output_id, value, timeout=timeout)


class PowerToCards:
    """`ReportSink` around the power controller's sink that also tells Central's cards whether the
    power in force leaves the display on (an Output turned off by Night off or Resting shows no
    card). Never blocks."""

    def __init__(self, sink: ReportSink, cards: CentralCards) -> None:
        self._sink, self._cards = sink, cards

    def put_report(self, report: OutputReport) -> None:
        self._sink.put_report(report)
        in_force = report.in_force
        self._cards.power(report.output_id, in_force is None or in_force.power is not Power.OFF)

    def emit_attempt(self, attempt: PowerAttempt) -> None:
        self._sink.emit_attempt(attempt)


class DrawingToCards:
    """`picture.PictureShell` around the shell that also tells Central's cards whether Display draws
    a test pattern or calibration target on the Output (the op's `drawing`, once the shell took it)."""

    def __init__(self, shell: PictureShell, cards: CentralCards) -> None:
        self._shell, self._cards = shell, cards

    def picture(self, output_id: str, operations: str, brightness: str, *, drawing: bool,
                timeout: float) -> bool:
        taken = self._shell.picture(output_id, operations, brightness, drawing=drawing, timeout=timeout)
        if taken:
            self._cards.drawing(output_id, drawing)
        return taken


def admitted_run(backend: WestonBackend, state: OutputState) -> tuple[str | None, str | None]:
    """The admitted Player run on the Output as Central's card rule reads it: (its shell grant id,
    its Frame id), or (None, None) while none shows its picture: nothing admitted, its handoff not
    complete, or the holding slate up (no hold evidence)."""
    admitted = state.admitted
    granted = backend.grants.get(state.key.output_id)
    if (admitted is None or granted is None or granted[0].surface != admitted
            or state.diagnostic != "released" or not state.holding):
        return None, None
    return str(granted[1]), admitted.frame_id


def tell_cards(cards: CentralCards, backend: WestonBackend) -> None:
    """The main loop's facts for Central's cards, after each change it handled (a shell event, an
    ingress op, a trial): each Output's admitted run and whether a live trial is drawn on it."""
    host = backend.host
    if host is None:
        return
    for state in host.states():
        grant, frame = admitted_run(backend, state)
        cards.admitted(state.key.output_id, grant, frame, trial=state.key.output_id in backend.trials)


class CentralCardWiring:
    """Central's card on this Pi, composed once (the Frame shows Central's error when it blacks the
    Frame): the Player's `impeded` read on the bus by Display's own reader, composed with each
    owner's fact (`CentralCards`), to the shell's `central_card` op (`ShellCards`, sent again when
    the shell announces an Output). Never through the card chooser. The power controller's sink and
    the picture controller's shell are wrapped here (`power_sink`, `picture_shell`), and the main
    loop's pass ends in `settle`."""

    def __init__(self, backend: WestonBackend, impeded: BusImpededReports | None = None) -> None:
        self.impeded = BusImpededReports() if impeded is None else impeded
        self.shell = ShellCards(backend)   # the shell's `central_card` op (WestonBackend.central_card)
        self.cards = CentralCards(self.impeded, self.shell.document)
        self.impeded.on_change(self.cards.reported)
        backend.output_listeners.append(self.shell.shell_output)

    def power_sink(self, sink: ReportSink) -> ReportSink:
        """The power controller's sink, also telling the cards whether the display is on."""
        return PowerToCards(sink, self.cards)

    def picture_shell(self, shell: PictureShell) -> PictureShell:
        """The picture controller's shell, also telling the cards what Display draws itself."""
        return DrawingToCards(shell, self.cards)

    def start(self) -> None:
        self.shell.start()
        self.impeded.start()

    def stop(self, timeout: float = 5.0) -> None:
        self.shell.stop(timeout)
        self.impeded.stop(timeout)


def settle(controller: Controller, backend: WestonBackend, wiring: CentralCardWiring) -> None:
    """The main loop's pass before it waits: every pending shell event observed, each Output's
    handoff decided (`Handoffs.settle`: the Output document's binding and the broker's run), each
    Output's Position trial settled (`Trials.settle`: its leases on this Pi's clock), then
    Central's cards told what this pass changed (`tell_cards`; no change: nothing sent) and each
    port and its Display stated as they now are (`LayerStatements.settle`; no change: nothing put)."""
    while backend.pending:
        controller.observe()
    controller.handoffs.settle(controller.host)
    if controller.trials is not None:
        controller.trials.settle(controller.host)
    tell_cards(wiring.cards, backend)
    controller.ports_snapshot()


class SetupSink(Protocol):
    """Where the Pi states the power setup it holds (BusPowerSetupSink in production)."""

    def put_setup(self, setup: PowerSetup | None) -> None: ...


class PressDesk(Protocol):
    """What Central says of the Pi's times and of presses (presses.Presses in production)."""

    def setup(self, setup: PowerSetup | None) -> None: ...

    def terms(self, terms: PressTerms | None) -> None: ...


class KeptSink(Protocol):
    """Where the Pi states the pictures it keeps (BusKeptPicturesSink in production)."""

    def put_kept(self, kept: KeptPictures | None) -> None: ...


def document_feed(power: OutputPowerController, picture: PictureController,
                  turns: ScreenTurns, regions: ShellRegions, trials: Trials,
                  handoffs: Handoffs, presses: PressDesk, held: SetupSink, kept: KeptSink,
                  present: Callable[[str], Document | None]) -> Callable[[str, Document], None]:
    """The desired view's callback, routed by key: an Output document (`output-…`), decoded, to the
    power controller, to the screen turns (its `turn`, render redesign S3) and its binding to the
    handoffs (`Handoffs.document`, decision 0034 S4b); a picture document (`picture-…`, decision 0022), decoded, to the picture
    controller (each acts on its own change number); a region document (`region-…`, issue #124),
    decoded, its region to the shell's regions; a trial document (`trial-…`, decision 0034 S4b),
    decoded, to the trials (`Trials.document`); the Pi's power setup (POWER_SETUP_KEY, decision 0059),
    decoded, to `presses` (which lays a press on this Pi over it, for the power controller), then stated as
    held (`held`); one that does not decode is held as none; the pictures its displays keep (KEPT_PICTURES_KEY,
    decision 0060) likewise, to the picture controller and `kept`; and what Central says of presses
    (POWER_PRESS_KEY, decision 0061), decoded, to `presses`. The bus hands keys over in the order they were
    written, so what a document leans on is handed over before it when it is there (`present`: the desired
    view's): the setup before the first Output document, the kept pictures before the first picture document,
    and the setup and every Output document before each word on presses, which may end one. A document that does not decode, sits under
    another Output's key, or under a key of none of these kinds, is logged and ignored; a refused
    region document gives its Output no region (the debug overlay on the whole Display), logged
    once per change, and touches neither power nor the turn."""
    output_keys = {output_document_key(output_id) for output_id in OUTPUT_IDS}
    picture_keys = {picture_document_key(output_id) for output_id in OUTPUT_IDS}
    trial_keys = {trial_document_key(output_id) for output_id in OUTPUT_IDS}
    region_keys = {region_document_key(output_id): output_id for output_id in OUTPUT_IDS}
    heard_setup, heard_kept = threading.Event(), threading.Event()
    refused: dict[str, bytes] = {}       # region key -> the refused document last logged

    def on_region(key: str, document: Document) -> None:
        try:
            wanted = decode_region_document(document.value)
            if region_document_key(wanted.output_id) != key:
                raise ValueError("region_document_key")
        except ValueError as error:
            if refused.get(key) != document.value:
                refused[key] = document.value
                log.warning("region document under %s refused (%s); the debug overlay uses the whole Display",
                            key, error)
            regions.document(region_keys[key], None)
            return
        refused.pop(key, None)
        regions.document(wanted.output_id, wanted.region)

    def on_setup(document: Document) -> None:
        try:
            setup = decode_power_setup(document.value)
        except ValueError as error:
            log.warning("power setup refused (%s); the Output documents' own times are followed", error)
            setup = None
        presses.setup(setup)
        held.put_setup(setup)
        heard_setup.set()

    def on_kept(document: Document) -> None:
        try:
            pictures = decode_kept_pictures(document.value)
        except ValueError as error:
            log.warning("the displays' pictures refused (%s); the picture documents are followed", error)
            pictures = None
        picture.keeps(pictures)
        kept.put_kept(pictures)
        heard_kept.set()

    def on_terms(document: Document) -> None:
        for key in (POWER_SETUP_KEY, *sorted(output_keys)):
            if (first := present(key)) is not None:
                on_document(key, first)
        try:
            terms = decode_press_terms(document.value)
        except ValueError as error:
            log.warning("what Central says of presses refused (%s); this Pi takes none", error)
            terms = None
        presses.terms(terms)

    def on_document(key: str, document: Document) -> None:
        if key in region_keys:
            on_region(key, document)
            return
        try:
            if key in output_keys:
                decoded = decode_output_document(document.value)
                if output_document_key(decoded.output_id) != key:
                    raise ValueError("output_document_key")
                if not heard_setup.is_set() and (setup := present(POWER_SETUP_KEY)) is not None:
                    on_setup(setup)
                power.document(decoded.output_id, decoded)
                turns.document(decoded.output_id, decoded)
                handoffs.document(decoded.output_id, decoded.binding)
            elif key in picture_keys:
                wanted = decode_picture_document(document.value)
                if picture_document_key(wanted.output_id) != key:
                    raise ValueError("picture_document_key")
                if not heard_kept.is_set() and (pictures := present(KEPT_PICTURES_KEY)) is not None:
                    on_kept(pictures)
                picture.document(wanted.output_id, wanted)
            elif key in trial_keys:
                trial = decode_trial_document(document.value)
                if trial_document_key(trial.output_id) != key:
                    raise ValueError("trial_document_key")
                trials.document(trial.output_id, trial)
            elif key == POWER_SETUP_KEY:
                on_setup(document)
            elif key == KEPT_PICTURES_KEY:
                on_kept(document)
            elif key == POWER_PRESS_KEY:
                on_terms(document)
            elif key == NODE_NAMES_KEY:
                pass                      # the Node's own page reads it (appliance/page/statements.py)
            else:
                raise ValueError("display_document_key")
        except ValueError as error:
            log.warning("display document under %s ignored: %s", key, error)

    return on_document


def feed_present(get: Callable[[str], Document | None], key: str, feed: Callable[[str, Document], None]) -> None:
    """Feed what arrived under `key` before the callback was set, ending on the newest: the setup carries no
    change number, so one the session's thread fed meanwhile must not be undone by an older one."""
    fed = None
    while (present := get(key)) is not None and present != fed:
        feed(key, present)
        fed = present


class ShellBlackPicture:
    """output_power.BlackPicture over the shell's `black` op (WestonBackend)."""

    def __init__(self, backend: WestonBackend) -> None:
        self._backend = backend

    def show(self, output_id: str, black: bool, *, timeout: float) -> bool:
        return self._backend.black(output_id, black, timeout=timeout)

    def shown(self, output_id: str) -> bool | None:
        return self._backend.black_shown(output_id)


def power_controller(backend: WestonBackend, sink: ReportSink,
                     ddc: DdcChannel, switches: ExternalSwitches,
                     drops_signal: frozenset[DisplayIdentity] = frozenset(),
                     ) -> tuple[OutputPowerController, HdmiCecAdapter]:
    """The three methods on this Pi's tools and compositor, what is asked of an external controller, the
    shell's black picture, and the controller over them (`drops_signal`: the displays kept as leaving their
    port when off)."""
    cec = HdmiCecAdapter(run_tool)
    adapters = (cec, DdcCiAdapter(ddc), SignalOffAdapter(backend))
    return OutputPowerController({adapter.method: adapter for adapter in adapters}, sink, PiClock(),
                                 ShellBlackPicture(backend), switches, drops_signal=drops_signal), cec


def picture_controller(backend: WestonBackend, sink: PictureReports, ddc: DdcChannel,
                       applied: Path = CONTROLLER_STATE, *, shell: PictureShell | None = None) -> PictureController:
    """The picture controller on the port's DDC/CI channel (the one the power controller uses, at
    picture's turn), asking each display's list there (PictureListAsker), and the shell,
    remembering each display's list (FileOfferedCache) and applied picture change in `applied` (the
    controller's preserved runtime directory); the signal range read from the connector, asked for
    in the same directory (display_paths.SIGNAL_RANGE_REQUEST) behind every port's turn on the same
    channel; it hears the shell's `presented` and `output` events through the backend. `shell`: the
    picture op's carrier when not the backend itself (DrawingToCards around it)."""
    signal = RestartSignal(DrmConnectorRanges(), FileRangeRequests(applied / SIGNAL_RANGE_REQUEST.name), ddc)
    picture = PictureController(DdcPictureAdapter(ddc), PictureListAsker(ddc), FileOfferedCache(applied),
                                backend if shell is None else shell, sink, FileAppliedPictures(applied),
                                FileTriedChanges(applied), time.monotonic, signal, PiClock())
    backend.picture_events = picture
    return picture


class Controller:
    def __init__(self, backend: WestonBackend, *, reports: OutputReporter | None = None,
                 layers: LayerStatements | None = None, handoffs: Handoffs | None = None):
        self.backend = backend
        self._layers = layers   # what the ports and their Displays state (None: nothing is stated)
        self.host = backend.initialize()
        self.feed = Feed(256)
        self.trials: Trials | None = None
        self.handoffs = Handoffs(backend) if handoffs is None else handoffs   # shared with the document feed
        self.reports = reports
        if reports is not None:
            reports.observe(self.host.states())

    def observe(self) -> None:
        observed = self.backend.dispatch()
        if self.reports is not None:
            self.reports.observe(self.host.states())
        if observed is None:
            return
        if self.trials is not None and isinstance(observed, CompositorPresentation):
            self.trials.presented(observed, self.host)
        self.feed.append(
            type(observed).__name__, asdict(observed) if is_dataclass(observed) else observed
        )

    def ports_snapshot(self) -> list[dict]:
        """Every port stated as it is now (`LayerStatements.settle`), and what each says: carried whole
        by every feed page, so the card's chooser learns it from any one read."""
        return [] if self._layers is None else self._layers.settle(self.host.states())

    def feed_events(self, value: dict) -> dict:
        """The feed socket's one operation: `events` (an absent `op` reads as `events`)."""
        if value.get("op", "events") != "events":
            raise ValueError("feed_read_request")
        return self.receive({**value, "op": "events"})

    def receive(self, value: dict) -> dict:
        operation = value.get("op")
        if operation == "events":
            return {
                **answer_feed_read(self.feed, value),
                "boot_id": self.host.boot_id,
                "incarnation_id": self.host.incarnation_id,
                "outputs": self.ports_snapshot(),
            }
        if operation == "outputs":
            return {"outputs": [asdict(state) for state in self.host.states()]}
        if operation == APP_RUN_OP:
            # The app broker's current run (appliance/apps/display_runs.py); None: no run.
            if set(value) != {"op", "run"}:
                raise ValueError("app_run")
            self.handoffs.run(None if value["run"] is None else AppRun.of(value["run"]))
            return {}
        raise ValueError("display_operation_unsupported")


def answer_ingress(connection: socket.socket, controller: Controller, *, root: int = 0) -> None:
    """One accepted ingress connection: a peer whose uid is not `root` (0; a test passes its own)
    gets no answer; else its one packet, with its credentials (`receive_credential_packet`), is
    the controller's operation (`Controller.receive`), answered {"accepted": true, ...} or
    {"accepted": false, "reason": <the error's type>}, bounded by MAX_PACKET."""
    connection.settimeout(1)
    _pid, uid, _gid = struct.unpack(
        "3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != root:
        return
    try:
        credentials, raw = receive_credential_packet(connection, maximum=MAX_PACKET)
        if credentials[1] != root:
            raise ValueError("display_ingress_peer")
        value = json.loads(raw, object_pairs_hook=_pairs)
        if type(value) is not dict:
            raise ValueError("display_ingress_type")
        result = {"accepted": True, **controller.receive(value)}
    except (ValueError, KeyError, TypeError, OSError) as exc:
        result = {"accepted": False, "reason": type(exc).__name__}
    wire = json.dumps(result, default=str, separators=(",", ":")).encode()
    if len(wire) > MAX_PACKET:
        wire = b'{"accepted":false,"reason":"response_bound"}'
    connection.sendall(wire)


class _stopping:
    """Stops the controllers', the screen turns', the regions' and the cards' workers and the report
    reader, and gives back the CEC addresses on the way out, well inside a second: each is told to stop
    (its `stop` with no wait) and none is joined, then CEC `--clear` runs once, bounded
    (CEC_CLEAR_SECONDS). Every worker is a daemon thread and writes its files whole (a partial file
    replaced), so one still in a DDC/CI, CEC or shell call goes with the process and leaves nothing half
    written; its tool is in the unit's cgroup, which systemd stops with it. One stop after another, each
    joined up to its own 5 s, held the controller (and Weston's restart behind it) for seconds whenever a
    worker was in such a call."""

    def __init__(self, power: OutputPowerController, picture: PictureController, turns: ScreenTurns,
                 regions: ShellRegions, cards: CentralCardWiring, cec: HdmiCecAdapter) -> None:
        self._power, self._picture, self._turns, self._regions, self._cec = power, picture, turns, regions, cec
        self._cards = cards

    def __enter__(self) -> None:
        return None

    def __exit__(self, *_exc: object) -> None:
        for worker in (self._power, self._picture, self._turns, self._regions, self._cards):
            worker.stop(timeout=0)   # told, never joined: none waits behind another
        self._cec.close(timeout=CEC_CLEAR_SECONDS)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=RUNTIME)
    parser.add_argument(
        "--config", type=Path, help="base-owned systemd credential JSON; optional runtime path"
    )
    parser.add_argument("--last-word", action="store_true",
                        help="the unit's stop step: state every HDMI port and Display as Can't tell")
    args = parser.parse_args()
    if args.last_word:
        write_last_word()
        return
    config = {}
    if args.config is not None:
        config = json.loads(args.config.read_bytes(), object_pairs_hook=_pairs)
        # The runtime path alone: Display speaks to Central only over the bus (decision 0034, S4c).
        if type(config) is not dict or set(config) - {"runtime"}:
            raise ValueError("display_config_fields")
        if "runtime" in config:
            args.runtime = Path(config["runtime"])
            if not args.runtime.is_absolute():
                raise ValueError("display_runtime_absolute")
    os.umask(0o077)
    # systemd stops the unit with SIGTERM: exit through the finally below (CEC `--clear`).
    signal.signal(signal.SIGTERM, lambda _signal, _frame: sys.exit(0))
    peer = _unit(DISPLAY_UNIT)
    # The display line's session: always. It connects
    # on its own thread forever, so the compositor loop never waits on the bus.
    hold = HoldMethod()                  # a press on this Pi's own page
    switch = SwitchMethod()              # what an external controller did with a display's switch
    session = display_session(DISPLAY_SLICE.digest, hold=hold, switch=switch)
    session.start()
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
        channel.connect(str(args.runtime / "control.sock"))
        granted = GrantedProcess(verify_process)
        backend = WestonBackend(
            channel,
            display_uid=os.getuid(),
            compositor_pid=int(peer["MainPID"]),
            verify_process=granted.verify,
            process_alive=granted.alive,
        )
        # One DDC/CI channel per Pi (one command at a time per port, power first), shared by power
        # and picture; each controller writes its own report key.
        ddc = DdcChannel(run_tool)
        cards = CentralCardWiring(backend)   # Central's card, never through the card chooser
        memory = FilePortMemory(CONTROLLER_STATE)
        power, cec = power_controller(backend, cards.power_sink(BusReportSink(session)), ddc,
                                      ExternalSwitches(BusSwitchSink(session).put_switches),
                                      memory.load().drops_signal)
        switch.serve(power.switched)
        picture = picture_controller(backend, BusPictureSink(session), ddc, shell=cards.picture_shell(backend))
        turns = ScreenTurns(backend)        # the shell's `turn` op (WestonBackend.turn)
        regions = ShellRegions(backend)     # the shell's `region` op (WestonBackend.region)
        backend.output_listeners.append(regions.shell_output)
        power.start()
        picture.start()
        turns.start()
        regions.start()
        cards.start()
        trials = Trials(backend, BusTrialSink(session))    # the Position trial (WestonBackend.trial)
        handoffs = Handoffs(backend)                       # the handoff: each Output's binding and the broker's run
        presses = Presses(power, PiClock(), FilePressStore(CONTROLLER_STATE), BusPressSink(session).put_press)
        hold.serve(presses.press, session)
        feed = document_feed(power, picture, turns, regions, trials, handoffs, presses, BusPowerSetupSink(session),
                             BusKeptPicturesSink(session), session.desired.get)
        session.desired.on_change(feed)
        for key in (POWER_SETUP_KEY, KEPT_PICTURES_KEY):                   # before the Outputs that follow them
            feed_present(session.desired.get, key, feed)
        for output_id in OUTPUT_IDS:     # what arrived before the callback, once more (idempotent)
            for key in (output_document_key(output_id), picture_document_key(output_id),
                        region_document_key(output_id), trial_document_key(output_id)):
                if (present := session.desired.get(key)) is not None:
                    feed(key, present)
        feed_present(session.desired.get, POWER_PRESS_KEY, feed)
        controller = Controller(backend, reports=OutputReporter(PowerObservations(power, picture, turns),
                                                                mode=backend.current_mode),
                                handoffs=handoffs, layers=LayerStatements(
                                    kernel=KernelPorts(), displays=power, handoffs=handoffs,
                                    mode=backend.current_mode, sink=BusLayerSink(session), memory=memory,
                                    now_ms=boottime_ms, wall_ms=wall_ms))
        controller.trials = trials
        with (
            _stopping(power, picture, turns, regions, cards, cec),
            feed_listener(controller) as feeds,
            socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as ingress,
        ):
            path = args.runtime / INGRESS_SOCKET.name
            path.unlink(missing_ok=True)
            ingress.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            ingress.bind(str(path))
            os.chmod(path, INGRESS_MODE)
            ingress.listen(4)
            with selectors.DefaultSelector() as selector:
                selector.register(channel, selectors.EVENT_READ, "backend")
                selector.register(ingress, selectors.EVENT_READ, "ingress")
                selector.register(feeds.listener, selectors.EVENT_READ, "feed")
                while True:
                    settle(controller, backend, cards)
                    for key, _mask in selector.select(timeout=0.1):
                        if key.data == "backend":
                            controller.observe()
                            continue
                        if key.data == "feed":
                            feeds.serve()  # bounded: READS_PER_TURN short reads at most
                            continue
                        connection, _ = ingress.accept()
                        with connection:
                            answer_ingress(connection, controller)


if __name__ == "__main__":
    main()
