"""A Node, read through its read-only door (contract.py NODE_DOOR_PORT): one connection per read, no
credentials, one STREAM.MSG.GET per key, all asked for together, no consumers. No Home Assistant import.

A read first checks it reached the Node it meant: the door's INFO names the bus's server name, which must
be `bus_server_name(serial)`; an address that moved reads "pi_unreachable", never another Node's values.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import nats
from nats.errors import Error as NatsError
from nats.js import JetStreamContext
from nats.js.errors import NotFoundError

from .const import PI_TIMEOUT
from .contract import (
    APPS_STATE_PREFIX,
    APPS_STATE_STREAM,
    BIRTH_KEY,
    DISPLAY_STATE_KEYS,
    DISPLAY_STATE_PREFIX,
    DISPLAY_STATE_STREAM,
    FRAMES_KEY,
    HOST_NODE_KEY,
    HOST_STATE_PREFIX,
    HOST_STATE_STREAM,
    KV_OPERATION_HEADER,
    LIGHT_SENSOR_KEY,
    NODE_DOOR_API_PREFIX,
    NODE_DOOR_PORT,
    PLAYER_COMPONENT,
    PLAYER_SCHEMA_MAJOR,
    PLAYER_STATE_KEY,
    PLAYER_STATE_PREFIX,
    PLAYER_STATE_STREAM,
    PORT_STATE_KEYS,
    Birth,
    DisplayState,
    FrameReport,
    LightSensorReading,
    NodeState,
    PlayerState,
    PortState,
    bus_server_name,
    decode_birth,
    decode_display_state,
    decode_frame_reports,
    decode_light_sensor,
    decode_node_state,
    decode_player_state,
    decode_port_state,
)

_LOGGER = logging.getLogger(__name__)
_FAILURES = (NatsError, OSError, asyncio.TimeoutError)

# pi_unreachable: the sensors of its layers read Can't tell, its other entities are unavailable;
# not_yet_written: a fresh bus epoch whose writer has not refilled it, or a Node that does not state it;
# unreadable: a value the contract refuses, or a Player line of another schema major (a repair issue).
ReadError = Literal["pi_unreachable", "not_yet_written", "unreadable"]
READ_ERRORS: frozenset[str] = frozenset({"pi_unreachable", "not_yet_written", "unreadable"})


@dataclass(frozen=True)
class PortReading:
    """What a Node states of one HDMI port and of the Display on it."""
    port: PortState | ReadError
    display: DisplayState | ReadError


@dataclass(frozen=True)
class PiReading:
    """One read of a Node: its statement of itself (its release, its boot, its health), the Player's
    statement of itself (written by the program that starts it), its light meter (None: none wired),
    its Player's birth, the Frames its Player reports, and its HDMI ports by output id (one with
    neither statement written is absent)."""
    node: NodeState | ReadError
    player: PlayerState | ReadError
    light_meter: LightSensorReading | None | ReadError
    player_birth: Birth | ReadError
    frames: tuple[FrameReport, ...] | ReadError
    ports: Mapping[str, PortReading]


@dataclass(frozen=True)
class _Key:
    """One key a read asks for: its bucket's stream, its subject there and its decoder."""
    stream: str
    subject: str
    decode: Callable[[bytes], Any]


_NODE = _Key(HOST_STATE_STREAM, HOST_STATE_PREFIX + HOST_NODE_KEY, decode_node_state)
_PLAYER = _Key(APPS_STATE_STREAM, APPS_STATE_PREFIX + PLAYER_STATE_KEY, decode_player_state)
_LIGHT_METER = _Key(HOST_STATE_STREAM, HOST_STATE_PREFIX + LIGHT_SENSOR_KEY, decode_light_sensor)
_PLAYER_BIRTH = _Key(PLAYER_STATE_STREAM, PLAYER_STATE_PREFIX + BIRTH_KEY, decode_birth)
_FRAMES = _Key(PLAYER_STATE_STREAM, PLAYER_STATE_PREFIX + FRAMES_KEY, decode_frame_reports)
_PORTS = {output_id: _Key(DISPLAY_STATE_STREAM, DISPLAY_STATE_PREFIX + key, decode_port_state)
          for output_id, key in PORT_STATE_KEYS.items()}
