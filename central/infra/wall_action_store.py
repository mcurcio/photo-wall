"""The wall actions' repository (decision 0036, As built: slice 3; migration 141): the tables
`frame_skips`, `frame_pauses` and `never_show`, each row with its audit fields, read and written here
alone. Implements central/wall_actions/ports.py `WallActionCommands` (each in its own transaction under
the Coordination lock, ending with `notify_if_written_in`) and `WallActionReads` (in the caller's
transaction: Coordination's planning pass and Home's read).

- `frame_skips`: one row per Skip or Previous (`skip_id` the request id), kept until the span it
  replaced has ended, then trimmed by the scheduler's retention.
- `frame_pauses`: one row per pause (`pause_id` the request id), its held layers as JSON, `ended_at`
  set by Carry on (never deleted while in force; trimmed a day after it ended).
- `never_show`: one row per listed photo, keyed by its connection and Immich asset (every revision),
  `entry_id` the request id; Show again deletes the row (the list holds what is listed now, and each
  change is one `events` row of kind 'never-show', kept a week).
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import TypeAdapter

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.infra.batched_retention import Begin, drain
from central.infra.display_store import power_facts_of_frames_in
from central.infra.events import never_show_change_in
from central.infra.frame_report_store import frame_reports_in
from central.infra.node_players import ENROLLED_PLAYERS
from central.infra.operator_session_store import operator_names_in
from central.infra.player_state_wakes import notify_if_written_in
from central.infra.power_store import power_policy_in
from central.infra.why_store import frame_power
from central.planner import show_now_starts
from central.runtime import Runtime, RuntimeView
from central.runtime_store import RuntimeStore
from central.transaction_locks import COORDINATION_LOCK
from central.wall_actions.model import (
    PAUSE_SECONDS_MAX,
    PAUSE_SECONDS_MIN,
    CurrentPhoto,
    FrameNow,
    HeldLayer,
    NeverListed,
    NeverShowAdded,
    NeverShowEntry,
    NeverShowListView,
    Pause,
    PauseView,
    Skip,
    SkipAccepted,
    SkipKind,
    WallActionRefusal,
    WallActions,
)
from central.wall_actions.policy import pause_until, refusal, successor_id
from central.wall_actions.ports import WallActionRefused
from contracts.models import Layer, Plan, stack_order
from contracts.node_output import Power
from contracts.time import Clock

# How long a skip or an ended pause is kept, and read by the planning pass: a day (the Planner applies
# only what still reaches past its pass's instant; retention drops the rest, `RetainWallActions`).
ACTIONS_KEPT_SECONDS: Final = 86_400
_HELD: Final = TypeAdapter(tuple[HeldLayer, ...])
_TIMES: Final = DatabaseTransactionClock()     # audit times are the database's clock
_SKIPS_OF_A_LISTING: Final = uuid.UUID("6f1b8a52-1d1e-4b7a-9a59-0e5f3b1c2d70")   # uuid5 namespace


@dataclass(frozen=True, slots=True)
class _Shown:
    """One Frame's layer on screen and what the pass that judges it reads."""
    now: FrameNow
    layer: Layer | None


