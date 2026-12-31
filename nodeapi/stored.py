"""One reading of what a Node's bus holds, for a program that only looks (decision 0055: the Pi's own
page). It connects as the bus's `reader` (contracts/node_link.py NODE_READER_USER), whose one permission
is to ask for one stored message at a time, so the server, not this module, refuses it every write,
method and JetStream change. It declares nothing and makes no consumer: a reading takes none of the bus's
fixed room.

A reading is not one instant: each message is read on its own, so a change made meanwhile may be seen in
a record and not yet in the state it goes with. A key nobody has written since the bus started is absent.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

import nats
import nats.errors
from nats.js.errors import APIError, NotFoundError

from contracts.node_link import NODE_BUS_URL, NODE_DOOR_API_PREFIX, NODE_READER_USER
from nodeapi.buffers import (
    KV_OPERATION_HEADER,
    desired_prefix,
    desired_stream,
    record_stream,
    state_prefix,
    state_stream,
)

if TYPE_CHECKING:
    from nats.js.api import RawStreamMsg
    from nats.js.client import JetStreamContext

log = logging.getLogger(__name__)

HISTORY_SPAN: Final = 128      # how far back from a subject's newest record its history is read, in the stream


class BusAway(Exception):
    """The bus did not answer in time: nothing was read."""


@dataclass(frozen=True, slots=True)
class Address:
    """Where a value or a record is kept: its stream and its subject there."""
    stream: str
    subject: str


def state_address(line: str, key: str) -> Address:
    return Address(state_stream(line), state_prefix(line) + key)


def desired_address(line: str, key: str) -> Address:
    return Address(desired_stream(line), desired_prefix(line) + key)


def record_address(line: str, record: str) -> Address:
    """`record`: the subject under the line, "record.node"."""
    return Address(record_stream(line), f"{line}.{record}")


@dataclass(frozen=True, slots=True)
class Stored:
    data: bytes
    at: float                  # when the bus stored it, on the Node's clock (seconds since the epoch)


@dataclass(frozen=True, slots=True)
class History:
    """A subject's records, oldest first. `whole`: they go back to the oldest the stream keeps; else the
    reading stopped HISTORY_SPAN messages before the newest. A stream full enough to have dropped a
    record is many times that long, so its busy subject is never whole."""
    records: tuple[Stored, ...] = ()
    whole: bool = True


@dataclass(frozen=True, slots=True)
class StoredRead:
    """`latest`: each address that holds a value. `history`: each address asked for."""
    latest: Mapping[Address, Stored]
    history: Mapping[Address, History]


async def read_stored(latest: Iterable[Address], history: Iterable[Address] = (), *, url: str = NODE_BUS_URL,
                      timeout: float) -> StoredRead:
    """Read once, in at most `timeout` seconds. BusAway when the bus is down, restarting or too slow; a
    stream or a key that is not there is only absent from the answer."""
    try:
        async with asyncio.timeout(timeout):
            client = await nats.connect(
                servers=[url], user=NODE_READER_USER, password=NODE_READER_USER, allow_reconnect=False,
                connect_timeout=timeout, error_cb=_quiet)
            try:
                stream = client.jetstream(prefix=NODE_DOOR_API_PREFIX, timeout=timeout)
                values = {address: await _get(stream, address) for address in latest}
                records = {address: await _records(stream, address) for address in history}
            finally:
                with contextlib.suppress(Exception):
                    await client.close()
    except (OSError, nats.errors.Error, APIError, TimeoutError) as error:
        log.info("the bus was not read: %r", error)
        raise BusAway from error
    return StoredRead({address: _stored(value) for address, value in values.items() if value is not None}, records)


async def _get(stream: JetStreamContext, address: Address) -> RawStreamMsg | None:
    try:
        message = await stream.get_last_msg(address.stream, address.subject)
    except NotFoundError:
        return None
    return None if KV_OPERATION_HEADER in (message.headers or {}) else message


async def _records(stream: JetStreamContext, address: Address) -> History:
    newest = await _get(stream, address)
    if newest is None or newest.seq is None:
        return History()
    found: list[Stored] = []
    begin = newest.seq - HISTORY_SPAN + 1
    oldest = message = await _next(stream, address, 1)      # a stream's first number is its epoch's, never 1
    if message is not None and message.seq < begin:
        message = await _next(stream, address, begin)
    while message is not None and message.seq < newest.seq:
        found.append(_stored(message))
        message = await _next(stream, address, message.seq + 1)
    return History((*found, _stored(newest)), whole=oldest is None or oldest.seq >= begin)


async def _next(stream: JetStreamContext, address: Address, sequence: int) -> RawStreamMsg | None:
    """The first record of the subject from `sequence` on; None: there is none, or the stream was emptied
    under the reading."""
    try:
        return await stream.get_msg(address.stream, seq=sequence, subject=address.subject, next=True)
    except NotFoundError:
        return None


def _stored(message: RawStreamMsg) -> Stored:
    at = message.time or datetime.fromtimestamp(0, UTC)
    return Stored(message.data or b"", at.timestamp())


async def _quiet(error: Exception) -> None:
    log.debug("read_stored: %r", error)


__all__ = ["HISTORY_SPAN", "Address", "BusAway", "History", "Stored", "StoredRead", "desired_address", "read_stored",
           "record_address", "state_address"]
