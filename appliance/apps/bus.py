"""The app broker on its Node's bus (decision 0038; contracts/node_player.py).

The broker declares the `apps` store line (contracts.node_link.STORE_LINES: fleet pipe): a circular
record buffer and its state bucket, which holds `birth`, `outbox` and PLAYER_STATE_KEY, the Player's
statement (appliance/apps/player_state.py judges it). Each change is also one record, so a reader
following a Restart misses no step.

The session serves the broker's one method, `restart` (PLAYER_RESTART_METHOD): Central asks it over
the Node's fleet-pipe link when a person presses Restart. The method answers from `RestartAsks`
alone, on the session's thread, and stops or starts nothing: the broker's loop takes the accepted
ask (appliance/apps/broker_runner.py). An ask that does not decode is answered as an error and
restarts nothing.

The session connects forever on its own thread and attaches at every connect, so after a bus restart
(which starts empty) the line, `birth` and the Player's statement are back with no help from
Central. The broker never waits on the bus: `BusPlayerLine.state` only hands the statement to the
session's queue.

The slice is built at import, so a key table that does not fit the line fails here, on every build.
"""
from __future__ import annotations

from typing import Final

from appliance.apps.restart import RestartAsks
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_player import (
    APPS_COMPONENT,
    APPS_LINE,
    APPS_SCHEMA_MAJOR,
    PLAYER_RESTART_METHOD,
    PLAYER_STATE_BYTES,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    PlayerRestartAnswer,
    PlayerState,
    decode_player_restart,
    encode_player_restart_answer,
    encode_player_state,
)
from nodeapi.buffers import KeyTable, Slice, event_buffer, state_bucket
from nodeapi.envelope import MethodCall, MethodHandler
from nodeapi.node import NodeSession, Release

APPS_VERSION: Final = "2.0.0"                     # the broker component's release version (birth)
APPS_STATE: Final = KeyTable({PLAYER_STATE_KEY: PLAYER_STATE_BYTES})


def _apps_slice() -> Slice:
    """The record buffer takes every byte of the apps line the state bucket leaves."""
    state = state_bucket(APPS_LINE, APPS_STATE)
    records = event_buffer(APPS_LINE, "record", STORE_LINES[APPS_LINE].max_bytes - state.max_bytes)
    return Slice(APPS_LINE, (records, state))


APPS_SLICE: Final[Slice] = _apps_slice()


def _restart_method(asks: RestartAsks) -> MethodHandler:
    """`restart`: decode the ask (ValueError, answered as an error, for one that does not decode)
    and answer what `asks` says of it. Nothing is stopped or started here."""
    async def answer(call: MethodCall) -> bytes:
        return encode_player_restart_answer(PlayerRestartAnswer(outcome=asks.ask(decode_player_restart(call.payload))))
    return answer


def apps_session(release_digest: str, asks: RestartAsks, *, url: str = NODE_BUS_URL) -> NodeSession:
    """The broker's session, not started: it declares the apps line with APPS_SLICE, writes birth
    (Release(APPS_VERSION, digest=release_digest, schema_majors={"apps": APPS_SCHEMA_MAJOR})) at
    every attach and serves `restart` from `asks`. Its start() returns at once and it connects
    forever, so the broker never waits on the bus."""
    return NodeSession(APPS_COMPONENT, APPS_SLICE,
                       Release(APPS_VERSION, release_digest, {APPS_LINE: APPS_SCHEMA_MAJOR}), url=url,
                       methods={PLAYER_RESTART_METHOD: _restart_method(asks)})


class BusPlayerLine:
    """Where the broker states the Player: each change as one record (PLAYER_STATE_RECORD) and as
    the line's PLAYER_STATE_KEY, which the session re-puts at every attach."""

    def __init__(self, session: NodeSession) -> None:
        self._session = session
        self._stated: PlayerState | None = None

    def state(self, stated: PlayerState) -> None:
        """Record, then key; nothing when `stated` equals the last one. Never blocks."""
        if stated == self._stated:
            return
        value = encode_player_state(stated)
        self._session.events.emit(PLAYER_STATE_RECORD, value, schema_major=APPS_SCHEMA_MAJOR)
        self._session.state.put(PLAYER_STATE_KEY, value)
        self._stated = stated


__all__ = ["APPS_SLICE", "APPS_STATE", "APPS_VERSION", "BusPlayerLine", "apps_session"]