_DISPLAYS = {output_id: _Key(DISPLAY_STATE_STREAM, DISPLAY_STATE_PREFIX + key, decode_display_state)
             for output_id, key in DISPLAY_STATE_KEYS.items()}
_KEYS = (_NODE, _PLAYER, _LIGHT_METER, _PLAYER_BIRTH, _FRAMES, *_PORTS.values(), *_DISPLAYS.values())


async def _quiet(error: Exception) -> None:
    _LOGGER.debug("a Node's door: %r", error)


async def _get(jetstream: JetStreamContext, key: _Key) -> Any:
    """The decoded value of `key`'s last message, "not_yet_written" or "unreadable"."""
    try:
        message = await jetstream.get_last_msg(key.stream, key.subject)
    except NotFoundError:
        return "not_yet_written"
    if (message.headers or {}).get(KV_OPERATION_HEADER):
        return "not_yet_written"
    try:
        return key.decode(message.data or b"")
    except ValueError:
        return "unreadable"


async def _together(jetstream: JetStreamContext) -> dict[_Key, Any]:
    """Every key's value, asked for at once and answered within one PI_TIMEOUT; the first failure is
    raised once every ask has ended."""
    async with asyncio.timeout(PI_TIMEOUT):
        values = await asyncio.gather(*(_get(jetstream, key) for key in _KEYS), return_exceptions=True)
    for value in values:
        if isinstance(value, BaseException):
            raise value
    return dict(zip(_KEYS, values, strict=True))


async def read_pi(serial: str, address: str, *,
                  port: int = NODE_DOOR_PORT) -> PiReading | Literal["pi_unreachable"]:
    """Read the Node `serial` at `address` (`port`: the door's; tests run several on one machine)."""
    host = f"[{address}]" if ":" in address else address
    try:
        async with asyncio.timeout(2 * PI_TIMEOUT):   # one try, never nats-py's retry loop
            client = await nats.connect(f"ws://{host}:{port}", connect_timeout=PI_TIMEOUT, allow_reconnect=False,
                                        max_reconnect_attempts=1, reconnect_time_wait=0, error_cb=_quiet,
                                        name="galleria")
    except (*_FAILURES, ValueError) as error:
        _LOGGER.debug("Node %s at %s: %r", serial, address, error)
        return "pi_unreachable"
    try:
        # nats-py keeps the server's INFO only privately; its server_name is the one check that the
        # address still is this Node.
        if client._server_info.get("server_name") != bus_server_name(serial):
            return "pi_unreachable"
        # The door's one request is imported into the reader's own account under its own API prefix.
        jetstream = client.jetstream(prefix=NODE_DOOR_API_PREFIX, timeout=PI_TIMEOUT)
        values = await _together(jetstream)
    except _FAILURES as error:
        _LOGGER.debug("Node %s at %s: %r", serial, address, error)
        return "pi_unreachable"
    finally:
        try:
            await client.close()
        except _FAILURES:
            pass
    birth = values[_PLAYER_BIRTH]
    if not isinstance(birth, str) and birth["schema_majors"].get(PLAYER_COMPONENT) != PLAYER_SCHEMA_MAJOR:
        birth = "unreadable"
    reports, meter = values[_FRAMES], values[_LIGHT_METER]
    ports = {output_id: PortReading(port=values[_PORTS[output_id]], display=values[_DISPLAYS[output_id]])
             for output_id in _PORTS}
    return PiReading(
        node=values[_NODE],
        player=values[_PLAYER],
        light_meter=None if meter == "not_yet_written" else meter,   # a Node with no meter writes no key
        player_birth=birth,
        # no birth of this major: its line's keys are not this contract's to read
        frames=birth if isinstance(birth, str) else reports if isinstance(reports, str) else tuple(reports["frames"]),
        ports={output_id: reading for output_id, reading in ports.items()
               if (reading.port, reading.display) != ("not_yet_written", "not_yet_written")},
    )
