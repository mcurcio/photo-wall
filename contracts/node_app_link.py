"""The broker's probe socket on a Pi.

The probe channel (below) is the Player's one exchange with the broker: progress probes and the
what the Player says of itself. Central reads none of it (decision 0034, S4c).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from contracts.layers import PlayerReason
from contracts.node_protocol import digest
from contracts.strict_json import loads_object

MAX_NODE_LINK_BYTES = 8192
# The broker's probe socket, the one home of its path: the broker binds it, and the Player's unit
# sees its directory at PLAYER_PROBE_SOCKET's (appliance/apps/process_linux.py binds one onto the
# other), where the Player connects.
PROBE_SOCKET: Final = "/run/photo-wall-app-proof/app-link.sock"
PLAYER_PROBE_SOCKET: Final = "/run/photo-wall-client/app-link.sock"


def _json(value: dict) -> bytes:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > MAX_NODE_LINK_BYTES:
        raise ValueError("node_link_too_large")
    return raw


NODE_APP_LINK_RESULTS = ("accepted", "recorded", "refused")


def encode_node_app_link_result(status: str) -> bytes:
    """The broker's last packet of an app-link exchange.

    `accepted`: the broker holds the proof locally (Central delivery is its
    own concern); `recorded`: Central recorded it; `refused`: no proof.
    """
    if not isinstance(status, str) or status not in NODE_APP_LINK_RESULTS:
        raise ValueError("app_link_result_invalid")
    return _json({"schema": 2, "kind": "result", "status": status})


def parse_node_app_link_result(raw: bytes) -> str:
    value = loads_object(raw, max_bytes=MAX_NODE_LINK_BYTES)
    if (value is None or set(value) != {"schema", "kind", "status"}
            or type(value["schema"]) is not int or value["schema"] != 2 or value["kind"] != "result"
            or not isinstance(value["status"], str) or value["status"] not in NODE_APP_LINK_RESULTS):
        raise ValueError("app_link_result_invalid")
    return value["status"]


# Progress-probe channel. The Player opens it on the broker's probe socket and speaks
# first (`probe_open`); the broker then sends `probe`, and the Player answers each probe it got to on its control queue (`probe_answer`).
# Once per channel the Player also reports its GL renderer (`renderer`). It also states,
# on change and at each channel open, whether it can draw at all and why it draws nothing on a
# Frame something is wanted on (`frames_not_drawn`). The broker states both. Every packet is {"schema": 2, "kind": ...} and
# carries no other authority.

MAX_RENDERER = 128  # GL_RENDERER is a short driver name ("V3D 7.1.10.2", "llvmpipe (LLVM 19.1.7, 128 bits)")
MAX_FRAMES_BLACK: Final = 16
_OUTPUT_NAME = re.compile(r"[!-~]{1,64}")   # printable ASCII, no spaces


class FrameBlackCause(StrEnum):
    """The words a Frame-black code was named by before the Player stated `PlayerReason`
    (contracts/layers.py); no packet carries them."""

    NO_PLAN = "no_plan"
    NO_TIME = "no_time"
    NO_PHOTO = "no_photo"
    CANNOT_DRAW = "cannot_draw"
    NOT_STARTED = "not_started"
    NO_CONTENT = "no_content"
    NO_RENDERER = "no_renderer"     # the Player's renderer could not be made: it draws nothing


@dataclass(frozen=True, slots=True)
class NodeProbeV2:
    nonce: str

    def __post_init__(self) -> None:
        try:
            digest(self.nonce)
        except ValueError as exc:
            raise ValueError("probe_channel_message") from exc


@dataclass(frozen=True, slots=True)
class NodeRendererV2:
    """The Player's GL renderer string (`GL_RENDERER` of its own GL context)."""

    renderer: str

    def __post_init__(self) -> None:
        if (not isinstance(self.renderer, str) or not 0 < len(self.renderer) <= MAX_RENDERER
                or not self.renderer.isprintable()):
            raise ValueError("probe_channel_message")


@dataclass(frozen=True, slots=True)
class FrameNotDrawnV1:
    """One HDMI port the Player draws nothing on, why, and for how long already: a duration, so no clock
    crosses the channel."""

    output_id: str
    reason: PlayerReason
    for_ms: int

    def __post_init__(self) -> None:
        if (not isinstance(self.output_id, str) or not _OUTPUT_NAME.fullmatch(self.output_id)
                or not isinstance(self.reason, PlayerReason) or type(self.for_ms) is not int or self.for_ms < 0):
            raise ValueError("probe_channel_message")


