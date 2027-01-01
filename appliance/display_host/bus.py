"""The display component on its Node's bus (roadmap 1b; run ledger .claude/runs/display-1b.md,
slices F0 and D1; decision 0017 C11, E3b design §7.3).

The display controller declares the `display` store line (contracts.node_link.STORE_LINES: fleet
pipe, 3 streams, 1.5 MiB; the Node store is at 17 of 17 streams, so 1b adds no line and no
stream). Its three streams:

- `KV_desired_display`, the desired bucket Central writes: one Output document per Output
  (`contracts.node_output.output_document_key`) and one picture document per Output
  (`contracts.node_picture.picture_document_key`, decision 0022) and one Frame region document per
  Output (`contracts.node_output.region_document_key`, issue #124: the bound Frame's rectangle the
  debug overlay draws inside) and one Position trial document per Output
  (`contracts.node_calibration.trial_document_key`, decision 0034 S4b: the trial in force for the
  Frame bound there, its leases as durations), and one power setup for the whole Pi
  (`contracts.node_power.POWER_SETUP_KEY`, decision 0059: the house's time, Night off and the holds the Pi
  works its own on and off times out from), and the pictures its displays keep
  (`contracts.node_kept_pictures.KEPT_PICTURES_KEY`, decision 0060), and what it says of presses on the Pi's
  own page (`contracts.node_press.POWER_PRESS_KEY`, decision 0061). The table leaves the rest of the line to the
  record buffer; decision 0017 C11's later "Output layout" document joins this table as its own key
  per Output (`layout-<output_id>`), which a release that lists it applies with no new stream.
- `KV_state_display`, the state bucket the controller writes: one Output report per Output
  (`output_report_key`), one picture report per Output (`picture_report_key`) and one trial report
  per Output (`trial_report_key`: what the admitted surface presents under a trial), the power setup the
  Pi holds (POWER_SETUP_KEY), the pictures it keeps (KEPT_PICTURES_KEY), the press Central has not taken up
  yet (POWER_PRESS_KEY), what it asks of an external controller (POWER_SWITCH_KEY), and the two
  statements per HDMI port (contracts/node_ports.py, decision 0038: `port_state_key` the port's,
  `display_state_key` its Display's), beside `birth` and `outbox`.
- `RECORD_display`, the circular record buffer: `display.record.power` (one `PowerAttempt` per
  attempt), `display.record.port` and `display.record.display` (each change of a port's or a
  Display's statement, contracts/node_ports.py) and the session's own `display.record.call`, one per call
  of the component's two methods: `hold` (contracts/node_press.py, decision 0061): All off, All on or Resume
  schedule, pressed on the Pi's own page and answered by `HoldMethod`; and `switch`
  (contracts/node_switch.py, decision 0065): what an external controller did with a display's switch, taken by
  `SwitchMethod`.

The slice is built at import, so a key table that does not fit the line fails here, on every
build, before anything ships.

The controller also reads one key of another line (the Frame shows Central's error when it blacks
the Frame): the Player line's `impeded` (contracts/node_impeded.py), through its own `StateReader`
on the same bus, never through the Player's process or screen connection (`BusImpededReports`).
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Awaitable, Callable
from typing import Final

from contracts.node_calibration import (
    TRIAL_DOCUMENT_BYTES,
    TRIAL_REPORT_BYTES,
    TrialReport,
    encode_trial_report,
    trial_document_key,
    trial_report_key,
)
from contracts.node_impeded import IMPEDED_KEY, ImpededFrames, decode_impeded
from contracts.node_kept_pictures import (
    KEPT_PICTURES_BYTES,
    KEPT_PICTURES_KEY,
    KeptPictures,
    encode_kept_pictures,
)
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_names import NODE_NAMES_BYTES, NODE_NAMES_KEY
from contracts.node_output import (
    OUTPUT_DOCUMENT_BYTES,
    OUTPUT_IDS,
    OUTPUT_REPORT_BYTES,
    REGION_DOCUMENT_BYTES,
    SCHEMA_MAJOR,
    OutputReport,
    Power,
    PowerAttempt,
    encode_output_report,
    encode_power_attempt,
    output_document_key,
    output_report_key,
    region_document_key,
)
from contracts.node_picture import (
    PICTURE_DOCUMENT_BYTES,
    PICTURE_REPORT_BYTES,
    PictureReport,
    encode_picture_report,
    picture_document_key,
    picture_report_key,
)
from contracts.node_ports import (
    DISPLAY_RECORD,
    DISPLAY_STATE_BYTES,
    PORT_RECORD,
    PORT_STATE_BYTES,
    DisplayState,
    PortState,
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from contracts.node_power import POWER_SETUP_BYTES, POWER_SETUP_KEY, PowerSetup, encode_held_setup
from contracts.node_press import (
    HOLD_METHOD,
    POWER_PRESS_BYTES,
    POWER_PRESS_KEY,
    PowerPress,
    PressAnswer,
    PressOutcome,
    decode_press_ask,
    encode_press_answer,
    encode_stated_press,
)
from contracts.node_state import PLAYER_LINE
from contracts.node_switch import (
    POWER_SWITCH_KEY,
    POWER_SWITCHES_BYTES,
    SWITCH_METHOD,
    PowerSwitches,
    SwitchSaid,
    decode_switch_said,
    encode_power_switches,
)
from nodeapi.buffers import KeyTable, Slice, desired_bucket, event_buffer, state_bucket
from nodeapi.envelope import MethodCall
from nodeapi.node import NodeSession, Release, StateReader

log = logging.getLogger(__name__)

DISPLAY_COMPONENT: Final = "display"
DISPLAY_VERSION: Final = "1.0.0"                   # the display component's release version (birth)
POWER_RECORD: Final = "record.power"               # emit subject of a PowerAttempt, under the line
STATED_SECONDS: Final = 1.0                        # the longest a press waits to be stated before it is answered
DISPLAY_STATE: Final = KeyTable({**{output_report_key(output): OUTPUT_REPORT_BYTES for output in OUTPUT_IDS},
                                 **{picture_report_key(output): PICTURE_REPORT_BYTES for output in OUTPUT_IDS},
                                 **{trial_report_key(output): TRIAL_REPORT_BYTES for output in OUTPUT_IDS},
                                 **{port_state_key(output): PORT_STATE_BYTES for output in OUTPUT_IDS},
                                 **{display_state_key(output): DISPLAY_STATE_BYTES for output in OUTPUT_IDS},
                                 POWER_SETUP_KEY: POWER_SETUP_BYTES, KEPT_PICTURES_KEY: KEPT_PICTURES_BYTES,
                                 POWER_PRESS_KEY: POWER_PRESS_BYTES, POWER_SWITCH_KEY: POWER_SWITCHES_BYTES})
DISPLAY_DESIRED: Final = KeyTable({**{output_document_key(output): OUTPUT_DOCUMENT_BYTES for output in OUTPUT_IDS},
                                   **{picture_document_key(output): PICTURE_DOCUMENT_BYTES for output in OUTPUT_IDS},
                                   **{region_document_key(output): REGION_DOCUMENT_BYTES for output in OUTPUT_IDS},
                                   **{trial_document_key(output): TRIAL_DOCUMENT_BYTES for output in OUTPUT_IDS},
                                   POWER_SETUP_KEY: POWER_SETUP_BYTES, KEPT_PICTURES_KEY: KEPT_PICTURES_BYTES,
                                   POWER_PRESS_KEY: POWER_PRESS_BYTES, NODE_NAMES_KEY: NODE_NAMES_BYTES})


def _display_slice() -> Slice:
    """The record buffer takes every byte of the display line the two buckets leave."""
    state = state_bucket(DISPLAY_COMPONENT, DISPLAY_STATE)
    desired = desired_bucket(DISPLAY_COMPONENT, DISPLAY_DESIRED)
    records = event_buffer(DISPLAY_COMPONENT, "record",
                           STORE_LINES[DISPLAY_COMPONENT].max_bytes - state.max_bytes - desired.max_bytes)
    return Slice(DISPLAY_COMPONENT, (records, state, desired))


DISPLAY_SLICE: Final[Slice] = _display_slice()


class HoldMethod:
    """`hold` on the display session: one press, answered with what came of it. It is registered before the
    controllers exist, so it answers "not ready" until `serve` gives it what takes presses. The answer is sent
    once the press is stated on the bus, so whoever pressed reads it back."""

    def __init__(self) -> None:
        self._press: Callable[[Power | None], PressOutcome] | None = None
        self._stated: Callable[[], Awaitable[bool]] | None = None

    def serve(self, press: Callable[[Power | None], PressOutcome], session: NodeSession) -> None:
        self._stated = lambda: session.state.published(POWER_PRESS_KEY, timeout=STATED_SECONDS)
        self._press = press

    async def __call__(self, call: MethodCall) -> bytes:
        ask = decode_press_ask(call.payload)
        if self._press is None or self._stated is None:
            return encode_press_answer(PressAnswer(outcome=PressOutcome.NOT_READY))
        outcome = self._press(ask.power)
        if outcome is PressOutcome.TAKEN:
            await self._stated()
        return encode_press_answer(PressAnswer(outcome=outcome))


class SwitchMethod:
    """`switch` on the display session: the newest word on one port's switch. Registered before the controllers
    exist, so until `serve` it refuses, and its caller says it again at its next look."""

    def __init__(self) -> None:
        self._heard: Callable[[SwitchSaid], None] | None = None

    def serve(self, heard: Callable[[SwitchSaid], None]) -> None:
        self._heard = heard

    async def __call__(self, call: MethodCall) -> bytes:
        said = decode_switch_said(call.payload)
        if self._heard is None:
            raise RuntimeError("switch_not_ready")
        self._heard(said)
        return b""


def display_session(release_digest: str, *, url: str = NODE_BUS_URL, hold: HoldMethod | None = None,
                    switch: SwitchMethod | None = None) -> NodeSession:
    """The display component's session, not started: it declares the display line with
    DISPLAY_SLICE, writes birth (Release(DISPLAY_VERSION, digest=release_digest,
    schema_majors={"display": SCHEMA_MAJOR})) at every attach, serves `hold` and `switch` when given, and exposes the
    desired bucket as `session.desired`. Its start() returns at once and it connects forever, so
    the controller never waits on the bus."""
    return NodeSession(DISPLAY_COMPONENT, DISPLAY_SLICE,
                       Release(DISPLAY_VERSION, release_digest, {DISPLAY_COMPONENT: SCHEMA_MAJOR}), url=url,
                       methods={name: method for name, method in ((HOLD_METHOD, hold), (SWITCH_METHOD, switch))
                                if method is not None})


class BusReportSink:
    """`output_power.ReportSink` on the display session: an Output's report is its state key, a
    power attempt one `display.record.power` event. Both only queue on the session, so neither
    blocks the Weston dispatch loop."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_report(self, report: OutputReport) -> None:
        self._session.state.put(output_report_key(report.output_id), encode_output_report(report))

    def emit_attempt(self, attempt: PowerAttempt) -> None:
        self._session.events.emit(POWER_RECORD, encode_power_attempt(attempt), schema_major=SCHEMA_MAJOR)


