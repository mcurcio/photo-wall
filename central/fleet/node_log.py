"""What a Node logged, as Central holds it (decision 0051): the `logs` line's records (contracts/node_logs.py)
as Central's link stored them in `events`, read newest first for the Node's page and oldest first for a file.

Order is Central's own, the order the records arrived in: a Node's clock may be wrong early in a boot, so its
times are shown and never sorted by. A record that does not decode is logged and skipped. What is missing is
said where it is missing: lines the Node left out (a batch's `left_out`) and records Central's link counted
lost (a `gap` event)."""
from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict

from central.db import Database
from central.fleet.device_fence import standing_in
from contracts.node_logs import (
    LEVEL_ERROR,
    LEVEL_WARNING,
    LOG_LINES_SUBJECT,
    LOG_RECORDS_STREAM,
    LogBatch,
    decode_log_batch,
)

log = logging.getLogger(__name__)

PAGE_LINES: Final = 200          # a page ends with the batch that fills it
PAGE_BATCHES: Final = 500        # events one read looks through; a search with few hits answers what it has
_READ_BATCHES: Final = 50

# Every restart of a Node, or of its bus alone, leaves one of these.
BUS_STARTED_AGAIN: Final = "The Node's bus started again here. The last lines before it may be missing."
LogEntryKind = Literal["error", "warning", "information", "missing"]


class LogEntryView(BaseModel):
    """One line, or (`missing`) that lines are not here, in Central's words. `at`: epoch seconds by the
    Node's own clock (a missing entry's: Central's). `boot`: which start of the Node it is from; None when
    not known. `source`: the part that said it. `repeated`: how many times in a row."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    at: float
    boot: str | None
    source: str
    kind: LogEntryKind
    text: str
    repeated: int


class NodeLogView(BaseModel):
    """Newest first. `older`: where the next page begins, None at the end. `kept`: Central holds something
    of this Node's log, whatever the filter found."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    entries: tuple[LogEntryView, ...]
    older: int | None
    kept: bool


@dataclass(frozen=True, slots=True)
class _Kept:
    """One event: a batch of lines, or a gap in them (`lost` None: the Node's bus, which holds them in
    memory, started again, so whether any was lost is not known)."""
    id: int
    recorded_at: float
    batch: LogBatch | None
    lost: int | None = None


# The Node's log events beyond one id, in Central's order. The inner read keeps to the unique indexes of
# (device, stream): ordering `events` by id alone would walk every other Node's rows.
def _events_sql(*, newest_first: bool) -> str:
    beyond, order = ("<", "DESC") if newest_first else (">", "ASC")
    return ("WITH mine AS MATERIALIZED (SELECT id FROM events WHERE kind = 'record' AND device_id = %(device)s"
            " AND stream = %(stream)s AND subject = %(subject)s"
            " UNION ALL SELECT id FROM events WHERE kind = 'gap' AND device_id = %(device)s AND stream = %(stream)s)"
            " SELECT id, kind, data, body, recorded_at FROM events WHERE id IN"
            f" (SELECT id FROM mine WHERE id {beyond} %(from)s ORDER BY id {order} LIMIT %(limit)s) ORDER BY id {order}")


_NEWEST_FIRST: Final = _events_sql(newest_first=True)
_OLDEST_FIRST: Final = _events_sql(newest_first=False)
_PAST_EVERY_ID: Final = 2**63 - 1


def _read(conn: Any, sql: str, device_id: str, start: int) -> list[_Kept]:
    rows = conn.execute(sql, {"device": device_id, "stream": LOG_RECORDS_STREAM, "subject": LOG_LINES_SUBJECT,
                              "from": start, "limit": _READ_BATCHES}).fetchall()
    kept = []
    for row in rows:
        batch = None
        if row["kind"] == "record":
            try:
                batch = decode_log_batch(bytes(row["data"] or b""))
            except ValueError:
                log.warning("log record %d of %s not decoded", row["id"], device_id)
        lost = row["body"].get("lost") if row["kind"] == "gap" else 0
        kept.append(_Kept(row["id"], float(row["recorded_at"]), batch, lost))
    return kept


