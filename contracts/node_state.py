"""State keys on a Node's lines that any client reads (0017 C4, C11: documents and state are readable
by any client): Central through its link, Home Assistant through the Pi's read-only door
(contracts/node_link.py NODE_DOOR_PORT). Contracts and pydantic only: the Pi runs it.

A key's subject is nodeapi.buffers `state_prefix(line) + key`, in the line's state bucket
`state_stream(line)`; a value is canonical JSON (contracts.wire_codec) and decodes strictly.

- `birth` (every component's state bucket; nodeapi.node NodeSession writes it at every attach):
  `Birth`, who the component is and which schema majors its release reads.
- `node` (the host line, HostCore; decision 0038): `NodeState`, the Node layer's own statement: which
  Node, of what kind, which release, which boot, how far its start got and what is wrong with it. A
  reader holding two boots knows the Node started again. `host.record.node` (HOST_NODE_RECORD) is the
  same value, one record per change, so a reader that follows a Reboot misses no boot between two
  reads. Its one other writer is HostCore's unit's stop step, which rewrites `wrong` as `cant_tell`.
- `reboot` (HostCore's bus method, HOST_REBOOT_METHOD; decision 0038): `NodeReboot` in,
  `NodeRebootAnswer` out, answered before the Node goes down, judged in this order: a request id
  already served on this boot: `already_done`; another boot than the current one: `already_done`; a
  reboot under way: `already_rebooting`; one asked on this boot that could not be begun:
  `reboot_not_possible`; else `accepted`. Central alone asks it, over the Node's fleet-pipe link
  (central/fleet/pi_reboot.py). The Reboot ends on `NodeState.boot` alone.
- `facts` (the host line, HostCore; decision 0034, S4a): contracts/node_host_facts.py
  `HostFactsState`, the host's short text facts and its boot report, put when they change.
- `metrics` (the host line, HostCore): contracts/node_observation.py `HostMetricsState`, the host's
  metrics, put when their categorical state changes (`metrics_state_key`: a band of
  `HOST_METRIC_BANDS`, a count or flag, which metrics, the fault), never more often than every
  HOST_METRICS_EVERY seconds; and, whatever they read, again HOST_METRICS_REPEAT_SECONDS after the last
  put, so a temperature or a load read here is never old. Central's console reads
  both from what it records (central/fleet/node_observations.py `fleet_hosts_in`).
- The Player's own line (0017 E7/E8, pulled into #106; the Player declares it):
  `frames`, `FrameReports`: per Frame it draws, the binding generation it draws, its Output,
  whether it is showing, the light on the Frame at its centre as last drawn, why it draws
  nothing there (`FrameNotDrawn`), and what it presents there (`Presenting`, decision 0039: the
  layer, its photo and since when). A Player that stops leaves its last value, and the next run writes
  its own as soon as it is on the bus: a reader takes a reason, and what is presented, only while the
  Player is stated Running (contracts/fault_order.py, contracts/layers.py `frame_showing`);
  `room-lights-drawn`, contracts/room_light.py `RoomLightsDrawn`: what the Player last drew its
  Frames with, repeated at least every ROOM_LIGHTS_DRAWN_REPEAT_SECONDS so Central judges it by age;
  `impeded`, contracts/node_impeded.py `ImpededFrames`: which of its Frames Central's doubt blacks now
  (its own module, so the Pi's health judge can never import it; a new key under major 1).

A Frame report counts for a Frame only while its `generation` equals Central's binding generation
for that Frame (contracts/central_api.py `DrivenBy.generation`); a reader holding another
generation treats the report as not said.
"""
from __future__ import annotations

from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_serializer, model_validator

from contracts.identifiers import Identifier, Instant, TargetIdentifier
from contracts.layers import (
    CANT_TELL,
    NodeFault,
    NodeRebootOutcome,
    NodeWrong,
    PlayerReason,
    StartStepName,
)
from contracts.node_host_facts import MAX_HOST_FACTS_BYTES
from contracts.node_link import SERIAL_PATTERN
from contracts.node_observation import MAX_OBSERVATION_BYTES
from contracts.node_output import SET_TIME_PATTERN
from contracts.room_light import Lux
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

