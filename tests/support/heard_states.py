"""What a Node's state streams carried, as Central's link drained them, for tests that watch the link
itself (decision 0042: the link stores no state value; each process's copy is
central/infra/node_state_mirror.py). `HeardStates` is a RecordJudge kept beside the link's own: for
each (device, stream, subject) the newest Read its commits took, with the rules the copy keeps (a new
epoch replaces, a higher sequence replaces), so a test reads what the link drained as it once read the
link's `node_states` rows; `mirror` holds the same Reads by the copy's own rules, for a test that reads
them through central/infra/node_link_latest.py."""
from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from central.infra.node_link_store import AllJudges, RecordJudge
from central.infra.node_state_mirror import NodeStateMirror
from contracts.node_link import STORE_LINES
from nodeapi.buffers import KV_OPERATION_HEADER, state_stream
from nodeapi.pull import Read

STATE_STREAMS = frozenset(state_stream(line.name) for line in STORE_LINES.values())


@dataclass(frozen=True, slots=True)
class Taken:
    epoch: str
    seq: int
    subject: str
    removed: bool
    data: bytes


class HeardStates:
    """Every state Read the link's commits took, the newest per (device, stream, subject)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._taken: dict[tuple[str, str], dict[str, Taken]] = {}
        self.mirror = NodeStateMirror()

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        self.mirror.device(device_id).stated(stream, items)
        with self._lock:
            held = self._taken.setdefault((device_id, stream), {})
            for read in items:
                kept = held.get(read.subject)
                if kept is None or kept.epoch != read.token.epoch or kept.seq < read.token.seq:
                    held[read.subject] = Taken(read.token.epoch, read.token.seq, read.subject,
                                               KV_OPERATION_HEADER in (read.headers or {}), bytes(read.data or b""))

    def judges(self, others: Mapping[str, RecordJudge] = {}) -> dict[str, RecordJudge]:   # noqa: B006
        """`others` with this judge after each state stream's own."""
        return {**others, **{stream: AllJudges(*((others[stream],) if stream in others else ()), self)
                             for stream in STATE_STREAMS | {s for s in others if s.startswith("KV_")}}}

    def rows(self, device_id: str, stream: str) -> list[dict]:
        """The newest Read per subject of the stream, ordered by epoch and sequence, as rows."""
        with self._lock:
            taken = sorted(self._taken.get((device_id, stream), {}).values(), key=lambda t: (t.epoch, t.seq))
        return [{"epoch": t.epoch, "seq": t.seq, "subject": t.subject, "removed": t.removed, "data": t.data}
                for t in taken]

    def epochs(self, device_id: str) -> set[str]:
        """Every epoch a state Read of the device was taken in."""
        with self._lock:
            return {t.epoch for (device, _), held in self._taken.items() if device == device_id for t in held.values()}
