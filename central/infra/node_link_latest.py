"""The newest value a Node's line stated under a state key: the one home of "newest value of (line
stream, key subject) per enrolled Player's device; a KV operation reads as removed; decode it or log it".
Its readers: a Pi's light reading its word missed (light_sensor_judge.py), what a Frame's Player said
about Central's error (central_errors_store.py), each Player's Frame reports (frame_report_store.py)
and what each Node, its Player, its ports and their Displays state (central/fleet/node_layers.py: every
enrolled Pi's device, a Player or not). Safe in read-only snapshots.

The values are never in PostgreSQL (decision 0042): each process that reads them watches every Node
itself (central/fleet/node_watches.py) into a `NodeStateMirror` and sets it with `read_from` where its
own work begins (the web process in central/app.py, the worker in media/worker.py); the enrolled
devices and their Players are read in the caller's transaction, so who counts is the database's. Work
that set none reads the process's default copy, which nothing watches into: a process with no hub
has heard no Node, and a test states values into it (`read_by_default`).
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from central.infra.node_players import ENROLLED_PLAYERS, NODE_S_PLAYER
from central.infra.node_state_mirror import NodeStateMirror
from nodeapi.buffers import state_prefix, state_stream

log = logging.getLogger(__name__)


StateKey = tuple[str, str]     # a line and a key of its state bucket


@dataclass(frozen=True, slots=True)
class LatestValue:
    """One device's newest record of a line's state key."""
    player_id: str | None   # None only when read for every enrolled device (`of_players=False`)
    device_id: str
    seq: int
    recorded_at: float   # Central's clock, epoch seconds
    removed: bool        # a KV operation: the Node removed the key
    data: bytes

    def decoded[T](self, decode: Callable[[bytes], T], what: str) -> T | None:
        """The value decoded by `decode`; None when removed, or when it does not decode (logged as
        `what`)."""
        if self.removed:
            return None
        try:
            return decode(self.data)
        except ValueError:
            log.warning("%s not decoded: player=%s seq=%s", what, self.player_id, self.seq)
            return None


_SOURCE: ContextVar[NodeStateMirror | None] = ContextVar("node_state_source", default=None)
_DEFAULT = [NodeStateMirror()]


def read_from(mirror: NodeStateMirror) -> Callable[[], None]:
    """Make `mirror` the source of what Nodes state for the current context and every task and thread it
    starts from now on; returns the undo. Each process sets its own where its work begins (the web
    process's lifespan and each request, the worker's tasks), so two sharing a process, as in a test,
    each read their own."""
    token = _SOURCE.set(mirror)
    return lambda: _SOURCE.reset(token)


def read_by_default(mirror: NodeStateMirror) -> Callable[[], None]:
    """Make `mirror` the copy read by work that set none, in every thread; returns the undo. For tests,
    which state values into it without a bus."""
    kept = _DEFAULT[0]
    _DEFAULT[0] = mirror
    return lambda: _DEFAULT.__setitem__(0, kept)


def _source() -> NodeStateMirror:
    return _SOURCE.get() or _DEFAULT[0]


def latest_by_key_in(conn: Any, keys: Collection[StateKey], *, device_id: str | None = None,
                     of_players: bool = True) -> dict[StateKey, tuple[LatestValue, ...]]:
    """(line, key) -> the newest record of that line's state key for every enrolled (not retired) Player's
    device, or only `device_id`'s, for each of `keys`, ordered by device: one statement in the caller's
    transaction reads who is enrolled, the values come from the context's copy. With
    `of_players=False`, for every enrolled (not retired) device, its Player's id when it has one."""
    mirror = _source()
    devices = conn.execute(
        (f"SELECT p.id AS player_id, p.device_id FROM {ENROLLED_PLAYERS}"  # noqa: S608   (an ON condition follows)
         " AND (%(device)s::text IS NULL OR p.device_id = %(device)s)" if of_players else
         "SELECT p.id AS player_id, d.device_id FROM devices d " + NODE_S_PLAYER.format(table="d")
         + " WHERE d.retired_at IS NULL AND (%(device)s::text IS NULL OR d.device_id = %(device)s)")
        + " ORDER BY 2", {"device": device_id}).fetchall()
    found: dict[StateKey, tuple[LatestValue, ...]] = {}
    for line, key in keys:
        stream, subject = state_stream(line), state_prefix(line) + key
        values = []
        for row in devices:
            stated = mirror.newest(row["device_id"], stream, subject)
            if stated is not None:
                values.append(LatestValue(player_id=row["player_id"], device_id=row["device_id"], seq=stated.seq,
                                          recorded_at=stated.recorded_at, removed=stated.removed, data=stated.data))
        found[line, key] = tuple(values)
    return found


def latest_values_in(conn: Any, line: str, key: str, *, device_id: str | None = None,
                     of_players: bool = True) -> tuple[LatestValue, ...]:
    """`latest_by_key_in` for one key."""
    return latest_by_key_in(conn, ((line, key),), device_id=device_id, of_players=of_players)[line, key]


def stated_values[T](values: Iterable[LatestValue], decode: Callable[[bytes], T], what: str) -> dict[str, tuple[float, T]]:
    """device id -> (when Central recorded it, the value) of one key's newest values: one that was
    removed, or that does not decode (logged), is absent."""
    found = {}
    for latest in values:
        value = latest.decoded(decode, what)
        if value is not None:
            found[latest.device_id] = (latest.recorded_at, value)
    return found


__all__ = ["LatestValue", "StateKey", "latest_by_key_in", "latest_values_in", "read_by_default", "read_from",
           "stated_values"]