class BusPowerSetupSink:
    """What the Pi holds as its power setup, stated on the display session (POWER_SETUP_KEY). It only
    queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_setup(self, held: PowerSetup | None) -> None:
        self._session.state.put(POWER_SETUP_KEY, encode_held_setup(held))


class BusPressSink:
    """The press Central has not taken up yet, stated on the display session (POWER_PRESS_KEY). It only
    queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_press(self, press: PowerPress | None) -> None:
        self._session.state.put(POWER_PRESS_KEY, encode_stated_press(press))


class BusSwitchSink:
    """What the Pi asks of an external controller, stated on the display session (POWER_SWITCH_KEY). It only
    queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_switches(self, switches: PowerSwitches) -> None:
        self._session.state.put(POWER_SWITCH_KEY, encode_power_switches(switches))


class BusKeptPicturesSink:
    """What the Pi keeps as its displays' pictures, stated on the display session (KEPT_PICTURES_KEY). It
    only queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_kept(self, kept: KeptPictures | None) -> None:
        self._session.state.put(KEPT_PICTURES_KEY, encode_kept_pictures(kept))


class BusPictureSink:
    """`picture.PictureReports` on the display session: an Output's picture report is its state key
    (`picture_report_key`). It only queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_picture(self, report: PictureReport) -> None:
        self._session.state.put(picture_report_key(report.output_id), encode_picture_report(report))


class BusTrialSink:
    """`trials.TrialReports` on the display session: an Output's trial report is its state key
    (`trial_report_key`). It only queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session

    def put_trial(self, report: TrialReport) -> None:
        self._session.state.put(trial_report_key(report.output_id), encode_trial_report(report))


