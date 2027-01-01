"""One HDMI port's wanted power and what the Pi saw on it (roadmap 1b; run ledger
.claude/runs/display-1b.md, slice T1); stdlib and contracts only.

Two documents ride the Node bus's `display` store line, one key per Output (HDMI port):

- The **Output document** (Central -> Pi, the display line's desired bucket, key
  `output_document_key(output_id)`): the port's power timetable (Central's decision now, the set
  times it changes at over the next days, read by a Pi that holds no power
  setup, contracts/node_power.py, or whose clock is not synchronised; and 1b's console test on top), plus the power method and the two input switches of the Display last seen on it, and the turn: how the screen
  hangs (contracts/display_turn.py; the bound Frame's turn, 0 for an unbound Output; render
  redesign S2, schema major 9), and the Frame binding: which Frame the Registry binds to the port,
  at which generation and configuration revision (`OutputBinding`, None unbound; decision 0034,
  S4b), the Display Host's handoff input. Its `change` rises whenever the document but `change`
  differs: power, turn or binding. It explains itself, so any writer (Central today, a local writer later) can
  produce it and the Pi needs nothing else.
- The **Output report** (Pi -> Central, the display line's state bucket, key
  `output_report_key(output_id)`): whether a display is connected, its identity and modes as its
  EDID says, which power methods answered a read-only check, the method in use, and the result of
  the last power attempt for the change number it names, and the mode Weston runs on the port
  (`current_mode`, schema major 11). The Pi reports; Central alone decides whether two identities
  are the same Display.
- The **Frame region document** (Central -> Pi, the display line's desired bucket, key
  `region_document_key(output_id)`; issue #124, schema major 11): the bound Frame's rectangle in
  whole pixels on the screen as it hangs, placed by Central, with its own `change`, so a saved
  Position or a new mode never raises the Output document's. The Pi never computes it (decision
  0030); the debug overlay draws inside it.

Each power attempt is also one event on `display.record.power` (`PowerAttempt`), so Central records
every attempt, not only the latest.

Picture is not here (decision 0022, the picture split): from schema major 4 the display's own
settings and Photo Wall's ride their own key each way per Output (contracts/node_picture.py), so a
picture edit never costs power. Central records no report from an older writer (no backwards
compatibility; owner, 2026-10-12: "Yes, accept the gap").

Rules this module owns (one home each):
- the wire shape and its JSON codec (canonical: sorted keys, no spaces, so a digest of the bytes
  is stable for an unchanged document);
- the vocabulary: `PowerMethod`, `Power`, `Darkness`, `InForceKind`, `PowerResult`, `BEST_DETECTED`;
- the set time's text form (`encode_set_time`, `decode_set_time`);
- the best-detected order of methods (`METHOD_PRECEDENCE`, setting #116);
- the bus keys and their largest sizes (the display line's key tables are built from them in
  appliance/display_host/bus.py; Central's writer learns them from the bucket itself).

Rules it does NOT own: what is in force at the Pi's clock and when to act (the Pi's
appliance/display_host/power_timetable.py and output_power.py), the timetable itself 
(rules/power_timetable.py), whether a display is the same Display and whether a Frame
is ready (Central's central/displays/); anything about picture (contracts/node_picture.py).

Durations and calendar set times cross the wire, never a clock reading (the design's rule, from
the owner's "Yes, send 7 days of set times", 2026-10-12): a set time is a calendar time Central
worked out from the house's rules; the Pi compares it only with its
own clock; a test's `for_seconds` counts on the Pi's monotonic clock from when the Pi applies it,
and `remaining_seconds` is the Pi's own count.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, ClassVar, Final, Literal

from contracts.display_turn import DisplayTurn, is_turn
from contracts.node_protocol import token
from contracts.wire_codec import (
    decode,
    encode,
    fields_of,
    list_of,
    optional,
    printable,
    require,
    whole,
)

SCHEMA_MAJOR: Final = 14                        # the display line's schema major (birth, envelope); 13 before a
                                                # drawing and the glass (decision 0048); 12 before the picture correction (0041)
                                                # and the current mode (#124); 12 from the Position trial's keys and the
                                                # Output document's binding (decision 0034, S4b)
DISPLAY_MM_MAX: Final = 2550                    # an EDID base block states at most 255 cm a side

# Every Output a Node can have: the Pi 5's two HDMI connectors, and the two virtual connectors the
# software end-to-end tier runs (player/output_discovery.py's `weston_ini` iterates these).
OUTPUT_IDS: Final[tuple[str, ...]] = ("HDMI-A-1", "HDMI-A-2", "Virtual-1", "Virtual-2")

OUTPUT_DOCUMENT_BYTES: Final = 4096             # an Output document's largest encoding
OUTPUT_REPORT_BYTES: Final = 8192               # an Output report's largest encoding
POWER_ATTEMPT_BYTES: Final = 1024               # a PowerAttempt event's largest encoding
MAX_DISPLAY_MODES: Final = 64                   # the most EDID modes a report carries
MAX_REQUEST_SECONDS: Final = 24 * 3600          # the longest `for_seconds`

_DOCUMENT_PREFIX: Final = "output-"             # desired bucket key: output-<output_id>
_REPORT_PREFIX: Final = "output-"               # state bucket key: output-<output_id>


class PowerMethod(StrEnum):
    """How a display is turned off and on (setting #116)."""
    HDMI_CEC = "hdmi-cec"       # the TV remote-control channel in the HDMI cable
    DDC_CI = "ddc-ci"           # the monitor settings channel in the HDMI cable
    SIGNAL_OFF = "signal-off"   # the Pi stops sending a picture; the panel may sleep
    EXTERNAL = "external-controller"   # the Pi asks, something outside it switches (contracts/node_switch.py)


# Best detected (#116): the first method in this order that answered the read-only check. An external
# controller is never among them: a person has to say which switch it is.
METHOD_PRECEDENCE: Final[tuple[PowerMethod, ...]] = (
    PowerMethod.HDMI_CEC, PowerMethod.DDC_CI, PowerMethod.SIGNAL_OFF)

BEST_DETECTED: Final = "best-detected"
MethodChoice = PowerMethod | Literal["best-detected"]


class Power(StrEnum):
    ON = "on"
    OFF = "off"


class PowerResult(StrEnum):
    """What one power attempt established. Never a claim about pixels (design-language P4)."""
    CONFIRMED = "confirmed"             # the display read back the wanted state (EXTERNAL: its switch did)
    SIGNAL_STOPPED = "signal-stopped"   # signal off: the Pi stopped (or restarted) its picture; nothing claimed about the panel
    DID_NOT_ANSWER = "did-not-answer"   # the method's channel gave no answer in time, or no read-back
    NOT_SUPPORTED = "not-supported"     # no method available for this display (none answered the check)
    ANOTHER_INPUT = "another-input"     # #118 kept it on: the display is showing another input


@dataclass(frozen=True)
class PowerRequest:
    """1b's console test, on top of the timetable. `request_id` is the writer's id for it (Central:
    the power_requests row id); `for_seconds` counts on the Pi from when it applies the test: a test
    always ends."""
    request_id: str
    power: Power
    for_seconds: int

    def __post_init__(self) -> None:
        """ValueError("power_request") unless request_id is a node token, power is a member and
        for_seconds is 1..MAX_REQUEST_SECONDS."""
        require(_is_token(self.request_id) and isinstance(self.power, Power)
                 and whole(self.for_seconds, 1, MAX_REQUEST_SECONDS), "power_request")


# Power and the week (roadmap 2a). The design's rule (decision 0021), from the owner's "Yes, send 7
# days of set times" (2026-10-12): the wire carries durations and calendar set times, never a clock
# reading. A set time is a calendar time Central worked out from the house's
# rules ("2026-10-11T22:00:00Z", whole seconds, UTC), never a reading of Central's clock; the Pi
# compares it with its own clock only.

MAX_POWER_CHANGES: Final = 32                   # the most set times one timetable carries (8 days of 2, with room)
SET_TIME_PATTERN: Final = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"


class Darkness(StrEnum):
    """How a display is dark on purpose (setting #83)."""
    DISPLAY_OFF = "display-off"         # the display's power method turns it off
    BLACK_PICTURE = "black-picture"     # the display stays on; Display Host shows black (slice S2)


class InForceKind(StrEnum):
    """What the Pi is carrying out on one Output (never a claim about pixels)."""
    TEST = "test"                               # 1b's console test, counted on the Pi's monotonic clock
    TIMETABLE = "timetable"                     # the power timetable at the Pi's own clock
    TIMETABLE_RAN_OUT = "timetable-ran-out"     # the Pi's clock is past `until`: the display is left as it is


@dataclass(frozen=True)
class PowerChange:
    """One set time of the power timetable: at `at` (a set time) the display's wanted power becomes
    `power`."""
    at: str
    power: Power

    def __post_init__(self) -> None:
        """ValueError("power_change") unless `at` decodes (`decode_set_time`) and power is a member."""
        require(_is_set_time(self.at) and isinstance(self.power, Power), "power_change")


@dataclass(frozen=True)
class OutputPower:
    """The Output document's power part. `now`: Central's decision, in force from when the Pi reads
    the document until the first change its own clock has reached. `changes`: the timetable,
    strictly increasing `at`, each before `until`. `until`: the end of the timetable's horizon;
    past it the Pi leaves the display as it is (InForceKind.TIMETABLE_RAN_OUT). `test`: 1b's
    console test, on top of the timetable while the Pi's own count runs (slice T drops its
    `reason`)."""
    now: Power
    changes: tuple[PowerChange, ...]
    until: str
    darkness: Darkness
    test: PowerRequest | None

    def __post_init__(self) -> None:
        """ValueError("output_power") unless now and darkness are members, changes holds at most
        MAX_POWER_CHANGES PowerChanges with strictly increasing `at`, every `at` < `until`, `until`
        decodes, and test is None or a PowerRequest."""
        changes = self.changes
        require(isinstance(self.now, Power) and isinstance(self.darkness, Darkness)
                 and isinstance(changes, tuple) and len(changes) <= MAX_POWER_CHANGES
                 and all(isinstance(change, PowerChange) for change in changes)
                 and _is_set_time(self.until)
                 and (self.test is None or isinstance(self.test, PowerRequest)), "output_power")
        moments = [decode_set_time(change.at) for change in changes] + [decode_set_time(self.until)]
        require(all(left < right for left, right in zip(moments, moments[1:], strict=False)), "output_power")


_SET_TIME: Final = re.compile(SET_TIME_PATTERN)
_SET_TIME_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"


def encode_set_time(seconds: int) -> str:
    """UTC seconds as a set time: 1791842400 -> "2026-10-12T22:00:00Z". ValueError("set_time") for a
    negative or non-int value."""
    require(whole(seconds, 0), "set_time")
    try:
        return datetime.fromtimestamp(seconds, UTC).strftime(_SET_TIME_FORMAT)
    except (OverflowError, OSError, ValueError) as error:
        raise ValueError("set_time") from error


def decode_set_time(text: str) -> int:
    """A set time as UTC seconds; ValueError("set_time") for anything not SET_TIME_PATTERN or not a
    real calendar moment. Stdlib only (the Pi runs it)."""
    require(isinstance(text, str) and _SET_TIME.fullmatch(text) is not None, "set_time")
    try:
        return int(datetime.strptime(text, _SET_TIME_FORMAT).replace(tzinfo=UTC).timestamp())
    except ValueError as error:
        raise ValueError("set_time") from error


_FRAME_ID_LONGEST: Final = 96                   # a Frame id's longest token (the binding's, the region's)


@dataclass(frozen=True)
class OutputBinding:
    """The Frame bound to the Output as Central's Registry holds it (frames.device_id/output_id):
    its id, its generation (frames.generation: bind, unbind, a turn and a new screen size raise it)
    and its configuration revision (frames.configuration_revision: a Position Save raises it). The
    Display Host hands the Output to the Player for exactly this Frame (decision 0034, S4b)."""
    frame_id: str
    generation: int
    configuration_revision: int

    def __post_init__(self) -> None:
        """ValueError("output_binding") unless frame_id is a node token of at most _FRAME_ID_LONGEST and
        generation and configuration_revision are >= 1."""
        require(_is_token(self.frame_id, _FRAME_ID_LONGEST) and whole(self.generation, 1)
                and whole(self.configuration_revision, 1), "output_binding")


@dataclass(frozen=True)
class OutputDocument:
    """What is wanted on one HDMI port. `change` rises when the document's body (the power part:
    power, method, switches; the turn; or the binding) differs; the report echoes the change it
    acted on. `power` is the port's power timetable with the console test on top. `turn` is how the
    screen hangs. `binding` is the Frame bound to the port, None unbound: the field is always on
    the wire (the strict decode requires it; no backwards compatibility, decision 0034 E2)."""
    output_id: str
    change: int
    power: OutputPower
    method: MethodChoice
    switch_input_on_power_on: bool      # #117
    never_off_on_other_input: bool      # #118
    turn: DisplayTurn                   # how the screen hangs: the bound Frame's frames.turn, 0 unbound
    binding: OutputBinding | None       # the bound Frame; None unbound

    def __post_init__(self) -> None:
        """ValueError("output_document") unless output_id is in OUTPUT_IDS, change >= 1, power is an
        OutputPower, method is a PowerMethod or BEST_DETECTED, the two switches are bools,
        `is_turn(turn)`, and binding is None or an OutputBinding."""
        require(self.output_id in OUTPUT_IDS and whole(self.change, 1)
                 and isinstance(self.power, OutputPower)
                 and (isinstance(self.method, PowerMethod) or _is_best_detected(self.method))
                 and type(self.switch_input_on_power_on) is bool and type(self.never_off_on_other_input) is bool
                 and is_turn(self.turn)
                 and (self.binding is None or isinstance(self.binding, OutputBinding)),
                 "output_document")


@dataclass(frozen=True)
class DisplayIdentity:
    """A display's identity as its EDID states it, normalised on the Pi but never matched there.
    `maker` is the three-letter PNP id ("XYM"); `product` the 16-bit product code (5475); `name` the
    monitor-name descriptor ("MNN", "" when absent); `serial` the serial-text descriptor when present
    and non-blank, else the 32-bit serial number in decimal when non-zero, else None."""
    maker: str
    product: int
    name: str
    serial: str | None
    # As a field of a pydantic model (contracts/node_ports.py) it takes exactly these fields.
    __pydantic_config__: ClassVar = {"extra": "forbid"}

    def __post_init__(self) -> None:
        """ValueError("display_identity") unless maker matches [A-Z]{3}, 0 <= product <= 65535,
        name is printable and <= 13 characters, serial is None or 1..32 printable characters."""
        require(isinstance(self.maker, str) and _MAKER.fullmatch(self.maker) is not None
                 and whole(self.product, 0, 65535) and printable(self.name, 0, 13)
                 and (self.serial is None or printable(self.serial, 1, 32)), "display_identity")


MAX_SCREEN_SIDE: Final = 16384                  # DisplayMode's bound, and a screen's as it hangs


@dataclass(frozen=True)
class DisplayMode:
    """One mode the EDID offers. Refresh in millihertz, so 59.94 Hz is exact (59940)."""
    width: int
    height: int
    refresh_millihertz: int
    preferred: bool = False

    def __post_init__(self) -> None:
        """ValueError("display_mode") unless 1 <= width, height <= MAX_SCREEN_SIDE and
        1000 <= refresh_millihertz <= 1_000_000."""
        require(whole(self.width, 1, MAX_SCREEN_SIDE) and whole(self.height, 1, MAX_SCREEN_SIDE)
                 and whole(self.refresh_millihertz, 1000, 1_000_000) and type(self.preferred) is bool, "display_mode")


@dataclass(frozen=True)
class InForce:
    """What the Pi is carrying out on one Output. TEST: the console test `request_id`, with the Pi's
    own count of what is left. TIMETABLE: the timetable's `power` at the Pi's clock, `since` the set
    time of the change in force (None while the document's `now` is). TIMETABLE_RAN_OUT: the Pi's
    clock is past `until`; nothing is wanted (`power` None)."""
    kind: InForceKind
    power: Power | None
    request_id: str | None
    remaining_seconds: int | None
    since: str | None

    def __post_init__(self) -> None:
        """ValueError("in_force") for any combination but the three above."""
        kind = self.kind
        test = kind is InForceKind.TEST
        require(isinstance(kind, InForceKind)
                 and (self.power is None if kind is InForceKind.TIMETABLE_RAN_OUT else isinstance(self.power, Power))
                 and (_is_token(self.request_id) if test else self.request_id is None)
                 and (whole(self.remaining_seconds, 0, MAX_REQUEST_SECONDS) if test
                      else self.remaining_seconds is None)
                 and (self.since is None or (kind is InForceKind.TIMETABLE and _is_set_time(self.since))),
                 "in_force")


@dataclass(frozen=True)
class OutputReport:
    """What the Pi saw on one HDMI port. `identity` None = unreadable now (Central keeps the Display
    it last recorded); `answers` = methods that answered the read-only check, in METHOD_PRECEDENCE
    order; `method` = the one the Pi uses (None while none answered; EXTERNAL is never among the answers); `for_change` = the document
    change these results belong to (None: no document seen since the controller started); `result`
    = the last attempt's result for that change (None: no attempt for it yet, e.g. the display was
    already in the wanted state at start and was left alone); `in_force` = the request the Pi is
    carrying out (None without a document); `size_mm` = the display's picture area as built, in whole
    millimetres (width, height), as its EDID base block states it (None: not stated, or no EDID);
    `current_mode` = the mode Weston runs on the port (width, height) as the display is built, never
    turned (None: disconnected, or not known)."""
    output_id: str
    connected: bool
    identity: DisplayIdentity | None
    modes: tuple[DisplayMode, ...]
    answers: tuple[PowerMethod, ...]
    method: PowerMethod | None
    for_change: int | None
    result: PowerResult | None
    in_force: InForce | None
    size_mm: tuple[int, int] | None
    current_mode: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        """ValueError("output_report") unless output_id is in OUTPUT_IDS, modes has at most
        MAX_DISPLAY_MODES entries, answers are unique and in METHOD_PRECEDENCE order, method is in
        answers when set, for_change >= 1 when set, size_mm is None or a tuple of two ints (never
        bools) each in 1..DISPLAY_MM_MAX, and current_mode is None or a tuple of two ints (never
        bools) each in 1..MAX_SCREEN_SIDE. `for_change` names power changes only."""
        answers = self.answers
        require(self.output_id in OUTPUT_IDS and type(self.connected) is bool
                 and (self.identity is None or isinstance(self.identity, DisplayIdentity))
                 and isinstance(self.modes, tuple) and len(self.modes) <= MAX_DISPLAY_MODES
                 and all(isinstance(mode, DisplayMode) for mode in self.modes)
                 and isinstance(answers, tuple) and all(isinstance(method, PowerMethod) for method in answers)
                 and list(answers) == sorted(set(answers), key=METHOD_PRECEDENCE.index)
                 and (self.method is None or self.method in answers or self.method is PowerMethod.EXTERNAL)
                 and (self.for_change is None or whole(self.for_change, 1))
                 and (self.result is None or isinstance(self.result, PowerResult))
                 and (self.in_force is None or isinstance(self.in_force, InForce))
                 and (self.size_mm is None or (isinstance(self.size_mm, tuple) and len(self.size_mm) == 2
                                               and all(whole(side, 1, DISPLAY_MM_MAX) for side in self.size_mm)))
                 and (self.current_mode is None or (isinstance(self.current_mode, tuple) and len(self.current_mode) == 2
                                                    and all(whole(side, 1, MAX_SCREEN_SIDE)
                                                            for side in self.current_mode))),
                 "output_report")


@dataclass(frozen=True)
class PowerAttempt:
    """One power attempt, as a `display.record.power` event. `in_force` is what was carried out: a
    TEST or the TIMETABLE, never TIMETABLE_RAN_OUT (nothing is carried out then)."""
    output_id: str
    for_change: int
    in_force: InForce
    method: PowerMethod | None
    result: PowerResult
    elapsed_ms: int

    def __post_init__(self) -> None:
        """ValueError("power_attempt") unless output_id is in OUTPUT_IDS, for_change >= 1, in_force is
        an InForce of kind TEST or TIMETABLE, method (when set) and result are members, and
        elapsed_ms >= 0."""
        require(self.output_id in OUTPUT_IDS and whole(self.for_change, 1)
                 and isinstance(self.in_force, InForce) and self.in_force.kind is not InForceKind.TIMETABLE_RAN_OUT
                 and (self.method is None or isinstance(self.method, PowerMethod))
                 and isinstance(self.result, PowerResult) and whole(self.elapsed_ms, 0), "power_attempt")


def output_document_key(output_id: str) -> str:
    """The desired-bucket key of `output_id`'s document: "output-HDMI-A-1". ValueError("output_id")
    for an id outside OUTPUT_IDS."""
    if output_id not in OUTPUT_IDS:
        raise ValueError("output_id")
    return _DOCUMENT_PREFIX + output_id


def output_report_key(output_id: str) -> str:
    """The state-bucket key of `output_id`'s report: "output-HDMI-A-1". ValueError("output_id")."""
    if output_id not in OUTPUT_IDS:
        raise ValueError("output_id")
    return _REPORT_PREFIX + output_id


def encode_output_document(document: OutputDocument) -> bytes:
    """Canonical JSON (sorted keys, no spaces, snake_case field names, enums as their values) of at
    most OUTPUT_DOCUMENT_BYTES; ValueError("output_document_too_large") past it."""
    return encode(document, OUTPUT_DOCUMENT_BYTES, "output_document_too_large")


def decode_output_document(raw: bytes) -> OutputDocument:
    """The document `raw` encodes (contracts.strict_json rules: no duplicate keys, no NaN, no
    unknown field); ValueError("output_document") for anything else."""
    def build(value: dict[str, Any]) -> OutputDocument:
        method, binding = value["method"], value["binding"]
        return OutputDocument(**{
            **value, "power": _output_power(value["power"]),
            "method": BEST_DETECTED if _is_best_detected(method) else PowerMethod(method),
            "binding": None if binding is None else OutputBinding(**fields_of(OutputBinding, binding))})
    return decode(raw, OUTPUT_DOCUMENT_BYTES, OutputDocument, build, "output_document")


def encode_output_report(report: OutputReport) -> bytes:
    """Canonical JSON of at most OUTPUT_REPORT_BYTES; ValueError("output_report_too_large")."""
    return encode(report, OUTPUT_REPORT_BYTES, "output_report_too_large")


def decode_output_report(raw: bytes) -> OutputReport:
    """ValueError("output_report") for anything but a valid encoding."""
    def build(value: dict[str, Any]) -> OutputReport:
        identity, in_force, size_mm = value["identity"], value["in_force"], value["size_mm"]
        current_mode = value["current_mode"]
        return OutputReport(**{
            **value,
            "identity": None if identity is None else DisplayIdentity(**fields_of(DisplayIdentity, identity)),
            "modes": tuple(DisplayMode(**fields_of(DisplayMode, mode)) for mode in list_of(value["modes"])),
            "answers": tuple(PowerMethod(method) for method in list_of(value["answers"])),
            "method": optional(PowerMethod, value["method"]),
            "result": optional(PowerResult, value["result"]),
            "in_force": None if in_force is None else _in_force(in_force),
            "size_mm": None if size_mm is None else tuple(list_of(size_mm)),
            "current_mode": None if current_mode is None else tuple(list_of(current_mode))})
    return decode(raw, OUTPUT_REPORT_BYTES, OutputReport, build, "output_report")


def encode_power_attempt(attempt: PowerAttempt) -> bytes:
    """Canonical JSON of at most POWER_ATTEMPT_BYTES; ValueError("power_attempt_too_large")."""
    return encode(attempt, POWER_ATTEMPT_BYTES, "power_attempt_too_large")


def decode_power_attempt(raw: bytes) -> PowerAttempt:
    """ValueError("power_attempt") for anything but a valid encoding."""
    def build(value: dict[str, Any]) -> PowerAttempt:
        return PowerAttempt(**{**value, "in_force": _in_force(value["in_force"]),
                               "method": optional(PowerMethod, value["method"]),
                               "result": PowerResult(value["result"])})
    return decode(raw, POWER_ATTEMPT_BYTES, PowerAttempt, build, "power_attempt")


# --- The Frame region (issue #124; debug overlay design revision 2, "Design-it-twice" A) ----------
#
# Central -> Pi, the display line's desired bucket, key `region_document_key(output_id)`, beside the
# Output and picture documents with its own change number (0022's precedent), so a saved Position
# never raises the Output document's `change`. Central places the Frame (contracts/models.py
# `frame_placement`) and sends the whole pixels; the Pi only checks the fit and falls back (decision
# 0030: Display Host never computes a Frame's geometry). The owner, 2026-10-20: "make sure that the
# debug overlay shows within the configured Frame regions when available, and only falls back to
# the Display when the Frames are not configured or cannot be met".

REGION_DOCUMENT_BYTES: Final = 1024             # a region document's largest encoding
_REGION_PREFIX: Final = "region-"               # desired bucket key: region-<output_id>


@dataclass(frozen=True)
class OutputRect:
    """A rectangle in whole pixels on a screen as it hangs: the wire copy of a contracts/frame_fit.py
    `Placement`'s four numbers (`appliance` may not import frame_fit). Top-left corner and size."""
    x: int
    y: int
    width: int
    height: int

    def __post_init__(self) -> None:
        """ValueError("output_rect") unless x and y are ints (never bools) in 0..MAX_SCREEN_SIDE - 1
        and width and height ints in 1..MAX_SCREEN_SIDE."""
        require(whole(self.x, 0, MAX_SCREEN_SIDE - 1) and whole(self.y, 0, MAX_SCREEN_SIDE - 1)
                 and whole(self.width, 1, MAX_SCREEN_SIDE) and whole(self.height, 1, MAX_SCREEN_SIDE),
                 "output_rect")


@dataclass(frozen=True)
class FrameRegion:
    """One Output's Frame rectangle: the bound Frame, the screen as it hangs (width, height) that
    Central placed it on (central/displays/model.py `screen_px` turned by the Frame's turn), and the
    Frame's `rect` on that screen."""
    frame_id: str
    screen: tuple[int, int]
    rect: OutputRect

    def __post_init__(self) -> None:
        """ValueError("frame_region") unless frame_id is a node token (contracts.node_protocol
        `token`, at most 96 characters), screen is a tuple of two ints (never bools) in
        1..MAX_SCREEN_SIDE, rect is an OutputRect, and rect lies wholly on screen
        (rect.x + rect.width <= screen[0] and rect.y + rect.height <= screen[1])."""
        screen, rect = self.screen, self.rect
        require(_is_token(self.frame_id, _FRAME_ID_LONGEST)
                 and isinstance(screen, tuple) and len(screen) == 2
                 and all(whole(side, 1, MAX_SCREEN_SIDE) for side in screen)
                 and isinstance(rect, OutputRect)
                 and rect.x + rect.width <= screen[0] and rect.y + rect.height <= screen[1], "frame_region")


@dataclass(frozen=True)
class FrameRegionDocument:
    """What Central wants the debug overlay to know about one HDMI port's Frame. `change` rises
    whenever `region` differs from the one last sent for this Output, and only then. `region` None:
    no Frame is bound to the Output, or Central knows no screen size for it."""
    output_id: str
    change: int
    region: FrameRegion | None

    def __post_init__(self) -> None:
        """ValueError("region_document") unless output_id is in OUTPUT_IDS, change is an int >= 1
        (never a bool) and region is None or a FrameRegion."""
        require(self.output_id in OUTPUT_IDS and whole(self.change, 1)
                 and (self.region is None or isinstance(self.region, FrameRegion)), "region_document")


def region_document_key(output_id: str) -> str:
    """The desired-bucket key of `output_id`'s region document: "region-HDMI-A-1".
    ValueError("output_id") for an id outside OUTPUT_IDS."""
    if output_id not in OUTPUT_IDS:
        raise ValueError("output_id")
    return _REGION_PREFIX + output_id


def encode_region_document(document: FrameRegionDocument) -> bytes:
    """Canonical JSON (contracts.wire_codec `encode`) of at most REGION_DOCUMENT_BYTES;
    ValueError("region_document_too_large") past it."""
    return encode(document, REGION_DOCUMENT_BYTES, "region_document_too_large")


def decode_region_document(raw: bytes) -> FrameRegionDocument:
    """The document `raw` encodes (strict, exactly the dataclasses' field names); ValueError(
    "region_document") for anything else. A refused document refuses only itself: the Pi keeps
    power and turn as they are and the debug overlay falls back to the whole Output."""
    def build(value: dict[str, Any]) -> FrameRegionDocument:
        region = value["region"]
        return FrameRegionDocument(**{**value, "region": None if region is None else _frame_region(region)})
    return decode(raw, REGION_DOCUMENT_BYTES, FrameRegionDocument, build, "region_document")


def encode_frame_region(region: FrameRegion) -> bytes:
    """Canonical JSON of `region` alone: the text the display controller hands the shell's `region`
    op and the shell forwards verbatim to the overlay client (frame protocol v5)."""
    return encode(region, REGION_DOCUMENT_BYTES, "frame_region_too_large")


def decode_frame_region(raw: bytes) -> FrameRegion:
    """The region `raw` encodes (strict, at most REGION_DOCUMENT_BYTES); ValueError("frame_region")
    for anything else. The overlay client's one parser of what the shell forwarded."""
    return decode(raw, REGION_DOCUMENT_BYTES, FrameRegion, _frame_region, "frame_region")


# --- Central's card (the Frame shows Central's error when it blacks the Frame; BUILD.md) ------------
#
# Composed by Display Host's controller per Output from the admitted Player run's `impeded` report
# (contracts/node_impeded.py; the rule: appliance/display_host/central_card.py), carried to the
# overlay client by the shell's `central_card` event (frame protocol, pw_diagnostic_manager_v1
# version 6), forwarded verbatim. The overlay client draws the health judge's card, else Central's,
# else nothing; Central's card is drawn in Central's look, labelled "Central", never the Pi card's
# tint or amber. Its lines are Central's words (contracts/room_light.py CentralWords) verbatim.
# Stdlib only, like every shape the shell and the overlay client read.

CENTRAL_CARD_BYTES: Final = 1024                # a card's largest encoding (two lines of 96 four-byte characters fit)
CENTRAL_CARD_LINE_MAX: Final = 96               # characters per line: contracts/room_light.py CENTRAL_LINE_MAX


@dataclass(frozen=True)
class CentralCard:
    """Central's card for one Output: Central's two lines, verbatim."""
    output_id: str
    line1: str
    line2: str

    def __post_init__(self) -> None:
        """ValueError("central_card") unless output_id is in OUTPUT_IDS and each line is 1..
        CENTRAL_CARD_LINE_MAX printable characters."""
        require(self.output_id in OUTPUT_IDS and printable(self.line1, 1, CENTRAL_CARD_LINE_MAX)
                 and printable(self.line2, 1, CENTRAL_CARD_LINE_MAX), "central_card")


def encode_central_card(card: CentralCard) -> bytes:
    """Canonical JSON of at most CENTRAL_CARD_BYTES: the text the controller hands the shell's
    `central_card` op and the shell forwards verbatim (empty text: no card)."""
    return encode(card, CENTRAL_CARD_BYTES, "central_card_too_large")


def decode_central_card(raw: bytes) -> CentralCard:
    """The card `raw` encodes (strict, exactly the dataclass's field names, at most
    CENTRAL_CARD_BYTES); ValueError("central_card") for anything else. The overlay client's one
    parser of what the shell forwarded."""
    return decode(raw, CENTRAL_CARD_BYTES, CentralCard, lambda value: CentralCard(**value), "central_card")


# The checks and the codec above share these: one home for the wire's rules.

_MAKER: Final = re.compile(r"[A-Z]{3}")


def _is_token(value: object, longest: int = 128) -> bool:
    """A node token (contracts.node_protocol.token) of at most `longest` characters."""
    try:
        token(value, longest)
    except ValueError:
        return False
    return True


def _is_best_detected(value: object) -> bool:
    return type(value) is str and value == BEST_DETECTED


def _is_set_time(value: object) -> bool:
    try:
        decode_set_time(value)  # type: ignore[arg-type]
    except ValueError:
        return False
    return True


def _power_request(value: object) -> PowerRequest:
    request = fields_of(PowerRequest, value)
    return PowerRequest(**{**request, "power": Power(request["power"])})


def _output_power(value: object) -> OutputPower:
    power = fields_of(OutputPower, value)
    test = power["test"]
    return OutputPower(**{
        **power, "now": Power(power["now"]), "darkness": Darkness(power["darkness"]),
        "changes": tuple(PowerChange(**{**(change := fields_of(PowerChange, item)), "power": Power(change["power"])})
                         for item in list_of(power["changes"])),
        "test": None if test is None else _power_request(test)})


def _frame_region(value: object) -> FrameRegion:
    region = fields_of(FrameRegion, value)
    return FrameRegion(**{**region, "screen": tuple(list_of(region["screen"])),
                          "rect": OutputRect(**fields_of(OutputRect, region["rect"]))})


def _in_force(value: object) -> InForce:
    in_force = fields_of(InForce, value)
    return InForce(**{**in_force, "kind": InForceKind(in_force["kind"]),
                      "power": optional(Power, in_force["power"])})


__all__ = [
    "CENTRAL_CARD_BYTES", "CENTRAL_CARD_LINE_MAX", "CentralCard", "decode_central_card", "encode_central_card",
    "BEST_DETECTED", "DISPLAY_MM_MAX", "MAX_DISPLAY_MODES", "MAX_REQUEST_SECONDS", "METHOD_PRECEDENCE",
    "OUTPUT_DOCUMENT_BYTES", "OUTPUT_IDS", "OUTPUT_REPORT_BYTES", "POWER_ATTEMPT_BYTES",
    "MAX_POWER_CHANGES", "SCHEMA_MAJOR", "SET_TIME_PATTERN", "Darkness", "DisplayIdentity", "DisplayMode",
    "InForce", "InForceKind", "MethodChoice", "OutputBinding", "OutputDocument", "OutputPower", "OutputReport",
    "Power", "PowerAttempt", "PowerChange", "PowerMethod", "PowerRequest", "PowerResult",
    "decode_output_document", "decode_output_report", "decode_power_attempt", "decode_set_time",
    "encode_output_document", "encode_output_report", "encode_power_attempt", "encode_set_time",
    "output_document_key", "output_report_key",
    "MAX_SCREEN_SIDE", "REGION_DOCUMENT_BYTES", "FrameRegion", "FrameRegionDocument", "OutputRect",
    "decode_frame_region", "decode_region_document", "encode_frame_region", "encode_region_document",
    "region_document_key",
]
