"""A Frame's Position history in PostgreSQL (migrations 096, 099 and 126: position_entries). The rules are central/fleet/position_history.py's; this module appends, trims
and reads, nothing else.

Writers (each in its caller's transaction, so a history write fails only with its change):
- `write_turn_in`: the one kept turn write, called by Registry's `turn_frame`: it records a change
  made outside Photo Wall (made for the old turn), sets the Frame's turn and appends the
  KEPT_TURN_CHANGED entry, made for the new turn, together.
- `record_created_in`: Registry's new Frame (central/registry.py `create_frame`) appends its
  KEPT_CREATED entry with the row it inserts.
- `write_position_in`: the one kept Position write, called by Registry's Save
  (central/registry.py `commit_calibration_trial_in`): it records a change made outside Photo Wall,
  updates the Frame's calibration and lighting, and appends the kept entry together, so no kept
  write can skip its entry.
- `record_sent_in`: the trial owner's projection `trial_in` (central/fleet/node_calibration.py), on
  every read of the Output's trial document by the worker's source: it compares without a lock and appends only when
  `position_history.sent_record` says so, re-checking under the lock.
Every append takes the Frame's row lock (FOR NO KEY UPDATE; a no-op under Registry's FOR UPDATE),
numbers the entry the Frame's newest + 1, stamps `at` with `clock_timestamp()` in the INSERT and `by`
with the writer's actor (no default: migration 126; the change made outside Photo Wall a Save or a
turn finds is stamped with that writer's `by` too), reads
what it was made for (frames.turn and the Display seen on the Frame's bound port, display_store
SEEN_DISPLAY_JOIN), and trims the Frame's kept kinds to KEPT_ENTRIES and its sent kinds to
SENT_ENTRIES (central/tuning_history/bounds.py).
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Final
from uuid import UUID

from psycopg.types.json import Jsonb

from central.actor import Actor
from central.fleet.position_history import (
    KEPT_KINDS,
    SENT_KINDS,
    MadeFor,
    PositionEntry,
    PositionEntryKind,
    PositionRecord,
    PositionValues,
    TrialHanded,
    position_values,
    sent_record,
    turn_changed_record,
    unrecorded_record,
)
from central.infra.display_store import SEEN_DISPLAY_JOIN
from central.tuning_history import bounds as retention
from central.tuning_history.bounds import HistoryPage
from contracts.frame_lighting import FrameLighting
from contracts.models import Calibration, PositionBox

_KEPT_VALUES: Final = sorted(kind.value for kind in KEPT_KINDS)
_SENT_VALUES: Final = sorted(kind.value for kind in SENT_KINDS)
_COLUMNS: Final = ("e.id, e.frame_id, e.number, e.kind, e.at, e.session_id, e.restored_from, e.fit, e.lighting, "
                   "e.turn, e.display_id")


def frame_made_for_in(conn: Any, frame_id: str) -> MadeFor | None:
    """What an entry for Frame `frame_id` is made for now: its turn and the
    Display seen on its bound port (None: unbound, or none seen). None when there is no such Frame.
    The one read of it: every append, Restore's refusal and the history's `restore_refusal`."""
    row = conn.execute(f"SELECT f.turn, seen.display_id FROM frames f {SEEN_DISPLAY_JOIN} "  # noqa: S608
                       "WHERE f.id=%s", (frame_id,)).fetchone()
    if row is None:
        return None
    return MadeFor(int(row["turn"]), row["display_id"])


def write_position_in(conn: Any, frame_id: str, record: PositionRecord, *, calibration: Calibration, now: float,
                      by: Actor) -> int:
    """Store `calibration` and `record`'s lighting on Frame `frame_id` and append `record` as its kept
    entry, in the caller's transaction: the one kept Position write (Save: KEPT_SAVED; the setup by eye: KEPT_SET_UP).
    First, when the stored fit and lighting differ from the Frame's newest kept entry, the change made
    outside Photo Wall is recorded (`position_history.unrecorded_record`). Answers the
    Frame's generation after the write. ValueError("position_history_kind") for another kind;
    ValueError("position_history_values") when `record`'s fit is not
    `calibration`'s."""
    if record.kind not in (PositionEntryKind.KEPT_SAVED, PositionEntryKind.KEPT_SET_UP):
        raise ValueError("position_history_kind")
    if record.values.fit != calibration.fit:
        raise ValueError("position_history_values")
    stored = conn.execute("SELECT calibration, lighting FROM frames WHERE id=%s FOR NO KEY UPDATE", (frame_id,)).fetchone()
    if stored is None:
        raise LookupError("unknown_frame")
    unrecorded = unrecorded_record(latest_kept_position_in(conn, frame_id), position_values(
        Calibration.model_validate(stored["calibration"]), FrameLighting.model_validate(stored["lighting"])))
    if unrecorded is not None:
        _append_in(conn, frame_id, unrecorded, by=by)
    generation = conn.execute(
        "UPDATE frames SET calibration=%s, lighting=%s, configuration_revision=configuration_revision+1, "
        "changed_at=%s, changed_by=%s WHERE id=%s RETURNING generation",
        (Jsonb(calibration.model_dump(mode="json")), Jsonb(record.values.lighting.model_dump(mode="json")),
         now, by, frame_id)).fetchone()["generation"]
    _append_in(conn, frame_id, record, by=by)
    return generation