def _kind(level: int) -> LogEntryKind:
    return "error" if level <= LEVEL_ERROR else "warning" if level <= LEVEL_WARNING else "information"


def _missing(at: float, boot: str | None, text: str) -> LogEntryView:
    return LogEntryView(at=at, boot=boot, source="", kind="missing", text=text, repeated=1)


def _lines(count: int) -> str:
    return "1 line is" if count == 1 else f"{count} lines are"


def _entries(kept: _Kept) -> list[LogEntryView]:
    """The event's entries, oldest first."""
    batch = kept.batch
    if batch is None:
        if kept.lost == 0:
            return []
        return [_missing(kept.recorded_at, None, BUS_STARTED_AGAIN if kept.lost is None
                         else "Part of the log did not reach Central.")]
    entries = [LogEntryView(at=line.at, boot=batch.boot, source=line.source, kind=_kind(line.level), text=line.text,
                            repeated=line.repeated) for line in batch.lines]
    if batch.left_out:
        entries.insert(0, _missing(batch.lines[0].at, batch.boot,
                                   f"{_lines(batch.left_out)} missing here: the Node logged faster than it sends."))
    return entries


def _text_line(entry: LogEntryView) -> str:
    at = datetime.fromtimestamp(entry.at, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    said = entry.text.replace("\n", "\n    ")
    times = f" (repeated {entry.repeated} times)" if entry.repeated > 1 else ""
    return f"{at} {entry.kind.upper():11} {entry.source or '-'}: {said}{times}\n"


class PgNodeLogs:
    """The Node's log over Central's database. NodeControlError(node_device_unavailable) for a Node Central does
    not know or has retired, as every read of one Node."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def page(self, device_id: str, *, before: int | None, problems: bool, find: str) -> NodeLogView:
        """`problems`: only warnings and errors. `find`: only entries whose text or source holds it, in any
        case. What is missing always shows, so a filtered page is never read as complete."""
        wanted = find.strip().casefold()
        found: list[LogEntryView] = []
        start = _PAST_EVERY_ID if before is None else before
        looked, ended = 0, False
        with self._db.read_snapshot() as conn:
            standing_in(conn, device_id).active_generation()
            while not ended and looked < PAGE_BATCHES and len(found) < PAGE_LINES:
                events = _read(conn, _NEWEST_FIRST, device_id, start)
                looked += len(events)
                ended = len(events) < _READ_BATCHES
                for event in events:
                    start = event.id
                    found += [entry for entry in reversed(_entries(event)) if entry.kind == "missing" or (
                        not (problems and entry.kind == "information")
                        and wanted in f"{entry.source}\n{entry.text}".casefold())]
                    if len(found) >= PAGE_LINES:
                        ended = ended and event is events[-1]
                        break
        return NodeLogView(entries=tuple(found), older=None if ended else start, kept=before is not None or looked > 0)

    def text(self, device_id: str) -> Iterator[str]:
        """Everything held, oldest first, one line each (a line's own later lines indented), read in steps."""
        with self._db.read_snapshot() as conn:
            standing_in(conn, device_id).active_generation()
        return self._text(device_id)

    def _text(self, device_id: str) -> Iterator[str]:
        start, boot = 0, ""
        while True:
            with self._db.read_snapshot() as conn:
                events = _read(conn, _OLDEST_FIRST, device_id, start)
            for event in events:
                start = event.id
                for entry in _entries(event):
                    if entry.boot is not None and entry.boot != boot:
                        boot = entry.boot
                        yield f"--- the Node started ({boot}) ---\n"
                    yield _text_line(entry)
            if len(events) < _READ_BATCHES:
                return


__all__ = ["BUS_STARTED_AGAIN", "LogEntryKind", "LogEntryView", "NodeLogView", "PgNodeLogs"]