@dataclass(frozen=True, slots=True)
class NodeFramesNotDrawnV1:
    """The Player's whole statement of what it does not draw. `can_draw`: it has a renderer; false at
    once, with no window. `frames`: the ports on which nothing has been drawn for the allowed time
    (contracts/node_faults.py FIRST_PHOTO_WINDOW_MS): unique, sorted, at most MAX_FRAMES_BLACK."""

    can_draw: bool
    frames: tuple[FrameNotDrawnV1, ...]

    def __post_init__(self) -> None:
        if (type(self.can_draw) is not bool
                or not isinstance(self.frames, tuple) or len(self.frames) > MAX_FRAMES_BLACK
                or not all(isinstance(frame, FrameNotDrawnV1) for frame in self.frames)):
            raise ValueError("probe_channel_message")
        outputs = [frame.output_id for frame in self.frames]
        if outputs != sorted(set(outputs)):
            raise ValueError("probe_channel_message")


class NodeFramesNotDrawnMalformed(ValueError):
    """A `frames_not_drawn` packet that does not parse. Its own type because a bad report is not a bad
    channel: the broker drops the report and keeps probing."""


def _probe_packet(raw: bytes, *, kind: str, fields: frozenset[str]) -> dict:
    value = loads_object(raw, max_bytes=MAX_NODE_LINK_BYTES)
    if (value is None or set(value) != {"schema", "kind", *fields}
            or type(value["schema"]) is not int or value["schema"] != 2 or value["kind"] != kind):
        raise ValueError("probe_channel_message")
    return value


def encode_node_probe_open() -> bytes:
    return _json({"schema": 2, "kind": "probe_open"})


def parse_node_probe_open(raw: bytes) -> None:
    _probe_packet(raw, kind="probe_open", fields=frozenset())


def encode_node_probe(nonce: str) -> bytes:
    return _json({"schema": 2, "kind": "probe", "nonce": NodeProbeV2(nonce).nonce})


def encode_node_probe_answer(nonce: str) -> bytes:
    return _json({"schema": 2, "kind": "probe_answer", "nonce": NodeProbeV2(nonce).nonce})


def parse_node_probe_answer(raw: bytes) -> str:
    return NodeProbeV2(_probe_packet(raw, kind="probe_answer", fields=frozenset({"nonce"}))["nonce"]).nonce


def encode_node_renderer(renderer: str) -> bytes:
    return _json({"schema": 2, "kind": "renderer", "renderer": NodeRendererV2(renderer).renderer})


def encode_node_frames_not_drawn(report: NodeFramesNotDrawnV1) -> bytes:
    return _json({"schema": 2, "kind": "frames_not_drawn", "can_draw": report.can_draw,
                  "frames": [{"output": frame.output_id, "reason": frame.reason.value, "for_ms": frame.for_ms}
                             for frame in report.frames]})


def _parse_frames_not_drawn(raw: bytes) -> NodeFramesNotDrawnV1:
    try:
        value = _probe_packet(raw, kind="frames_not_drawn", fields=frozenset({"can_draw", "frames"}))
        if not isinstance(value["frames"], list):
            raise ValueError("probe_channel_message")
        frames = []
        for entry in value["frames"]:
            if not isinstance(entry, dict) or set(entry) != {"output", "reason", "for_ms"}:
                raise ValueError("probe_channel_message")
            frames.append(FrameNotDrawnV1(entry["output"], PlayerReason(entry["reason"]), entry["for_ms"]))
        return NodeFramesNotDrawnV1(value["can_draw"], tuple(frames))
    except ValueError as error:     # PlayerReason's own too: an unknown reason
        raise NodeFramesNotDrawnMalformed("probe_channel_message") from error


def parse_node_probe_reply(raw: bytes) -> NodeProbeV2 | NodeRendererV2 | NodeFramesNotDrawnV1:
    """A Player → broker packet on an open probe channel: an answer, the renderer or what
    it does not draw (a malformed report raises `NodeFramesNotDrawnMalformed`)."""
    value = loads_object(raw, max_bytes=MAX_NODE_LINK_BYTES)
    kind = value.get("kind") if value is not None else None
    if kind == "renderer":
        return NodeRendererV2(_probe_packet(raw, kind="renderer", fields=frozenset({"renderer"}))["renderer"])
    if kind == "frames_not_drawn":
        return _parse_frames_not_drawn(raw)
    return NodeProbeV2(parse_node_probe_answer(raw))


def parse_node_probe_channel_message(raw: bytes) -> NodeProbeV2:
    """A broker → Player packet on an open probe channel: a probe, the only one."""
    return NodeProbeV2(_probe_packet(raw, kind="probe", fields=frozenset({"nonce"}))["nonce"])
