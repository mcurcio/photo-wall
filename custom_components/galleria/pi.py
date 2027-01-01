"""A Node, read through its read-only door (contract.py NODE_DOOR_PORT): one connection per read, no
credentials, one STREAM.MSG.GET per key, all asked for together, no consumers. No Home Assistant import.

A read first checks it reached the Node it meant: the door's INFO names the bus's server name, which must
be `bus_server_name(serial)`; an address that moved reads "pi_unreachable", never another Node's values.

What Galleria says back is one thing only: what a display's switch did (`say_switch`), at the same door, as the
user that may call that one method of the Node and read nothing.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

import nats
from nats.aio.client import Client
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
    NODE_SWITCH_SUBJECT,
    NODE_SWITCH_USER,
    PLAYER_COMPONENT,
    PLAYER_SCHEMA_MAJOR,
    PLAYER_STATE_KEY,
    PLAYER_STATE_PREFIX,
    PLAYER_STATE_STREAM,
    PORT_STATE_KEYS,
    POWER_SWITCH_KEY,
    Birth,
    DisplayState,
    FrameReport,
    LightSensorReading,
    NodeState,
    PlayerState,
    PortState,
    PowerSwitches,
    SwitchSaid,
    bus_server_name,
    decode_birth,
    decode_display_state,
    decode_frame_reports,
    decode_light_sensor,
    decode_node_state,
    decode_player_state,
    decode_port_state,
    decode_power_switches,
    encode_switch_said,
)

_LOGGER = logging.getLogger(__name__)
_FAILURES = (NatsError, OSError, asyncio.TimeoutError)
_SERVICE_ERROR_HEADER = "Nats-Service-Error"   # nats.micro's error reply (the Node did not take it)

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
    neither statement written is absent), and what it asks of its displays' switches ("not_yet_written":
    its release asks nothing of anyone)."""
    node: NodeState | ReadError
    player: PlayerState | ReadError
    light_meter: LightSensorReading | None | ReadError
    player_birth: Birth | ReadError
    frames: tuple[FrameReport, ...] | ReadError
    ports: Mapping[str, PortReading]
    switches: PowerSwitches | ReadError = "not_yet_written"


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
_SWITCHES = _Key(DISPLAY_STATE_STREAM, DISPLAY_STATE_PREFIX + POWER_SWITCH_KEY, decode_power_switches)
_KEYS = (_NODE, _PLAYER, _LIGHT_METER, _PLAYER_BIRTH, _FRAMES, _SWITCHES, *_PORTS.values(), *_DISPLAYS.values())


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


@asynccontextmanager
async def _at_the_door(serial: str, address: str, port: int, **user: str) -> AsyncIterator[Client]:
    """One connection to the door of the Node `serial`, closed after; OSError when the address is no longer that
    Node's, one of _FAILURES or ValueError when it does not answer."""
    host = f"[{address}]" if ":" in address else address
    async with asyncio.timeout(2 * PI_TIMEOUT):   # one try, never nats-py's retry loop
        client = await nats.connect(f"ws://{host}:{port}", connect_timeout=PI_TIMEOUT, allow_reconnect=False,
                                    max_reconnect_attempts=1, reconnect_time_wait=0, error_cb=_quiet,
                                    name="galleria", **user)
    try:
        # nats-py keeps the server's INFO only privately; its server_name is the one check that the
        # address still is this Node.
        if client._server_info.get("server_name") != bus_server_name(serial):
            raise OSError("another Node answers at this address")
        yield client
    finally:
        try:
            await client.close()
        except _FAILURES:
            pass


async def say_switch(serial: str, address: str, said: SwitchSaid, *, port: int = NODE_DOOR_PORT) -> bool:
    """Tell the Node what a display's switch did; whether it took it. ValueError for a word the contract refuses."""
    payload = encode_switch_said(said)
    try:
        async with _at_the_door(serial, address, port, user=NODE_SWITCH_USER, password=NODE_SWITCH_USER) as client:
            reply = await client.request(NODE_SWITCH_SUBJECT, payload, timeout=PI_TIMEOUT)
    except (*_FAILURES, ValueError) as error:
        _LOGGER.debug("Node %s at %s, told of a switch: %r", serial, address, error)
        return False
    return _SERVICE_ERROR_HEADER not in (reply.headers or {})


async def read_pi(serial: str, address: str, *,
                  port: int = NODE_DOOR_PORT) -> PiReading | Literal["pi_unreachable"]:
    """Read the Node `serial` at `address` (`port`: the door's; tests run several on one machine)."""
    try:
        async with _at_the_door(serial, address, port) as client:
            # The door's one request is imported into the reader's own account under its own API prefix.
            values = await _together(client.jetstream(prefix=NODE_DOOR_API_PREFIX, timeout=PI_TIMEOUT))
    except (*_FAILURES, ValueError) as error:
        _LOGGER.debug("Node %s at %s: %r", serial, address, error)
        return "pi_unreachable"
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
        switches=values[_SWITCHES],
    )