class BusLayerSink:
    """`layer_statements.LayerSink` on the display session: each port's and Display's statement is its
    own state key and one record, only when it differs from the last one put (the main loop states them
    on every pass). It only queues on the session, so it never blocks."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session
        self._said: dict[str, PortState | DisplayState] = {}

    def put_port(self, state: PortState) -> None:
        self._put(port_state_key(state.output_id), PORT_RECORD, state, encode_port_state)

    def put_display(self, state: DisplayState) -> None:
        self._put(display_state_key(state.output_id), DISPLAY_RECORD, state, encode_display_state)

    def _put(self, key: str, record: str, state: PortState | DisplayState, encode: Callable[..., bytes]) -> None:
        if self._said.get(key) != state:
            self._said[key] = state
            value = encode(state)
            self._session.events.emit(record, value, schema_major=SCHEMA_MAJOR)
            self._session.state.put(key, value)


class BusImpededReports:
    """`central_card.ImpededReports` on the Pi's bus: the Player line's `impeded` key, followed by a
    StateReader of Display's own (`start` returns at once and it connects forever, so the controller
    never waits on the bus). `latest` is the last value that decodes; a value that does not decode
    reads as None (no card), logged once per value. `on_change` callbacks run on the reader's thread
    after each new value."""

    def __init__(self, *, url: str = NODE_BUS_URL) -> None:
        self._reader = StateReader(DISPLAY_COMPONENT, PLAYER_LINE, frozenset({IMPEDED_KEY}), url=url)
        self._lock = threading.Lock()
        self._raw: bytes | None = None
        self._latest: ImpededFrames | None = None
        self._reader.state.on_change(self._changed)

    def start(self) -> None:
        self._reader.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._reader.stop(timeout)

    def on_change(self, callback: Callable[[], None]) -> None:
        """Call `callback()` after each new value of the key (on the reader's thread)."""
        self._reader.state.on_change(lambda _key, _value: callback())

    def latest(self) -> ImpededFrames | None:
        with self._lock:
            return self._latest

    def _changed(self, key: str, raw: bytes) -> None:
        if key != IMPEDED_KEY:
            return
        with self._lock:
            if raw == self._raw:
                return
            self._raw = raw
            try:
                self._latest = decode_impeded(raw)
            except ValueError:
                self._latest = None
                log.warning("the Player's impeded report does not decode; no Central card from it")
