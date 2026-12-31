"""Display setup's repository (decision 0041; migration 143): the tables `display_setup_runs`,
`display_found`, `lamp_tables`, `daylight_samples` and `camera_corrections`, read and written here
alone. The correction itself is part of the Display's picture (central/infra/picture_columns.py) and
goes through the picture session like every other picture edit.

- A run is opened for a Frame's live picture session (`open_run`): one open run per Display (the
  partial unique index), refused while another is open.
- Its progress is written as it goes (`progress`): its state, each step's record and, once the
  measured steps are done, what it found (`result`). The house's facts are kept at once: each lamp's
  table at that Frame, the daylight samples, a display model's camera correction.
- The Display's Found records are written only when the person keeps the result (`keep`, after the
  picture's Done); Revert (`revert`) leaves them as they were.
- The lamp asks a run holds now (`set_lamp_asks`) are served as Central's hub state `lamp-asks`
  (`lamp_asks_now`); each write NOTIFYs DISPLAY_SETUP_CHANNEL so the hub session puts it at once.
- At startup, a run left open by a Central that stopped is failed (`fail_orphans`): a run lives in
  the process that started it.
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

from psycopg.types.json import Jsonb

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.display_setup.model import (
    LAMP_PART_PREFIX,
    Against,
    DaylightSample,
    Found,
    How,
    LampTable,
    RunState,
    StepRecord,
    found_json,
    found_of,
    lamp_json,
    sample_json,
    sample_of,
    step_json,
    step_of,
)
from central.display_setup.run import STEPS, RunResult
from central.display_setup.status import setup_status
from central.display_setup.views import (
    DisplaySetupView,
    found_views,
    meter_view,
    run_view,
    status_view,
)
from central.displays.ports import DisplayRefused
from central.infra.display_store import SEEN_DISPLAY_JOIN
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.frame_setup_rows import NEEDS_LAMPS
from central.infra.lamp_tables import lamp_tables_in
from central.infra.light_sensor_judge import HOST_LINE
from central.infra.node_link_latest import latest_values_in
from central.infra.room_light_store import responses_changing_in
from central.infra.transactions import PgTransaction
from contracts.central_api import LAMP_ASK_SECONDS, LampAsk, LampAsks
from contracts.meter import METER_KEY, MeterReading, decode_meter_reading

DISPLAY_SETUP_CHANNEL: Final = "photo_wall_display_setup"   # payload: empty
DAYLIGHT_SAMPLES_KEPT: Final = 2000                          # per Frame, the newest
_CLOCK: Final = DatabaseTransactionClock()
_OPEN: Final = ("running", "waiting-for-person")


@dataclass(frozen=True)
class OpenedRun:
    """What a new run starts from (central/display_setup/run.py RunStart's facts)."""
    run_id: UUID
    frame_id: str
    display_id: UUID
    display_model: str
    daylight_before: tuple[DaylightSample, ...]
    camera_correction: tuple[tuple[float, ...], ...] | None


@dataclass(frozen=True)
class StoredRun:
    run_id: UUID
    frame_id: str
    display_id: UUID
    session_id: UUID
    state: str
    steps: tuple[StepRecord, ...]
    found: Mapping[str, Found]
    failure: str | None
    started_at: float
    ended_at: float | None
    card_cells: tuple[int, ...]


def model_of(maker: str, product: int) -> str:
    return f"{maker}:{product}"


def _notify_in(conn: Any) -> None:
    conn.execute("SELECT pg_notify(%s, '')", (DISPLAY_SETUP_CHANNEL,))


def _run_of(row: Mapping[str, Any]) -> StoredRun:
    result = row["result"] or {}
    return StoredRun(run_id=row["run_id"], frame_id=row["frame_id"], display_id=row["display_id"],
                     session_id=row["session_id"], state=row["state"],
                     steps=tuple(step_of(step) for step in row["steps"]),
                     found={part: found_of(value) for part, value in (result.get("found") or {}).items()},
                     failure=row["failure"], started_at=float(row["started_at"]),
                     ended_at=None if row["ended_at"] is None else float(row["ended_at"]),
                     card_cells=tuple(row["card_cells"]))


class PgDisplaySetup:
    """The repository (module rules)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    # ---- runs ----

    def open_run(self, frame_id: str, session_id: UUID, card_cells: Sequence[int], *, by: Actor) -> OpenedRun:
        """A new run on the Frame's Display, for its live session `session_id`. DisplayRefused:
        unknown_frame 404; no_display, session_not_live, run_open, lamps_busy 409. Takes the house's lock:
        a setup by eye asks for the lamps under it."""
        with self._db.transaction() as conn:
            PgHouseLock().changing_within(PgTransaction(conn))
            frame = conn.execute(
                "SELECT f.id, d.id AS display_id, d.maker, d.product, d.picture_session FROM frames f "  # noqa: S608
                f"{SEEN_DISPLAY_JOIN} LEFT JOIN displays d ON d.id=seen.display_id WHERE f.id=%s",
                (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            if frame["display_id"] is None:
                raise DisplayRefused("no_display", 409)
            if conn.execute("SELECT 1 FROM display_setup_runs WHERE display_id=%s AND state = ANY(%s)",
                            (frame["display_id"], list(_OPEN))).fetchone() is not None:
                raise DisplayRefused("run_open", 409)
            if conn.execute(f"SELECT 1 FROM frame_setup_sittings WHERE {NEEDS_LAMPS} AND lease_until > %s"  # noqa: S608
                           ,
                            (_CLOCK.now_in(conn),)).fetchone() is not None:
                raise DisplayRefused("lamps_busy", 409)
            session = frame["picture_session"]
            if session is None or session.get("id") != str(session_id):
                raise DisplayRefused("session_not_live", 409)
            now = _CLOCK.now_in(conn)
            run_id = uuid.uuid4()
            conn.execute(
                "INSERT INTO display_setup_runs (run_id, frame_id, display_id, session_id, state, steps,"
                " card_cells, started_at, started_by) VALUES (%s, %s, %s, %s, 'running', %s, %s, %s, %s)",
                (run_id, frame_id, frame["display_id"], session_id,
                 Jsonb([{"step": step.value, "state": "waiting", "outcome": None, "numbers": {}} for step in STEPS]),
                 list(card_cells), now, by))
            samples = tuple(sample_of(row["sample"]) for row in conn.execute(
                "SELECT sample FROM daylight_samples WHERE frame_id=%s ORDER BY at", (frame_id,)).fetchall())
            correction = conn.execute("SELECT matrix FROM camera_corrections WHERE maker=%s AND product=%s",
                                      (frame["maker"], frame["product"])).fetchone()
        return OpenedRun(run_id=run_id, frame_id=frame_id, display_id=frame["display_id"],
                         display_model=model_of(frame["maker"], frame["product"]), daylight_before=samples,
                         camera_correction=None if correction is None else tuple(
                             tuple(float(v) for v in row) for row in correction["matrix"]))

    def progress(self, run_id: UUID, result: RunResult) -> None:
        """The run as it stands. Once the measured steps end (any state but running), the house's
        facts it found are kept at once (module rules)."""
        state = result.state.value
        ended = result.state is not RunState.RUNNING
        payload = {"found": {part: found_json(found) for part, found in result.found.items()},
                   "light": None if result.light is None else {"matched_lux": result.light.matched_lux,
                                                                "black": result.light.black}}
        with self._db.transaction() as conn:
            row = conn.execute("SELECT frame_id, display_id, state FROM display_setup_runs WHERE run_id=%s FOR UPDATE",
                               (run_id,)).fetchone()
            if row is None or row["state"] not in _OPEN:
                return
            now = _CLOCK.now_in(conn)
            conn.execute(
                "UPDATE display_setup_runs SET state=%s, steps=%s, result=%s, failure=%s, ended_at=%s"
                " WHERE run_id=%s",
                (state, Jsonb([step_json(record) for record in result.steps.values()]), Jsonb(payload),
                 result.failure, now if result.state in (RunState.STOPPED, RunState.FAILED) else None, run_id))
            if ended:
                self._keep_house_in(conn, row["frame_id"], row["display_id"], run_id, result, now)

    @staticmethod
    def _keep_house_in(conn: Any, frame_id: str, display_id: UUID, run_id: UUID, result: RunResult,
                       now: float) -> None:
        def write_tables() -> None:
            for light_id, table in result.lamp_tables.items():
                conn.execute(
                    "INSERT INTO lamp_tables (frame_id, light_id, lamp, run_id, at) VALUES (%s, %s, %s, %s, %s)"
                    " ON CONFLICT (frame_id, light_id) DO UPDATE SET lamp=EXCLUDED.lamp, run_id=EXCLUDED.run_id,"
                    " at=EXCLUDED.at", (frame_id, light_id, Jsonb(lamp_json(table)), run_id, now))
        if result.lamp_tables:   # the room-lights document reads them: its change rises with them
            responses_changing_in(conn, PgHouseLock(), write_tables, by="central")
        known = {round(float(r["at"]), 3) for r in conn.execute(
            "SELECT (sample->>'at')::float AS at FROM daylight_samples WHERE frame_id=%s", (frame_id,)).fetchall()}
        for sample in result.daylight_samples:
            if round(sample.at, 3) not in known:
                conn.execute("INSERT INTO daylight_samples (frame_id, sample, at) VALUES (%s, %s, %s)",
                             (frame_id, Jsonb(sample_json(sample)), sample.at))
        conn.execute(
            "DELETE FROM daylight_samples WHERE frame_id=%s AND id NOT IN"
            " (SELECT id FROM daylight_samples WHERE frame_id=%s ORDER BY at DESC LIMIT %s)",
            (frame_id, frame_id, DAYLIGHT_SAMPLES_KEPT))
        if result.camera_correction is not None:
            display = conn.execute("SELECT maker, product FROM displays WHERE id=%s", (display_id,)).fetchone()
            if display is not None:
                conn.execute(
                    "INSERT INTO camera_corrections (maker, product, matrix, run_id, at) VALUES (%s, %s, %s, %s, %s)"
                    " ON CONFLICT (maker, product) DO UPDATE SET matrix=EXCLUDED.matrix, run_id=EXCLUDED.run_id,"
                    " at=EXCLUDED.at",
                    (display["maker"], display["product"], Jsonb([list(row) for row in result.camera_correction]),
                     run_id, now))
        # The house's parts (lamps, daylight, the lamps together) are the house's, kept at once.
        for part, found in result.found.items():
            if part.startswith(LAMP_PART_PREFIX) or part in ("daylight", "room"):
                _write_found_in(conn, display_id, part, found)

    def keep(self, run_id: UUID, *, shadows_judged: bool = True) -> None:
        """The person kept the result (after the picture's Done): the Display's Found records, and
        the shadows as the person judged them during Check.
        DisplayRefused: unknown_run 404, run_not_waiting 409."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT * FROM display_setup_runs WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
            if row is None:
                raise DisplayRefused("unknown_run", 404)
            if row["state"] != "waiting-for-person":
                raise DisplayRefused("run_not_waiting", 409)
            run = _run_of(row)
            now = _CLOCK.now_in(conn)
            for part, found in run.found.items():
                if not (part.startswith(LAMP_PART_PREFIX) or part in ("daylight", "room")):
                    _write_found_in(conn, run.display_id, part, found)
            if shadows_judged:
                _write_found_in(conn, run.display_id, "shadows", Found(
                    how=How.BY_EYE, against=Against.PERSON, spread=None, run=run_id, at=now))
            conn.execute("UPDATE display_setup_runs SET state='done', ended_at=%s WHERE run_id=%s", (now, run_id))

    def end(self, run_id: UUID, state: str, failure: str | None = None) -> None:
        """A run ended without keeping: 'reverted', 'stopped' or 'failed'. Nothing it found for the
        Display is written; an ended run stays as it is."""
        with self._db.transaction() as conn:
            now = _CLOCK.now_in(conn)
            conn.execute("UPDATE display_setup_runs SET state=%s, failure=COALESCE(%s, failure), ended_at=%s,"
                         " lamp_asks=NULL WHERE run_id=%s AND state = ANY(%s)",
                         (state, failure, now, run_id, list(_OPEN)))
            _notify_in(conn)

    def fail_orphans(self) -> int:
        """Every open run failed ('central_stopped'): runs live in the process that started them."""
        with self._db.transaction() as conn:
            now = _CLOCK.now_in(conn)
            count = conn.execute("UPDATE display_setup_runs SET state='failed', failure='central_stopped',"
                                 " ended_at=%s, lamp_asks=NULL WHERE state = ANY(%s)", (now, list(_OPEN))).rowcount
            _notify_in(conn)
        return int(count or 0)

    def run(self, run_id: UUID) -> StoredRun | None:
        with self._db.read_snapshot() as conn:
            row = conn.execute("SELECT * FROM display_setup_runs WHERE run_id=%s", (run_id,)).fetchone()
        return None if row is None else _run_of(row)

    def latest_run(self, frame_id: str) -> StoredRun | None:
        with self._db.read_snapshot() as conn:
            row = conn.execute("SELECT * FROM display_setup_runs WHERE frame_id=%s ORDER BY started_at DESC LIMIT 1",
                               (frame_id,)).fetchone()
        return None if row is None else _run_of(row)

    def view(self, frame_id: str) -> DisplaySetupView:
        """The Frame's setup: its Display's records and status, the newest run, the meter now.
        DisplayRefused: unknown_frame 404."""
        with self._db.read_snapshot() as conn:
            frame = conn.execute(f"SELECT seen.display_id FROM frames f {SEEN_DISPLAY_JOIN} WHERE f.id=%s",  # noqa: S608
                                 (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            display_id = frame["display_id"]
            found = {} if display_id is None else found_in(conn, display_id)
            row = conn.execute("SELECT * FROM display_setup_runs WHERE frame_id=%s ORDER BY started_at DESC LIMIT 1",
                               (frame_id,)).fetchone()
            newest = newest_meter_in(conn)
        run = None if row is None else _run_of(row)
        return DisplaySetupView(
            frame_id=frame_id, display_id=display_id,
            meter=None if newest is None else meter_view(*newest),
            run=None if run is None else run_view(run.run_id, run.state, run.steps, run.failure, run.started_at,
                                                  run.ended_at, run.card_cells, run.session_id),
            status=status_view(setup_status(found)), found=found_views(found))

    # ---- found records ----

    def found(self, display_id: UUID) -> dict[str, Found]:
        with self._db.read_snapshot() as conn:
            return found_in(conn, display_id)

    def lamp_tables(self, frame_id: str) -> dict[str, LampTable]:
        with self._db.read_snapshot() as conn:
            return lamp_tables_in(conn, frame_id)

    # ---- lamp asks ----

    def set_lamp_asks(self, run_id: UUID, levels: Mapping[str, float] | None) -> None:
        """The run's asks now by entity id (percent, 0 off), or None for none; NOTIFY at commit."""
        with self._db.transaction() as conn:
            asks = None
            if levels:
                asks = {"lamps": [{"entity_id": entity, "on": level > 0,
                                   "brightness_percent": max(1, min(100, round(level))) if level > 0 else None}
                                  for entity, level in sorted(levels.items())],
                        "put_at": _CLOCK.now_in(conn)}
            conn.execute("UPDATE display_setup_runs SET lamp_asks=%s WHERE run_id=%s",
                         (None if asks is None else Jsonb(asks), run_id))
            _notify_in(conn)

    def lamp_asks_now(self) -> LampAsks:
        """Central's `lamp-asks` value: the open run's asks, lapsing LAMP_ASK_SECONDS after they
        were put (a run puts them again sooner); or the setup by eye's (decision 0048), lapsing with its
        lease. One of them at a time holds the house's lamps (`lamps_busy`)."""
        with self._db.read_snapshot() as conn:
            row = conn.execute("SELECT run_id, lamp_asks FROM display_setup_runs WHERE lamp_asks IS NOT NULL"
                               " AND state = ANY(%s) ORDER BY started_at DESC LIMIT 1", (list(_OPEN),)).fetchone()
            sitting = conn.execute("SELECT sitting_id, lamp_asks, lease_until FROM frame_setup_sittings"
                                   " WHERE lamp_asks IS NOT NULL AND lease_until > %s ORDER BY lamps_at DESC LIMIT 1",
                                   (_CLOCK.now_in(conn),)).fetchone() if row is None else None
        if sitting is not None:
            return LampAsks(run=str(sitting["sitting_id"]), until=int(sitting["lease_until"]),
                            lamps=tuple(LampAsk(**lamp) for lamp in sitting["lamp_asks"]))
        if row is None:
            return LampAsks()
        asks = row["lamp_asks"]
        return LampAsks(run=str(row["run_id"]), until=int(float(asks["put_at"]) + LAMP_ASK_SECONDS),
                        lamps=tuple(LampAsk(**lamp) for lamp in asks["lamps"]))


def newest_meter_in(conn: Any) -> tuple[str, float, MeterReading] | None:
    """(device id, when Central recorded it, the reading) of the newest meter reading any Node
    states; None when none does (or none decodes)."""
    newest = None
    for latest in latest_values_in(conn, HOST_LINE, METER_KEY, of_players=False):
        reading = latest.decoded(decode_meter_reading, "meter")
        if reading is not None and (newest is None or latest.recorded_at > newest[1]):
            newest = (latest.device_id, latest.recorded_at, reading)
    return newest


def _write_found_in(conn: Any, display_id: UUID, part: str, found: Found) -> None:
    value = found_json(found)
    conn.execute(
        "INSERT INTO display_found (display_id, part, how, against, spread, run_id, at, note)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (display_id, part) DO UPDATE SET how=EXCLUDED.how,"
        " against=EXCLUDED.against, spread=EXCLUDED.spread, run_id=EXCLUDED.run_id, at=EXCLUDED.at,"
        " note=EXCLUDED.note",
        (display_id, part, value["how"], value["against"], value["spread"], found.run, value["at"], value["note"]))


def forget_measured_correction_in(conn: Any, display_id: UUID) -> None:
    """The Display's correction was found again by eye: it is no longer what a meter found."""
    conn.execute("DELETE FROM display_found WHERE display_id=%s AND part IN ('tone', 'colour')", (display_id,))


def found_in(conn: Any, display_id: UUID) -> dict[str, Found]:
    return {row["part"]: found_of({**row, "run": row["run_id"]}) for row in conn.execute(
        "SELECT part, how, against, spread, run_id, at, note FROM display_found WHERE display_id=%s",
        (display_id,)).fetchall()}


def daylight_samples_in(conn: Any, frame_id: str) -> tuple[DaylightSample, ...]:
    return tuple(sample_of(row["sample"]) for row in conn.execute(
        "SELECT sample FROM daylight_samples WHERE frame_id=%s ORDER BY at", (frame_id,)).fetchall())


__all__ = ["DAYLIGHT_SAMPLES_KEPT", "DISPLAY_SETUP_CHANNEL", "OpenedRun", "PgDisplaySetup", "StoredRun",
           "daylight_samples_in", "forget_measured_correction_in", "found_in", "lamp_tables_in", "model_of", "newest_meter_in"]