def write_turn_in(conn: Any, frame_id: str, turn: int, *, now: float, by: Actor) -> int:
    """Set Frame `frame_id`'s turn (a new generation and configuration revision) and append its
    KEPT_TURN_CHANGED entry of the Frame's fit and lighting, made for the new turn, in the caller's
    transaction: the one kept turn write. First, when the stored fit and lighting differ from the
    Frame's newest kept entry, the change made outside Photo Wall is recorded, made for the old turn
    (`position_history.unrecorded_record`). Answers the Frame's generation after the write."""
    stored = conn.execute("SELECT calibration, lighting FROM frames WHERE id=%s FOR NO KEY UPDATE", (frame_id,)).fetchone()
    if stored is None:
        raise LookupError("unknown_frame")
    values = position_values(Calibration.model_validate(stored["calibration"]),
                             FrameLighting.model_validate(stored["lighting"]))
    unrecorded = unrecorded_record(latest_kept_position_in(conn, frame_id), values)
    if unrecorded is not None:
        _append_in(conn, frame_id, unrecorded, by=by)
    generation = conn.execute("UPDATE frames SET turn=%s, generation=generation+1, "
                              "configuration_revision=configuration_revision+1, changed_at=%s, changed_by=%s "
                              "WHERE id=%s RETURNING generation",
                              (turn, now, by, frame_id)).fetchone()["generation"]
    _append_in(conn, frame_id, turn_changed_record(values), by=by)
    return generation


def record_created_in(conn: Any, frame_id: str, record: PositionRecord, *, by: Actor) -> None:
    """Append a new Frame's KEPT_CREATED `record`, in the caller's transaction that inserted the Frame.
    ValueError("position_history_kind") for another kind."""
    if record.kind is not PositionEntryKind.KEPT_CREATED:
        raise ValueError("position_history_kind")
    _append_in(conn, frame_id, record, by=by)


def _append_in(conn: Any, frame_id: str, record: PositionRecord, *, by: Actor) -> PositionEntry:
    """Append `record` as the Frame's next entry, made for its turn and seen Display now, stamped
    `by` (who appended it: the audit rule of an append-only history, as picture_history), and trim."""
    conn.execute("SELECT 1 FROM frames WHERE id=%s FOR NO KEY UPDATE", (frame_id,))
    made_for = frame_made_for_in(conn, frame_id)
    if made_for is None:
        raise LookupError("unknown_frame")
    values = record.values
    row = conn.execute(
        "INSERT INTO position_entries AS e (id, frame_id, number, kind, at, session_id, restored_from, fit, lighting, "
        "turn, display_id, by) SELECT %s, %s, COALESCE(max(number), 0) + 1, %s, "
        "clock_timestamp(), %s, %s, %s, %s, %s, %s, %s FROM position_entries WHERE frame_id=%s "
        f"RETURNING {_COLUMNS}",
        (uuid.uuid4(), frame_id, record.kind.value, record.session_id, record.restored_from,
         Jsonb(values.fit.model_dump(mode="json")), Jsonb(values.lighting.model_dump(mode="json")),
         made_for.turn, made_for.display_id, by, frame_id)).fetchone()
    kinds, keep = ((_KEPT_VALUES, retention.KEPT_ENTRIES) if record.kind in KEPT_KINDS
                   else (_SENT_VALUES, retention.SENT_ENTRIES))
    conn.execute("DELETE FROM position_entries WHERE frame_id=%(frame)s AND kind = ANY(%(kinds)s) "
                 "AND number <= (SELECT number FROM position_entries WHERE frame_id=%(frame)s "
                 "AND kind = ANY(%(kinds)s) ORDER BY number DESC OFFSET %(keep)s LIMIT 1)",
                 {"frame": frame_id, "kinds": kinds, "keep": keep})
    return _entry(row)