class PgWallActions:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db, self._clock = db, clock

    @contextmanager
    def _locked(self) -> Iterator[Any]:
        """One command's transaction: the Coordination lock first (the one path to the plan), and a
        wake of the scheduler and the Players' sockets with its commit when it wrote."""
        with self._db.transaction() as conn:
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (COORDINATION_LOCK,))
            yield conn
            notify_if_written_in(conn)

    # WallActionCommands
    def skip(self, frame_id: str, request_id: UUID, kind: SkipKind, *, by: Actor) -> SkipAccepted:
        with self._locked() as conn:
            now = self._clock.utc()
            current = self._shown_in(conn, now).get(frame_id)
            if current is None:
                raise WallActionRefused(WallActionRefusal.UNKNOWN_FRAME.value, frame_id=frame_id)
            code = refusal(kind, current.now)
            if code is not None:
                return self._repeat_of(conn, request_id) or _refused(code, frame_id)
            photo = current.now.photo
            assert photo is not None   # `refusal` answers NOTHING_PLANNED without one
            skip = Skip(skip_id=request_id, frame_id=frame_id, kind=kind, at=now,
                        skipped=photo.assignment_id, avoid=photo.asset_id,
                        prefer=current.now.previous if kind == "previous" else None, by=by)
            if not _insert_skip(conn, skip):
                return self._repeat_of(conn, request_id) or _refused(code, frame_id)
            return SkipAccepted(skip_id=request_id, frame_id=frame_id, skipped=skip.skipped, duplicate=False)

    def _repeat_of(self, conn: Any, request_id: UUID) -> SkipAccepted | None:
        row = conn.execute("SELECT skip_id, frame_id, skipped FROM frame_skips WHERE skip_id=%s",
                           (request_id,)).fetchone()
        return None if row is None else SkipAccepted(skip_id=row["skip_id"], frame_id=row["frame_id"],
                                                     skipped=row["skipped"], duplicate=True)

    def pause(self, frame_ids: tuple[str, ...], request_id: UUID, seconds: int, *, by: Actor) -> PauseView:
        if not PAUSE_SECONDS_MIN <= seconds <= PAUSE_SECONDS_MAX:
            raise WallActionRefused(WallActionRefusal.PAUSE_LENGTH.value, frame_id=frame_ids[0] if frame_ids else None)
        with self._locked() as conn:
            existing = _pause_row(conn, request_id)
            if existing is not None:
                return _view(existing).model_copy(update={"duplicate": True})
            now = self._clock.utc()
            shown = self._shown_in(conn, now)
            held = []
            for frame_id in dict.fromkeys(frame_ids):   # all or none: every Frame judged before any is kept
                current = shown.get(frame_id)
                if current is None:
                    raise WallActionRefused(WallActionRefusal.UNKNOWN_FRAME.value, frame_id=frame_id)
                code = refusal("pause", current.now)
                if code is not None:
                    raise WallActionRefused(code.value, frame_id=frame_id)
                assert current.now.photo is not None and current.layer is not None
                held.append(HeldLayer(frame_id=frame_id, asset_id=current.now.photo.asset_id, layer=current.layer))
            pause = Pause(pause_id=request_id, frame_ids=tuple(dict.fromkeys(frame_ids)), held=tuple(held),
                          started_at=now, ends_at=now + seconds, by=by)
            at = _TIMES.now_in(conn)
            conn.execute(
                "INSERT INTO frame_pauses (pause_id, frame_ids, held, started_at, ends_at, created_at, created_by,"
                " changed_at, changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (pause.pause_id, list(pause.frame_ids), Jsonb(_HELD.dump_python(pause.held, mode="json")),
                 pause.started_at, pause.ends_at, at, by, at, by))
            return _view(pause)

    def carry_on(self, pause_id: UUID, *, by: Actor) -> PauseView:
        with self._locked() as conn:
            now = self._clock.utc()
            pause = _pause_row(conn, pause_id)
            if pause is None or not _held_frames(pause, _show_now_runs(conn, now), now):
                raise WallActionRefused(WallActionRefusal.NOT_PAUSED.value)
            _end_pause(conn, pause_id, now, by)
            return _view(pause.model_copy(update={"ended_at": now}))

    def never_show(self, asset_id: str, request_id: UUID, *, by: Actor) -> NeverShowAdded:
        with self._locked() as conn:
            photo = conn.execute(
                "SELECT connection_ref, upstream_id FROM library_assets WHERE asset_id=%s", (asset_id,)).fetchone()
            if photo is None:
                raise WallActionRefused(WallActionRefusal.UNKNOWN_PHOTO.value)
            listed = conn.execute(
                "SELECT entry_id FROM never_show WHERE connection_ref=%s AND upstream_id=%s",
                (photo["connection_ref"], photo["upstream_id"])).fetchone()
            if listed is not None:
                return NeverShowAdded(entry=_entries_in(conn, listed["entry_id"])[0], duplicate=True)
            now, at = self._clock.utc(), _TIMES.now_in(conn)
            conn.execute(
                "INSERT INTO never_show (entry_id, connection_ref, upstream_id, listed_at, created_at, created_by,"
                " changed_at, changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (request_id, photo["connection_ref"], photo["upstream_id"], now, at, by, at, by))
            never_show_change_in(conn, "never-show", _change(request_id, photo), by=by)
            skipped_on, stays_on = self._off_the_wall(conn, asset_id, request_id, now, by)
            return NeverShowAdded(entry=_entries_in(conn, request_id)[0], skipped_on=skipped_on, stays_on=stays_on)

    def _off_the_wall(self, conn: Any, asset_id: str, request_id: UUID, now: float,
                      by: Actor) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """A newly listed photo on each Frame showing it now: the pause holding it ends, then it is
        skipped where Skip is allowed; where it is placed by hand it stays until its Run ends."""
        skipped_on, stays_on = [], []
        for frame_id, current in sorted(self._shown_in(conn, now).items()):
            photo = current.now.photo
            if photo is None or photo.asset_id != asset_id:
                continue
            judged = current.now
            if judged.pause is not None:
                _end_pause(conn, judged.pause.pause_id, now, by)
                judged = judged.model_copy(update={"pause": None})
            code = refusal("skip", judged)
            if code is WallActionRefusal.SECURED:
                stays_on.append(frame_id)
            elif code is None and _insert_skip(conn, Skip(
                    skip_id=uuid.uuid5(_SKIPS_OF_A_LISTING, f"{request_id}:{frame_id}"), frame_id=frame_id,
                    kind="skip", at=now, skipped=photo.assignment_id, avoid=asset_id, by=by)):
                skipped_on.append(frame_id)
        return tuple(skipped_on), tuple(stays_on)

    def show_again(self, entry_id: UUID, *, by: Actor) -> None:
        with self._locked() as conn:
            removed = conn.execute("DELETE FROM never_show WHERE entry_id=%s RETURNING connection_ref, upstream_id",
                                   (entry_id,)).fetchone()
            if removed is None:
                raise WallActionRefused(WallActionRefusal.NOT_LISTED.value)
            never_show_change_in(conn, "show-again", _change(entry_id, removed), by=by)

    def never_show_list(self) -> NeverShowListView:
        with self._db.read_snapshot() as conn:
            return NeverShowListView(entries=_entries_in(conn))

    # WallActionReads
    def actions_in(self, conn: Any, now: float) -> WallActions:
        skips = tuple(_skip(row) for row in conn.execute(
            f"SELECT {_SKIP_COLUMNS} FROM frame_skips WHERE at > %s ORDER BY at, skip_id",  # noqa: S608
            (now - ACTIONS_KEPT_SECONDS,)).fetchall())
        pauses = tuple(_pause(row) for row in conn.execute(
            f"SELECT {_PAUSE_COLUMNS} FROM frame_pauses WHERE COALESCE(ended_at, ends_at) > %s "  # noqa: S608
            "ORDER BY started_at, pause_id", (now - ACTIONS_KEPT_SECONDS,)).fetchall())
        return WallActions(skips=skips, pauses=pauses, never=_never_in(conn))

    def frames_now_in(self, conn: Any, now: float) -> Mapping[str, FrameNow]:
        return {frame_id: shown.now for frame_id, shown in self._shown_in(conn, now).items()}

    def pauses_in(self, conn: Any, now: float) -> tuple[PauseView, ...]:
        pauses = _pauses_in(conn, now)
        runs = _show_now_runs(conn, now) if pauses else ()
        return tuple(_view(pause).model_copy(update={"frame_ids": frames})
                     for pause in pauses if (frames := _held_frames(pause, runs, now)))

    def _shown_in(self, conn: Any, now: float) -> dict[str, _Shown]:
        """Every Frame's `FrameNow` at `now`, with the layer on screen (`_Shown`). A fixed number of
        statements whatever the wall's size; what only a photo on screen needs (the Runtime, power,
        Previous's photo) is read only when one is."""
        frames = conn.execute("SELECT id, device_id, output_id, generation FROM frames ORDER BY id").fetchall()
        pauses = _pauses_in(conn, now)
        layers = _on_screen_in(conn, now)
        photos = _photos_in(conn, [layer.assignment_id for layer in layers.values()
                                   if layer.presentation == "media"], pauses)
        shown = {frame_id: layer for frame_id, layer in layers.items() if layer.assignment_id in photos}
        runtime = RuntimeStore.read_in(conn) if shown or pauses else None
        view = runtime.project(now) if runtime is not None else None
        dark = _dark_in(conn, runtime) if runtime is not None and shown else frozenset()
        continuing = _continuing_in(conn, frames) if len(shown) < len(frames) else frozenset()
        found = {}
        for row in frames:
            frame_id = row["id"]
            photo = None
            if (held := shown.get(frame_id)) is not None and view is not None:
                photo = CurrentPhoto(assignment_id=held.assignment_id, asset_id=photos[held.assignment_id],
                                     run_id=held.run_id, start=held.start, end=held.end,
                                     secured=_hand_placed(view, frame_id, held.run_id))
            pause = next((each for each in pauses
                          if view is not None and frame_id in _held_frames(each, view.runs, now)), None)
            found[frame_id] = FrameNow(frame_id=frame_id, photo=photo, continuing=photo is None and frame_id in continuing,
                                       dark=frame_id in dark, pause=pause)
        previous = _previous_in(conn, {frame_id: now.photo for frame_id, now in found.items() if now.photo})
        return {frame_id: _Shown(now=now.model_copy(update={"previous": previous.get(frame_id)}),
                                 layer=layers.get(frame_id)) for frame_id, now in found.items()}


# --- The rows ------------------------------------------------------------------------------------

_SKIP_COLUMNS: Final = "skip_id, frame_id, kind, at, skipped, avoid, prefer, created_by"
_PAUSE_COLUMNS: Final = "pause_id, frame_ids, held, started_at, ends_at, ended_at, created_by"


def _skip(row: Mapping[str, Any]) -> Skip:
    return Skip(skip_id=row["skip_id"], frame_id=row["frame_id"], kind=row["kind"], at=row["at"],
                skipped=row["skipped"], avoid=row["avoid"], prefer=row["prefer"], by=row["created_by"])


def _pause(row: Mapping[str, Any]) -> Pause:
    return Pause(pause_id=row["pause_id"], frame_ids=tuple(row["frame_ids"]), held=_HELD.validate_python(row["held"]),
                 started_at=row["started_at"], ends_at=row["ends_at"], ended_at=row["ended_at"], by=row["created_by"])


def _insert_skip(conn: Any, skip: Skip) -> bool:
    """Record a skip; False when its id is already taken (a double tap: nothing new)."""
    at = _TIMES.now_in(conn)
    return conn.execute(
        "INSERT INTO frame_skips (skip_id, frame_id, kind, at, skipped, avoid, prefer, created_at, created_by,"
        " changed_at, changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (skip_id) DO NOTHING RETURNING skip_id",
        (skip.skip_id, skip.frame_id, skip.kind, skip.at, skip.skipped, skip.avoid, skip.prefer,
         at, skip.by, at, skip.by)).fetchone() is not None


def _refused(code: WallActionRefusal | None, frame_id: str) -> SkipAccepted:
    raise WallActionRefused((code or WallActionRefusal.INVALID).value, frame_id=frame_id)


def _pause_row(conn: Any, pause_id: UUID) -> Pause | None:
    row = conn.execute(f"SELECT {_PAUSE_COLUMNS} FROM frame_pauses WHERE pause_id=%s",  # noqa: S608
                       (pause_id,)).fetchone()
    return None if row is None else _pause(row)


def _end_pause(conn: Any, pause_id: UUID, now: float, by: Actor) -> None:
    conn.execute("UPDATE frame_pauses SET ended_at=%s, changed_at=%s, changed_by=%s WHERE pause_id=%s"
                 " AND ended_at IS NULL", (now, _TIMES.now_in(conn), by, pause_id))


def _view(pause: Pause) -> PauseView:
    return PauseView(pause_id=pause.pause_id, frame_ids=pause.frame_ids, by=pause.by, started_at=pause.started_at,
                     until=pause.ended_at if pause.ended_at is not None else pause.ends_at)


def _show_now_runs(conn: Any, now: float) -> tuple:
    return RuntimeStore.read_in(conn).project(now).runs


def _held_frames(pause: Pause, runs, now: float) -> tuple[str, ...]:
    """The Frames `pause` still holds at `now` (`pause_until` after it)."""
    return tuple(frame_id for frame_id in pause.frame_ids
                 if pause_until(pause, frame_id, show_now_starts(runs, "frame:" + frame_id)) > now)


def _change(entry_id: UUID, photo: Mapping[str, Any]) -> dict[str, object]:
    return {"entry_id": str(entry_id), "connection_ref": photo["connection_ref"],
            "upstream_id": str(photo["upstream_id"])}


def _never_in(conn: Any) -> dict[str, NeverListed]:
    """Each current asset id of a listed photo (every revision the library keeps of it)."""
    return {row["asset_id"]: NeverListed(entry_id=row["entry_id"], listed_at=row["listed_at"]) for row in conn.execute(
        "SELECT l.asset_id, n.entry_id, n.listed_at FROM never_show n JOIN library_assets l"
        " USING (connection_ref, upstream_id) WHERE l.asset_id IS NOT NULL").fetchall()}


def _entries_in(conn: Any, entry_id: UUID | None = None) -> tuple[NeverShowEntry, ...]:
    rows = conn.execute(
        "SELECT n.entry_id, n.listed_at, n.created_by, l.asset_id, l.kind, l.taken_at FROM never_show n"
        " LEFT JOIN library_assets l USING (connection_ref, upstream_id)"
        " WHERE %(entry)s::uuid IS NULL OR n.entry_id = %(entry)s ORDER BY n.listed_at DESC, n.entry_id",
        {"entry": entry_id}).fetchall()
    names = operator_names_in(conn, (row["created_by"] for row in rows))
    return tuple(NeverShowEntry(entry_id=row["entry_id"], asset_id=row["asset_id"],
                                kind=row["kind"] if row["asset_id"] is not None else None,
                                taken_at=row["taken_at"] if row["asset_id"] is not None else None,
                                listed_at=row["listed_at"], by=row["created_by"],
                                by_name=names.get(row["created_by"])) for row in rows)


def _on_screen_in(conn: Any, now: float) -> dict[str, Layer]:
    """Each Frame's layer on screen at `now` in its Player's newest offer still valid (the top one by
    the stacking order among those whose span holds `now`)."""
    found: dict[str, Layer] = {}
    for row in conn.execute(
            f"SELECT o.manifest FROM {ENROLLED_PLAYERS} "  # noqa: S608
            "JOIN LATERAL (SELECT manifest, valid_until FROM plan_offers WHERE player_id=p.id "
            "AND authority_epoch=p.authority_epoch ORDER BY revision DESC LIMIT 1) o ON TRUE "
            "WHERE o.valid_until > %s", (now,)).fetchall():
        plan = Plan.model_validate(row["manifest"])
        for layer in sorted((layer for layer in plan.layers if layer.start <= now < layer.end), key=stack_order):
            found[layer.frame_id] = layer
    return found


def _photos_in(conn: Any, assignment_ids: list[str], pauses: list[Pause]) -> dict[str, str]:
    """The photo of each media layer named: its selection, else a held layer's pause record."""
    if not assignment_ids:
        return {}
    found = {row["assignment_id"]: row["asset_id"] for row in conn.execute(
        "SELECT assignment_id, asset_id FROM photo_selections WHERE assignment_id = ANY(%s)",
        (assignment_ids,)).fetchall()}
    for pause in pauses:
        for held in pause.held:
            identity = successor_id(held.layer.assignment_id, str(pause.pause_id))
            if identity in assignment_ids:
                found.setdefault(identity, held.asset_id)
    return found


def _hand_placed(view: RuntimeView, frame_id: str, run_id: str) -> bool:
    """Whether the Run's showing on the Frame now is placed by hand (the Scene's authored photos)."""
    return any(intent.asset_refs for intent in view.contributions
               if intent.target == "frame:" + frame_id and intent.run_id == run_id)


def _dark_in(conn: Any, runtime: Runtime) -> frozenset[str]:
    """The Frames whose display is meant to be off now (power's own judgement: Night off, a hold)."""
    now = _TIMES.now_in(conn)
    policy, house = power_policy_in(conn, now), runtime.house
    return frozenset(frame_id for frame_id, facts in power_facts_of_frames_in(conn).items()
                     if (why := frame_power(frame_id, facts, policy, house, now)[0]) is not None
                     and why.wanted is Power.OFF)


def _pauses_in(conn: Any, now: float) -> list[Pause]:
    """The pauses whose end (their Carry on, else `ends_at`) is after `now`."""
    return [_pause(row) for row in conn.execute(
        f"SELECT {_PAUSE_COLUMNS} FROM frame_pauses WHERE COALESCE(ended_at, ends_at) > %s "  # noqa: S608
        "ORDER BY started_at, pause_id", (now,)).fetchall()]


def _continuing_in(conn: Any, frames: list[Mapping[str, Any]]) -> frozenset[str]:
    """The Frames whose Player reports playing Central's continuation past its plan (decision 0032)."""
    reports = frame_reports_in(conn)
    found = set()
    for row in frames:
        recorded = reports.get(row["device_id"]) if row["output_id"] is not None else None
        report = None if recorded is None else recorded.of(row["id"], row["generation"], row["output_id"])
        if report is not None and report.continuing_since is not None:
            found.add(row["id"])
    return frozenset(found)


def _previous_in(conn: Any, photos: Mapping[str, CurrentPhoto]) -> dict[str, str]:
    """Previous's photo of each Frame with a photo on screen: its newest shown photo before that one,
    neither that photo nor on the Never show list. One statement for the wall."""
    if not photos:
        return {}
    frame_ids = sorted(photos)
    rows = conn.execute(
        "SELECT f.frame_id, p.asset_id FROM unnest(%s::text[], %s::float8[], %s::text[]) AS f(frame_id, before, own)"
        " CROSS JOIN LATERAL (SELECT s.asset_id FROM shown_photos s WHERE s.frame_id = f.frame_id"
        "   AND s.starts_at < f.before AND s.asset_id <> f.own AND NOT EXISTS ("
        "     SELECT 1 FROM never_show n JOIN library_assets l USING (connection_ref, upstream_id)"
        "     WHERE l.asset_id = s.asset_id)"
        "   ORDER BY s.starts_at DESC, s.assignment_id DESC LIMIT 1) AS p",
        (frame_ids, [photos[f].start for f in frame_ids], [photos[f].asset_id for f in frame_ids])).fetchall()
    return {row["frame_id"]: row["asset_id"] for row in rows}


# --- Retention -----------------------------------------------------------------------------------

# Each statement is held to central/infra/batched_retention.py's contract: bounded (the oldest
# `batch_rows` keys from its index), idempotent, a whole batch. The cut is Central's clock, the clock
# `at`, `ends_at` and `ended_at` are on.
_RETENTION: Final[tuple[tuple[str, str], ...]] = (
    ("frame_skips",
     "WITH due AS (SELECT skip_id, at FROM frame_skips WHERE at < %(cut)s ORDER BY at LIMIT %(batch_rows)s), "
     "batch AS (SELECT * FROM due WHERE (SELECT count(*) FROM due) = %(batch_rows)s) "
     "DELETE FROM frame_skips s USING batch b WHERE s.skip_id = b.skip_id"),
    ("frame_pauses",
     "WITH due AS (SELECT pause_id FROM frame_pauses WHERE COALESCE(ended_at, ends_at) < %(cut)s "
     "ORDER BY COALESCE(ended_at, ends_at) LIMIT %(batch_rows)s), "
     "batch AS (SELECT * FROM due WHERE (SELECT count(*) FROM due) = %(batch_rows)s) "
     "DELETE FROM frame_pauses p USING batch b WHERE p.pause_id = b.pause_id"),
)


class WallActionRetention:
    """The scheduler's `wall-action-retention` step (central/app.py, every RETENTION_EVERY): every skip whose
    `at`, and every pause whose end (its Carry on, else its `ends_at`), is more than
    `ACTIONS_KEPT_SECONDS` before Central's now is deleted, in whole bounded batches through
    `drain`, outside the coordinator's locks. A skip or pause of the last day is never deleted; the
    Never show list is never trimmed (Show again removes an entry). `begin`: one transaction per batch."""

    def __init__(self, begin: Begin, clock: Clock, *, batch_rows: int = 100, batches: int = 4) -> None:
        if batch_rows < 1 or batches < 1:
            raise ValueError("batch_rows and batches must be >= 1")
        self.begin, self.clock, self.batch_rows, self.batches = begin, clock, batch_rows, batches

    def prune(self) -> dict[str, int]:
        """One pass: the rows deleted per table (every table present, 0 when nothing was due)."""
        cut = self.clock.utc() - ACTIONS_KEPT_SECONDS
        return {table: drain(self.begin, statement, {"cut": cut}, batch_rows=self.batch_rows, batches=self.batches)
                for table, statement in _RETENTION}


def presented_in(conn: Any, assignment_ids: list[str]) -> frozenset[str]:
    """Which of the layers their Player reported on screen (shown history's `shown_photos`)."""
    if not assignment_ids:
        return frozenset()
    return frozenset(row["assignment_id"] for row in conn.execute(
        "SELECT assignment_id FROM shown_photos WHERE assignment_id = ANY(%s)", (assignment_ids,)).fetchall())


__all__ = ["ACTIONS_KEPT_SECONDS", "PgWallActions", "WallActionRetention", "presented_in"]