BIRTH_KEY: Final = "birth"                 # every state bucket: the component's birth
BIRTH_BYTES: Final = 4096                  # its largest value (nodeapi.buffers RESERVED_STATE_BYTES)
HOST_LINE: Final = "host"
HOST_NODE_KEY: Final = "node"              # the host line's state key of NodeState
HOST_NODE_BYTES: Final = 1024              # its largest value, and the largest HOST_NODE_RECORD
HOST_NODE_RECORD: Final = "record.node"    # the record's subject under the host line: a NodeState per change
NODE_REBOOT_BYTES: Final = 512             # the largest NodeReboot or NodeRebootAnswer
HOST_REBOOT_METHOD: Final = "reboot"       # the host line's bus method: NodeReboot in, NodeRebootAnswer out
HOST_FACTS_KEY: Final = "facts"            # the host line's state key of HostFactsState
HOST_FACTS_BYTES: Final = MAX_HOST_FACTS_BYTES   # its largest value (contracts/node_host_facts.py)
HOST_METRICS_KEY: Final = "metrics"        # the host line's state key of HostMetricsState
HOST_METRICS_BYTES: Final = MAX_OBSERVATION_BYTES   # its largest value (contracts/node_observation.py)
HOST_METRICS_EVERY: Final = 15             # seconds: the host puts its metrics at most this often
HOST_METRICS_REPEAT_SECONDS: Final = 60    # and at least this often, changed or not
PLAYER_LINE: Final = "player"              # the Player's line (contracts.node_link.STORE_LINES)
PLAYER_COMPONENT: Final = "player"         # the component writing it, and its birth's name
PLAYER_SCHEMA_MAJOR: Final = 3             # the major of the Player line's keys below (its birth names it);
                                           # 2 from `FrameReport.not_drawn` (decision 0038, step 5),
                                           # 3 from `FrameReport.presenting` (decision 0039)
FRAMES_KEY: Final = "frames"               # the Player line's state key of FrameReports
FRAMES_PER_PLAYER_MAX: Final = 16
FRAME_REPORTS_BYTES: Final = 16 * 1024      # holds FRAMES_PER_PLAYER_MAX reports with every field at its
                                           # longest (decision 0039; tests/test_node_state_presenting.py)
ROOM_LIGHTS_DRAWN_KEY: Final = "room-lights-drawn"   # the Player line's state key of RoomLightsDrawn

OUTPUT_ID_PATTERN: Final = r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}"   # contracts.node_protocol `token`
OutputId = Annotated[str, Field(pattern=rf"^{OUTPUT_ID_PATTERN}$", title="OutputId")]

# One start of the Node: the kernel's boot id, equal or different, never ordered.
BootId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", title="BootId")]

# A moment on the Node's own clock (contracts/node_output.py `encode_set_time`): shown to people, and
# compared only with another of the same Node.
SetTime = Annotated[str, Field(pattern=rf"^{SET_TIME_PATTERN}$", title="SetTime")]

# A request's name: Central's is the console's request id (a UUID's text).
RequestId = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$", title="RequestId")]


class Birth(Model):
    """A component's birth (nodeapi.node NodeSession): its name, its release's semantic version and
    digest, its line's pipe, the schema major per vocabulary it writes, and its slice's digest."""
    component: Annotated[str, Field(pattern=r"^[a-z]+$")]
    version: Annotated[str, Field(min_length=1, max_length=64)]
    pipe: Literal["fleet", "show"]
    release_digest: Annotated[str, Field(min_length=1, max_length=128)]
    schema_majors: dict[str, Annotated[int, Field(ge=1)]]
    slice_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StartFailure(Model):
    """Why a step of the Node's start failed: the stage record's fault token (appliance/kernel/
    boot_stage.py `fault_token`), and, for want of room, the bytes it needed and the bytes there were
    (both or neither)."""
    reason: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,63}$")]
    needed_bytes: Annotated[int, Field(ge=0, lt=2**63)] | None
    room_bytes: Annotated[int, Field(ge=0, lt=2**63)] | None

    @model_validator(mode="after")
    def _its_numbers_come_together(self) -> Self:
        if (self.needed_bytes is None) != (self.room_bytes is None):
            raise ValueError("start_failure_bytes")
        return self


class StartStep(Model):
    """How far this start of the Node got: the step it is in or failed in, or `done`."""
    step: StartStepName
    failed: StartFailure | None

    @model_validator(mode="after")
    def _a_finished_start_did_not_fail(self) -> Self:
        if self.step is StartStepName.DONE and self.failed is not None:
            raise ValueError("start_step_failed")
        return self