def record_sent_in(conn: Any, frame_id: str, *, trial: TrialHanded | None, saved: PositionValues,
                   by: Actor) -> None:
    """After an exchange decides what it hands the Node for the Frame (`trial`, or None: the kept
    values `saved`): append `position_history.sent_record(...)` against the Frame's newest entry when
    it is not None. Takes the Frame's row lock only to append (and re-reads the newest entry under
    it), so an exchange that changes nothing locks nothing."""
    if sent_record(trial=trial, saved=saved, latest=latest_position_in(conn, frame_id)) is None:
        return
    conn.execute("SELECT 1 FROM frames WHERE id=%s FOR NO KEY UPDATE", (frame_id,))
    record = sent_record(trial=trial, saved=saved, latest=latest_position_in(conn, frame_id))
    if record is not None:
        _append_in(conn, frame_id, record, by=by)


def latest_position_in(conn: Any, frame_id: str) -> PositionEntry | None:
    """The Frame's newest entry of any kind (by number); None when it has none."""
    return _one(conn, f"SELECT {_COLUMNS} FROM position_entries e WHERE e.frame_id=%s "  # noqa: S608
                      "ORDER BY e.number DESC LIMIT 1", (frame_id,))


def latest_kept_position_in(conn: Any, frame_id: str) -> PositionEntry | None:
    """The Frame's newest kept entry (by number); None when it has none."""
    return _one(conn, f"SELECT {_COLUMNS} FROM position_entries e WHERE e.frame_id=%s "  # noqa: S608
                      "AND e.kind = ANY(%s) ORDER BY e.number DESC LIMIT 1", (frame_id, _KEPT_VALUES))


def position_entry_in(conn: Any, entry_id: UUID) -> PositionEntry | None:
    """Entry `entry_id`; None when there is none (or it was trimmed)."""
    return _one(conn, f"SELECT {_COLUMNS} FROM position_entries e WHERE e.id=%s", (entry_id,))  # noqa: S608


def position_entries_in(conn: Any, frame_id: str, page: HistoryPage) -> tuple[PositionEntry, ...]:
    """One page of the Frame's entries, newest first by `at` then number."""
    before = "" if page.before is None else " AND e.at < %(before)s"
    rows = conn.execute(f"SELECT {_COLUMNS} FROM position_entries e WHERE e.frame_id=%(frame)s{before} "  # noqa: S608
                        "ORDER BY e.at DESC, e.number DESC LIMIT %(limit)s",
                        {"frame": frame_id, "before": page.before, "limit": page.limit}).fetchall()
    return tuple(_entry(row) for row in rows)


def latest_position_at_in(conn: Any, frame_id: str, at: datetime) -> PositionEntry | None:
    """The Frame's newest entry with `at` at or before `at`; None when none."""
    return _one(conn, f"SELECT {_COLUMNS} FROM position_entries e WHERE e.frame_id=%s AND e.at <= %s "  # noqa: S608
                      "ORDER BY e.at DESC, e.number DESC LIMIT 1", (frame_id, at))


def _one(conn: Any, sql: str, params: tuple[Any, ...]) -> PositionEntry | None:
    row = conn.execute(sql, params).fetchone()
    return None if row is None else _entry(row)


def _entry(row: Mapping[str, Any]) -> PositionEntry:
    """The entry of a row read under `_COLUMNS`, `at` in UTC."""
    return PositionEntry(
        row["id"], row["frame_id"], row["number"], row["at"].astimezone(UTC),
        MadeFor(row["turn"], row["display_id"]),
        PositionRecord(PositionEntryKind(row["kind"]),
                       PositionValues(PositionBox.model_validate(row["fit"]), FrameLighting.model_validate(row["lighting"])),
                       row["session_id"], row["restored_from"]))


__all__ = ["frame_made_for_in", "latest_kept_position_in", "latest_position_at_in", "latest_position_in",
           "position_entries_in", "position_entry_in", "record_created_in", "record_sent_in", "write_position_in",
           "write_turn_in"]
