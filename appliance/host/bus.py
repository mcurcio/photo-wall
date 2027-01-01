"""The host component on its Node's bus.

HostCore declares the host store line: a circular record buffer and its state bucket, which holds
`birth`, `outbox` and keys of its own: `node` (contracts/node_state.py `NodeState`, the Node's own
statement: which Node, its release, this start of it and what is wrong with it; decision 0038), each
change of it also one HOST_NODE_RECORD, so a reader following a Reboot misses no boot; `facts` and `metrics` (contracts/node_host_facts.py `HostFactsState`,
contracts/node_observation.py `HostMetricsState`; put by `HostLine`, decision 0034) and, on a Pi
with a wired light meter, LIGHT_SENSOR_KEY (contracts/room_light.py `LightSensorReading`; put by
appliance/host/light_sensor.py `start_light_meter`) and, on a Pi with a camera, METER_KEY
(contracts/meter.py `MeterReading`, decision 0041; put by appliance/host/meter.py
`start_camera_meter`). Anyone reads them:
Central through its link, Home Assistant through the Pi's read-only door. The session connects
forever on its own thread and attaches at every connect, so after a bus restart (which starts empty)
the line, `birth` and `node` are back in the new epoch with no help from Central. HostCore never
waits on the bus: `start` returns at once.

The session serves the Node's one method, `reboot` (contracts/node_state.py HOST_REBOOT_METHOD,
decision 0038): Central asks it over the Node's fleet-pipe link, for a person or for an Install. It is
answered from `RebootAsks` (appliance/host/reboot.py) on the session's thread, and only once the answer
is on its way is HostCore's loop told to begin an accepted one (appliance/host/host_runner.py); an ask
that does not decode is answered as an error and reboots nothing.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from functools import partial
from typing import Final

from contracts.layers import NodeRebootOutcome
from contracts.meter import METER_BYTES, METER_KEY
from contracts.node_host_facts import HostFactsState, encode_host_facts_state
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_observation import (
    HostMetricsState,
    encode_host_metrics_state,
    metrics_state_key,
)
from contracts.node_state import (
    HOST_FACTS_BYTES,
    HOST_FACTS_KEY,
    HOST_LINE,
    HOST_METRICS_BYTES,
    HOST_METRICS_EVERY,
    HOST_METRICS_KEY,
    HOST_METRICS_REPEAT_SECONDS,
    HOST_NODE_BYTES,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    HOST_REBOOT_METHOD,
    NodeReboot,
    NodeRebootAnswer,
    NodeState,
    decode_node_reboot,
    encode_node_reboot_answer,
    encode_node_state,
)
from contracts.room_light import LIGHT_SENSOR_BYTES, LIGHT_SENSOR_KEY
from nodeapi.buffers import KeyTable, Slice, event_buffer, state_bucket
from nodeapi.envelope import MethodCall, MethodHandler
from nodeapi.node import NodeSession, Release

HOST_VERSION: Final = "1.0.0"                     # the host component's release version (birth)
HOST_SCHEMA_MAJOR: Final = 1                      # the major of the line's record and keys
# The host line's state table beside birth and outbox.
HOST_STATE: Final = KeyTable({HOST_NODE_KEY: HOST_NODE_BYTES,
                              LIGHT_SENSOR_KEY: LIGHT_SENSOR_BYTES, HOST_FACTS_KEY: HOST_FACTS_BYTES,
                              HOST_METRICS_KEY: HOST_METRICS_BYTES, METER_KEY: METER_BYTES})


def _host_slice() -> Slice:
    """The record buffer takes every byte of the host line the state bucket leaves."""
    state = state_bucket(HOST_LINE, HOST_STATE)
    records = event_buffer(HOST_LINE, "record", STORE_LINES[HOST_LINE].max_bytes - state.max_bytes)
    return Slice(HOST_LINE, (records, state))


HOST_SLICE: Final[Slice] = _host_slice()


def _reboot_method(reboot: Callable[[NodeReboot], NodeRebootOutcome], accepted: Callable[[], None]) -> MethodHandler:
    """`reboot`: decode the ask (ValueError, answered as an error, for one that does not decode),
    answer what `reboot` says of it and, when that is ACCEPTED, call `accepted()` once the answer is on
    its way (the next turn of the session's loop, after the reply was handed to the client)."""
    async def answer(call: MethodCall) -> bytes:
        outcome = reboot(decode_node_reboot(call.payload))
        if outcome is NodeRebootOutcome.ACCEPTED:
            asyncio.get_running_loop().call_soon(accepted)
        return encode_node_reboot_answer(NodeRebootAnswer(outcome=outcome))
    return answer


def host_session(node: NodeState, *, url: str = NODE_BUS_URL, reboot: Callable[[NodeReboot], NodeRebootOutcome],
                 accepted: Callable[[], None]) -> NodeSession:
    """The host component's session, not started: it declares the host line, writes birth
    (Release(HOST_VERSION, digest=node.version, schema_majors={"host": HOST_SCHEMA_MAJOR})) at every
    attach, holds `node`, and serves `reboot`, which answers what `reboot(ask)` says and then, for an
    accepted one, calls `accepted()`, both on the session's thread. Its start() returns at once and it
    connects forever, so HostCore never waits on the bus."""
    session = NodeSession(HOST_LINE, HOST_SLICE, Release(HOST_VERSION, node.version, {HOST_LINE: HOST_SCHEMA_MAJOR}),
                          url=url, methods={HOST_REBOOT_METHOD: _reboot_method(reboot, accepted)})
    session.state.put(HOST_NODE_KEY, encode_node_state(node))
    return session


class HostLine:
    """What HostCore puts on its line, through `put(key, value)` (the session's `state.put`, which keeps
    the newest value of each key and states it again in a new epoch) and `record(subject, value)` (one
    record). `node`: on a change, its record, then its key. `facts`: put when they differ from the last put. `metrics`: the first at once, then
    when `metrics_state_key` differs from the last put's and at least HOST_METRICS_EVERY seconds
    after it on this process's monotonic clock (a change inside that time is put once the time has
    passed), and HOST_METRICS_REPEAT_SECONDS after it whatever they read. Called from HostCore's loop alone."""

    def __init__(self, put: Callable[[str, bytes], None], record: Callable[[str, bytes], None], *,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self._put, self._record = put, record
        self._monotonic = monotonic
        self._node: NodeState | None = None
        self._facts: HostFactsState | None = None
        self._metrics: tuple | None = None     # (metrics_state_key, monotonic seconds) of the last put

    @classmethod
    def on(cls, session: NodeSession) -> HostLine:
        """The line of `session`."""
        return cls(session.state.put, partial(session.events.emit, schema_major=HOST_SCHEMA_MAJOR))

    def node(self, state: NodeState) -> None:
        if state != self._node:
            value = encode_node_state(state)
            self._record(HOST_NODE_RECORD, value)
            self._put(HOST_NODE_KEY, value)
            self._node = state

    def facts(self, facts: HostFactsState) -> None:
        if facts != self._facts:
            self._put(HOST_FACTS_KEY, encode_host_facts_state(facts))
            self._facts = facts

    def metrics(self, metrics: HostMetricsState) -> None:
        key, now = metrics_state_key(metrics), self._monotonic()
        if self._metrics is not None:
            last, at = self._metrics
            if now - at < (HOST_METRICS_REPEAT_SECONDS if key == last else HOST_METRICS_EVERY):
                return
        self._put(HOST_METRICS_KEY, encode_host_metrics_state(metrics))
        self._metrics = (key, now)
