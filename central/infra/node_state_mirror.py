"""What each Node states of itself, kept in memory by each process that reads it (decision 0042): the newest
value of every key of every state stream of every enrolled Node, as `nodeapi.hub.NodeWatch` reads it
from the Node's own bus. Nothing here is written to PostgreSQL; the Node is the truth and this is a copy
that a restart builds again by reading the Node.

`NodeStateMirror` is the one store: `sink(serial)` is the watch's `StateSink` for one Node, `newest` the
read `central/infra/node_link_latest.py` serves its readers from. One value per (stream, subject),
replaced only by a higher sequence in the same epoch; a stream's new epoch (the Node's bus started
anew) drops every value of its earlier one, and a stream the bus no longer holds drops its values
(decision 0038); a KV operation (a removed key) is kept as removed. Its time is the wall clock when the
value arrived: readers compare it with the database's times (a Restart's ask, a reading's facts), which
are one wall clock as deployed; never a test's manual clock.

Each value that arrived is handed to every `heard` callback (device id, stream, the reads), after it is
stored, and a stream whose values were dropped (a new epoch, or gone from the bus) is handed over with
no reads: the web process wakes its scheduler and Home from them, by the same rules the worker's
`StatementWakes` and `PresentingWakes` notify by, so a Frame's word never waits for the worker's
NOTIFY to race this copy. Writes come from the event loop and reads from worker threads, so every
access holds one lock.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from central.content_catalog.catalog import device_id_for_serial
from contracts.time import Clock, SystemClock
from nodeapi.buffers import KV_OPERATION_HEADER
from nodeapi.hub import StateSink
from nodeapi.pull import Read

Heard = Callable[[str, str, Sequence[Read]], None]   # (device id, stream, the reads just stored; none: dropped)


@dataclass(frozen=True, slots=True)
class Stated:
    """One key's newest value as the mirror holds it."""
    seq: int
    recorded_at: float   # Central's clock, epoch seconds, when it arrived
    removed: bool        # a KV operation: the Node removed the key
    data: bytes


@dataclass(slots=True)
class _Stream:
    epoch: str
    values: dict[str, Stated]


class NodeStateMirror:
    """Every enrolled Node's newest state values, by device id, stream and subject."""

    def __init__(self, *, clock: Clock | None = None, heard: Sequence[Heard] = ()) -> None:
        self._clock = clock or SystemClock()
        self._heard = tuple(heard)
        self._lock = threading.Lock()
        self._nodes: dict[str, dict[str, _Stream]] = {}

    def sink(self, serial: str) -> StateSink:
        """The watch's sink for the Node of `serial`."""
        device_id = device_id_for_serial(serial)
        if device_id is None:
            raise ValueError("node_state_serial")
        return self.device(device_id)

    def device(self, device_id: str) -> StateSink:
        """The sink for the Node of `device_id`."""
        return _Sink(self, device_id)

    def newest(self, device_id: str, stream: str, subject: str) -> Stated | None:
        """The newest value the Node stated under `subject` on `stream` in the stream's current epoch;
        None when it stated none, or nothing since its bus started anew, or the Node is not watched."""
        with self._lock:
            held = self._nodes.get(device_id, {}).get(stream)
            return None if held is None else held.values.get(subject)

    def epochs(self, device_id: str) -> dict[str, str]:
        """Each stream the mirror holds values of for the Node, and its epoch."""
        with self._lock:
            return {stream: held.epoch for stream, held in self._nodes.get(device_id, {}).items()}

    def forget(self, device_id: str) -> None:
        """Drop a Node that is no longer watched (retired)."""
        with self._lock:
            self._nodes.pop(device_id, None)

    def _epochs(self, device_id: str, epochs: Mapping[str, str]) -> None:
        with self._lock:
            streams = self._nodes.setdefault(device_id, {})
            dropped = [stream for stream, held in streams.items() if epochs.get(stream) != held.epoch]
            for stream in dropped:
                del streams[stream]
        for stream in dropped:
            for heard in self._heard:
                heard(device_id, stream, ())

    def _stated(self, device_id: str, stream: str, reads: Sequence[Read]) -> None:
        now = self._clock.utc()
        with self._lock:
            streams = self._nodes.setdefault(device_id, {})
            for read in reads:
                held = streams.get(stream)
                if held is None or held.epoch != read.token.epoch:   # a new epoch ends the old one's values
                    held = streams[stream] = _Stream(read.token.epoch, {})
                kept = held.values.get(read.subject)
                if kept is not None and kept.seq >= read.token.seq:
                    continue
                held.values[read.subject] = Stated(read.token.seq, now, KV_OPERATION_HEADER in (read.headers or {}),
                                                   bytes(read.data or b""))
        for heard in self._heard:
            heard(device_id, stream, reads)


class _Sink:
    """`nodeapi.hub.StateSink` for one Node of a mirror."""

    def __init__(self, mirror: NodeStateMirror, device_id: str) -> None:
        self._mirror, self._device_id = mirror, device_id

    def epochs(self, epochs: Mapping[str, str]) -> None:
        self._mirror._epochs(self._device_id, epochs)

    def stated(self, stream: str, reads: Sequence[Read]) -> None:
        self._mirror._stated(self._device_id, stream, reads)


__all__ = ["Heard", "NodeStateMirror", "Stated"]