class NodeState(Model):
    """The Node layer's statement (HostCore, the host line's `node` key): its serial, the release it
    booted (the base's tag) and this start of it; its `kind` ("Raspberry Pi 5"; None: the hardware
    does not say), how far its start got (None: not known) and what is `wrong` with it: its faults,
    each at most once, in `NodeFault` order, none when it is healthy, or `cant_tell`. A start that
    failed is always one of the faults, and the fault names nothing else."""
    serial: Annotated[str, Field(pattern=rf"^{SERIAL_PATTERN}$")]
    version: Annotated[str, Field(min_length=1, max_length=128)]
    boot: BootId
    kind: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    start: StartStep | None = None
    wrong: NodeWrong = CANT_TELL

    @model_validator(mode="after")
    def _its_faults_are_in_order_and_agree_with_its_start(self) -> Self:
        if self.wrong == CANT_TELL:
            return self
        if self.wrong != tuple(fault for fault in NodeFault if fault in self.wrong):
            raise ValueError("node_state_wrong")
        if (NodeFault.START_FAILED in self.wrong) != (self.start is not None and self.start.failed is not None):
            raise ValueError("node_state_start")
        return self


class NodeReboot(Model):
    """An ask of the Node's `reboot`: its name, the boot the asker read when it was asked, and why."""
    request_id: RequestId
    boot: BootId
    reason: Annotated[str, Field(min_length=1, max_length=128)]


class NodeRebootAnswer(Model):
    """The answer to `reboot`, given before the Node goes down."""
    outcome: NodeRebootOutcome


class FrameNotDrawn(Model):
    """Why the Player draws nothing on a Frame something is wanted on, and since when. Stated once that
    has lasted the allowed time (contracts/node_faults.py FIRST_PHOTO_WINDOW_MS), so a healthy start
    states none; another reason for the same darkness keeps its `since`."""
    reason: PlayerReason
    since: SetTime


Fraction = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class Presenting(Model):
    """What the Player presents on a Frame now (decision 0039): of the composition its Output last
    acknowledged drawing for this binding, the topmost layer that can be seen and carries a photo
    (player/visibility.py `visible_now`, a layer with a `variant`): its `assignment_id` (a continuation
    slot's own generated id), its photo (`asset_id`: the variant's, Photo Wall's own id, never an Immich
    one), since when (show time) that layer has been the one presented there, the window of the photo
    it draws (`window`: left, top, right, bottom in fractions of the photo, contracts/photo_crop.py
    `crop_window` as player/planes.py draws it) and the Frame's shape it draws that window at (`aspect`,
    width over height). The Player's statement of what it presents, not of what the panel lights up.
    Level state: it changes only when another layer becomes the one presented. `own` (decision 0063): it is
    of the Node's own queue, a photo Central does not know. Serialised only when true."""
    assignment_id: Identifier
    asset_id: Identifier
    since: Instant                              # show time (player/show_clock.py): Central's clock as the Player carries it
    window: tuple[Fraction, Fraction, Fraction, Fraction]
    aspect: float = Field(gt=0)
    own: bool = False

    @model_serializer(mode="wrap")
    def _own_only_when_true(self, handler):
        value = handler(self)
        if not self.own:
            value.pop("own", None)
        return value

    @model_validator(mode="after")
    def _a_window_has_area(self) -> Self:
        left, top, right, bottom = self.window
        if not (left < right and top < bottom):
            raise ValueError("presenting_window")
        return self


class FrameReport(Model):
    """One Frame as its Player draws it: the binding `generation` it draws (it counts only while it
    equals Central's), the HDMI port, whether its picture is on screen, the light on the Frame at
    its centre as last drawn (None: no room-lights document drawn since the Player started), and
    since when (show time) it has been playing Central's continuation (decision 0032: the slots
    past the plan's layers, with no planned layer between; None while it draws a planned layer or
    nothing). Worded for people as "playing Central's continuation since 14:02": the Player's own
    fact, never a statement that Central is down. `not_drawn` (decision 0038, step 5): why it draws
    nothing there; None while it draws, or is dark on purpose. `presenting` (decision 0039): what it
    presents there; None while no layer with a photo can be seen (black, nothing drawn, a fallback),
    so a Frame presenting a photo is showing."""
    frame_id: TargetIdentifier
    generation: int = Field(ge=1)
    output_id: OutputId
    showing: bool
    light_lux: Lux | None
    continuing_since: Instant | None = None    # show time; None: not playing a continuation
    not_drawn: FrameNotDrawn | None = None
    presenting: Presenting | None = None

    @model_validator(mode="after")
    def _a_frame_shown_is_drawn(self) -> Self:
        if self.showing and self.not_drawn is not None:
            raise ValueError("frame_report_not_drawn")
        if self.presenting is not None and not self.showing:
            raise ValueError("frame_report_presenting")
        return self


class FrameReports(Model):
    """Every Frame the Player draws now (level state: a Frame it no longer draws is absent)."""
    frames: tuple[FrameReport, ...] = Field(max_length=FRAMES_PER_PLAYER_MAX)


def encode_birth(birth: Birth) -> bytes:
    """Canonical JSON of at most BIRTH_BYTES."""
    return encode(birth.model_dump(mode="json"), BIRTH_BYTES, "birth_too_large")


def decode_birth(raw: bytes) -> Birth:
    """The birth `raw` encodes; ValueError("birth") for anything else."""
    return decoded(Birth, raw, BIRTH_BYTES, "birth")


def encode_node_state(state: NodeState) -> bytes:
    """Canonical JSON of at most HOST_NODE_BYTES."""
    return encode(state.model_dump(mode="json"), HOST_NODE_BYTES, "node_state_too_large")


def decode_node_state(raw: bytes) -> NodeState:
    """The statement `raw` encodes; ValueError("node_state") for anything else."""
    return decoded(NodeState, raw, HOST_NODE_BYTES, "node_state")


def encode_node_reboot(ask: NodeReboot) -> bytes:
    """Canonical JSON of at most NODE_REBOOT_BYTES."""
    return encode(ask.model_dump(mode="json"), NODE_REBOOT_BYTES, "node_reboot_too_large")


def decode_node_reboot(raw: bytes) -> NodeReboot:
    """The ask `raw` encodes; ValueError("node_reboot") for anything else."""
    return decoded(NodeReboot, raw, NODE_REBOOT_BYTES, "node_reboot")


def encode_node_reboot_answer(answer: NodeRebootAnswer) -> bytes:
    """Canonical JSON of at most NODE_REBOOT_BYTES."""
    return encode(answer.model_dump(mode="json"), NODE_REBOOT_BYTES, "node_reboot_answer_too_large")


def decode_node_reboot_answer(raw: bytes) -> NodeRebootAnswer:
    """The answer `raw` encodes; ValueError("node_reboot_answer") for anything else."""
    return decoded(NodeRebootAnswer, raw, NODE_REBOOT_BYTES, "node_reboot_answer")


_LEFT_OUT_WHILE_NONE: Final = ("not_drawn", "presenting")   # FrameReport fields a newer Player adds


def encode_frame_reports(reports: FrameReports) -> bytes:
    """Canonical JSON of at most FRAME_REPORTS_BYTES; ValueError("frame_reports_too_large") past it.
    A report leaves out `not_drawn` and `presenting` while each is None, so a Central from before
    decision 0038 or 0039 (whose FrameReport is closed to unknown fields) still reads every drawn
    Frame that presents no photo (a Pi keeps its release until Install, so the two meet)."""
    body = reports.model_dump(mode="json")
    for frame in body["frames"]:
        for optional in _LEFT_OUT_WHILE_NONE:
            if frame[optional] is None:
                del frame[optional]
    return encode(body, FRAME_REPORTS_BYTES, "frame_reports_too_large")


def decode_frame_reports(raw: bytes) -> FrameReports:
    """The reports `raw` encodes; ValueError("frame_reports") for anything else."""
    return decoded(FrameReports, raw, FRAME_REPORTS_BYTES, "frame_reports")


__all__ = [
    "BIRTH_BYTES", "BIRTH_KEY", "FRAMES_KEY", "FRAMES_PER_PLAYER_MAX", "FRAME_REPORTS_BYTES", "HOST_FACTS_BYTES",
    "HOST_FACTS_KEY", "HOST_LINE", "HOST_METRICS_BYTES", "HOST_METRICS_EVERY", "HOST_METRICS_KEY",
    "HOST_METRICS_REPEAT_SECONDS",
    "HOST_NODE_BYTES", "HOST_NODE_KEY", "HOST_NODE_RECORD", "HOST_REBOOT_METHOD", "NODE_REBOOT_BYTES",
    "OUTPUT_ID_PATTERN", "PLAYER_COMPONENT", "PLAYER_LINE", "PLAYER_SCHEMA_MAJOR", "ROOM_LIGHTS_DRAWN_KEY", "Birth",
    "BootId", "FrameNotDrawn", "FrameReport", "FrameReports", "NodeReboot", "NodeRebootAnswer", "NodeState", "OutputId",
    "Presenting", "RequestId", "SetTime", "StartFailure", "StartStep", "decode_birth", "decode_frame_reports", "decode_node_reboot",
    "decode_node_reboot_answer", "decode_node_state", "encode_birth", "encode_frame_reports", "encode_node_reboot",
    "encode_node_reboot_answer", "encode_node_state",
]
