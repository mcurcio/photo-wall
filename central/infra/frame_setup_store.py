"""Setting up a Frame by eye, over PostgreSQL (decision 0048; migrations 144, 176, 177): the one writer of
`setup_matches`, `frame_setup_sittings`, `frame_holds`, `frame_setup_choices`, `frame_setup_said` and `lamp_dimming`.

`central/frame_setup/` decides everything: this module reads the house as the flow sees it
(`house_in`), runs the step, and applies what it says in one transaction:

1. **Matches** are appended, or withdrawn (Undo), never edited.
2. **Values** are worked out again from every standing match and written to their owners, each only when
   it changed: the Display's light and correction (`write_picture`, kept-set-up), the Frame's lights
   (`Registry.commit_setup_lights_in`, through the Frame-lighting check), the lamps' dimming. A lamp dims
   the same wherever it is seen, so when that changed every other Frame set up by eye is worked out again.
3. **The sitting** is written with its drawing and lamp asks, or ended: its row stays and says how. The bound Node's document
   source is woken for the drawing; the hub session for the lamps.

Locks, in order: the runtime locks (a Position write's), the house's (exclusive: room lights and
dimming), the Frame's row (a picture session's opening takes it too), the sitting's, then the others. The lease is LEASE_SECONDS from the last answer or the open page's last word
(`here`); a lapsed sitting asks for nothing (its drawing and lamps are read against its lease), and its
row is replaced by the next opening.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, get_args
from uuid import UUID

from psycopg.types.json import Jsonb

from central.actor import Actor
from central.db import Database, DatabaseTransactionClock
from central.display_setup.daylight import sun_position
from central.displays.model import frame_region
from central.displays.picture_history import set_up_record
from central.displays.ports import DisplayRefused
from central.frame_lighting.model import FrameLightingRefused
from central.frame_lighting.ports import FrameLightingCheck
from central.frame_setup.facts import facts, fixed_light, modelled_light
from central.frame_setup.flow import (
    Outcome,
    SetupRefused,
    Sitting,
    answered,
    as_asked,
    drawing_of,
    opened,
    refreshed,
)
from central.frame_setup.model import (
    House,
    HouseLight,
    Kind,
    LightChanges,
    LineSaid,
    Screen,
    SettingsSeen,
)
from central.frame_setup.setup_file import SetupFile
from central.frame_setup.tools import Ask, ToolId
from central.frame_setup.views import (
    ClosedBy,
    ClosedView,
    HoldChange,
    LightChangesChange,
    SetupAnswer,
    SetupOpen,
    SetupRefusal,
    SetupView,
    ended_view,
    no_display_view,
    setup_view,
    sitting_view,
)
from central.frame_setup.work_out import MODELLED, Worked, software_trimmed, work_out
from central.infra.display_setup_store import DISPLAY_SETUP_CHANNEL, forget_measured_correction_in
from central.infra.display_store import (
    SCREEN_COLUMNS,
    SCREEN_JOIN,
    frame_display_mm,
    frame_screen_px,
    picture_session,
    stored_picture_report,
    write_picture,
)
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.frame_setup_rows import (
    NEEDS_LAMPS,
    SITTING_LIVE,
    MadeWith,
    append_matches_in,
    begun_frames_in,
    dimming_elsewhere_in,
    matches_in,
    setup_hold,
    sitting_open_in,
)
from central.infra.house_store import house_time_in
from central.infra.lamp_tables import dimming_changed_in, measured_responses_in, write_dimming_in
from central.infra.output_wakes import notify_node_in
from central.infra.picture_columns import PICTURE_COLUMNS, stored_picture
from central.infra.room_light_rows import lights_of, setup_in
from central.infra.room_light_store import (
    add_daylight_in,
    clock_in,
    facts_in,
    responses_changing_in,
)
from central.infra.transactions import PgTransaction
from central.registry import Registry
from central.room_light.model import (
    BulbColour,
    FixedLight,
    MeasuredLight,
    ReportedLight,
    RoomLight,
    RoomLightId,
    SensedColour,
)
from central.room_light.policy import entry_of
from central.transaction_locks import acquire_runtime_locks
from contracts.central_api import LAMP_ASKS_MAX
from contracts.display_correction import IDENTITY_CORRECTION
from contracts.frame_lighting import FrameLighting
from contracts.house_time import HouseTime, SunAt
from contracts.light_physics import colour_light
from contracts.models import Calibration
from contracts.node_picture import NEUTRAL_SOFTWARE, TEST_PATTERN_SECONDS, SignalRange
from contracts.room_light import Dimmer, FixedEntry, Measured, MeasuredEntry, ReportedEntry
from contracts.tuning import TestPattern
from rules.house_time import house_date, moment

LEASE_SECONDS: Final = float(TEST_PATTERN_SECONDS)
CLOSED_SAID_SECONDS: Final = 86400.0        # how long the list says that a tool closed by itself
RENEW_SECONDS: Final = 60.0             # the open page renews the lease this long after its last renewal
ASK_AGAIN_SECONDS: Final = 240.0        # the Pi ends a test picture LEASE_SECONDS after its ask: asked again sooner
LAMPS_LATE_SECONDS: Final = 30.0        # a lamp that is not as asked by now is named
PICTURE_LATE_SECONDS: Final = 15.0      # a picture the Pi has not shown by now is named
LAMP_DOMAINS: Final = ("light", "switch")
_CLOCK: Final = DatabaseTransactionClock()

_FRAME: Final = (
    f"SELECT f.id, f.name, f.device_id, f.output_id, f.calibration, f.lighting, f.turn, d.id AS d_id, "  # noqa: S608
    f"d.name AS display_name, {PICTURE_COLUMNS}, {SCREEN_COLUMNS}, d.id AS session_display_id, d.picture_session, "
    "seen.picture_report, fh.brighter AS hold_brighter, fh.warmer AS hold_warmer, fh.until AS hold_until, "
    "fc.light_changes, fs.lines AS said FROM frames f "
    f"{SCREEN_JOIN} LEFT JOIN frame_holds fh ON fh.frame_id=f.id LEFT JOIN frame_setup_choices fc ON fc.frame_id=f.id "
    "LEFT JOIN frame_setup_said fs ON fs.frame_id=f.id AND fs.display_id=d.id WHERE f.id=%s")


@dataclass(frozen=True)
class _Row:
    """A sitting as stored."""
    sitting_id: UUID
    sitting: Sitting
    sequence: int
    lease_until: float
    drawing: tuple[tuple[int, ...], ...] | None
    ask: int
    asked_at: float
    lamp_asks: list[dict[str, Any]] | None
    lamps_at: float


class PgFrameSetup:
    """The repository (module rules). `lamps_source`, `daylight_source`: the room-light sources Home
    Assistant's lights and the modelled daylight are named under. `daylight`: records the modelled
    daylight now, called after a commit that changed it. `file`: the setup file in use; `version`: Central's,
    kept with each match."""

    def __init__(self, db: Database, registry: Registry, *, lighting: FrameLightingCheck, lamps_source: str,
                 daylight_source: str, daylight: Callable[[], object], file: SetupFile, version: str) -> None:
        self._db = db
        self._registry = registry
        self._lighting = lighting
        self._lamps_source = lamps_source
        self._daylight_source = daylight_source
        self._daylight = daylight
        self._file = file
        self._version = version

    # ---- what the console asks ----

    def view(self, frame_id: str) -> SetupView:
        """The Frame's setup now. DisplayRefused: unknown_frame 404."""
        with self._db.read_snapshot() as conn:
            frame = self._frame_in(conn, frame_id)
            return self._read_in(conn, frame)

    def _read_in(self, conn: Any, frame: Mapping[str, Any], *, stopped: bool = False) -> SetupView:
        now = _CLOCK.now_in(conn)
        if not _has_screen(frame):
            return no_display_view(frame["id"])
        return self._view(conn, frame, self._house_in(conn, frame, now), _sitting_in(conn, frame, now), "stopped" if stopped else None)

    def open(self, frame_id: str, request: SetupOpen, *, by: Actor) -> SetupView:
        """Open a tool, in place of the one under way at the Frame. DisplayRefused: unknown_frame 404;
        frame_unbound, no_display, session_open, trial_open, lamps_busy and the flow's own 409."""
        with self._db.transaction() as conn:
            frame, house = self._begin_in(conn, frame_id)
            session = picture_session(frame)
            if session is not None and session.lease.live(house.now):
                raise DisplayRefused(SetupRefusal.SESSION_OPEN, 409)
            if conn.execute("SELECT 1 FROM frame_trials WHERE frame_id=%s AND state='active' AND expires_at > %s "
                            "AND hard_expires_at > %s", (frame_id, house.now, house.now)).fetchone() is not None:
                raise DisplayRefused(SetupRefusal.TRIAL_OPEN, 409)
            before = _sitting_in(conn, frame, house.now)
            conn.execute("DELETE FROM frame_holds WHERE frame_id=%s", (frame_id,))
            began = None if before is None else before.sitting.began        # its lamps still stand where it set them
            row = _Row(uuid.uuid4(), Sitting(tool=request.tool, ask=Ask.FIRST), 0, 0.0, None,
                       max(int(house.now), 0 if before is None else before.ask + 1), house.now,
                       None if before is None else before.lamp_asks, house.now)
            view = self._apply_in(conn, frame, house, row, _step(lambda: opened(request.tool, house, began=began)), by=by)
        self._daylight()
        return view

    def answer(self, frame_id: str, request: SetupAnswer, *, by: Actor) -> SetupView:
        """One answer. DisplayRefused: unknown_frame 404; setup_ended 410 (another sitting, or its lease
        ran out); stale_sequence, lamps_busy and the flow's own 409."""
        with self._db.transaction() as conn:
            frame, house = self._begin_in(conn, frame_id)
            row = _sitting_in(conn, frame, house.now)
            if row is None or row.sitting_id != request.sitting_id:
                raise DisplayRefused(SetupRefusal.SETUP_ENDED, 410)
            if row.sequence != request.sequence:
                raise DisplayRefused(SetupRefusal.STALE_SEQUENCE, 409)
            outcome = _step(lambda: answered(row.sitting, request.answer, house))
            if any(isinstance(one, SettingsSeen) for one in outcome.keep):      # handed in: kept with the matches now
                conn.execute("UPDATE frame_setup_said SET lines=lines - %s::text[], changed_at=%s, changed_by=%s "
                             "WHERE frame_id=%s AND display_id=%s",
                             (list(request.answer.lines), house.now, by, frame_id, frame["d_id"]))
            view = self._apply_in(conn, frame, house, row, outcome, by=by)
            by_day = any(one.kind == Kind.DAYLIGHT for one in outcome.keep)
        if by_day:
            self._daylight()
        return view

    def here(self, frame_id: str, sitting_id: UUID, *, by: Actor) -> SetupView:
        """The open page, each second: the setup as it stands, its lease renewed when due and what time
        alone changes changed (no answer: the ask keeps its sequence). A sitting that ended reads as
        none; one whose display went away ends."""
        with self._db.transaction() as conn:
            _hold_sitting_in(conn, frame_id)
            frame = self._frame_in(conn, frame_id)
            now = _CLOCK.now_in(conn)
            if conn.execute("SELECT 1 FROM frame_setup_sittings WHERE frame_id=%s AND sitting_id=%s "
                            "AND display_id IS DISTINCT FROM %s", (frame_id, sitting_id, frame["d_id"])).fetchone() is not None:
                _end_in(conn, frame, "display-gone", sitting_id, now=now, by=by)
            if not _has_screen(frame):
                return no_display_view(frame_id)
            house = self._house_in(conn, frame, now)
            row = _sitting_in(conn, frame, now)
            if row is not None and row.sitting_id == sitting_id:
                sitting = refreshed(row.sitting, now)
                if sitting != row.sitting or row.lease_until - now <= LEASE_SECONDS - RENEW_SECONDS:
                    row = self._put_in(conn, frame, house, row, sitting, sequence=row.sequence, by=by)
            return self._view(conn, frame, house, row, None)

    def stop(self, frame_id: str, sitting_id: UUID, *, left: bool = False, by: Actor) -> SetupView:
        """The tool ends where it is: what was matched is kept. `left`: its page was left, nobody pressed Stop."""
        with self._db.transaction() as conn:
            frame = self._frame_in(conn, frame_id)
            _hold_sitting_in(conn, frame_id)
            _end_in(conn, frame, "left" if left else "stopped", sitting_id, now=_CLOCK.now_in(conn), by=by)
        with self._db.read_snapshot() as conn:              # apart: nothing the view meets brings the sitting back
            return self._read_in(conn, self._frame_in(conn, frame_id), stopped=True)

    def hold(self, frame_id: str, change: HoldChange, *, by: Actor) -> SetupView:
        """"Just for now", until the next sunrise or sunset (12 hours where the house has no place).
        DisplayRefused: unknown_frame 404; no_display, no_screen, setup_open 409."""
        with self._db.transaction() as conn:
            frame = self._frame_in(conn, frame_id, lock=True)
            if frame["d_id"] is None:
                raise DisplayRefused(SetupRefusal.NO_DISPLAY, 409)
            now = _CLOCK.now_in(conn)
            if sitting_open_in(conn, now=now, frame_id=frame_id):
                raise DisplayRefused(SetupRefusal.SETUP_OPEN, 409)
            if change.brighter == 0 and change.warmer == 0:
                conn.execute("DELETE FROM frame_holds WHERE frame_id=%s", (frame_id,))
            else:
                conn.execute(
                    "INSERT INTO frame_holds (frame_id, brighter, warmer, until, created_at, created_by, changed_at, "
                    "changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (frame_id) DO UPDATE SET "
                    "brighter=EXCLUDED.brighter, warmer=EXCLUDED.warmer, until=EXCLUDED.until, "
                    "changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
                    (frame_id, change.brighter, change.warmer, hold_end(house_time_in(conn), now), now, by, now, by))
            _wake_in(conn, frame["device_id"], lamps=False)
            frame = self._frame_in(conn, frame_id)
            return self._view(conn, frame, self._house_in(conn, frame, now), _sitting_in(conn, frame, now), None)

    def choose_light_changes(self, frame_id: str, change: LightChangesChange, *, by: Actor) -> SetupView:
        """What a lamp that changes does to a card match at this Frame, the one under way from its next answer.
        DisplayRefused: unknown_frame 404."""
        with self._db.transaction() as conn:
            self._frame_in(conn, frame_id, lock=True)
            _choose_light_changes_in(conn, frame_id, change.light_changes, now=_CLOCK.now_in(conn), by=by)
            return self._read_in(conn, self._frame_in(conn, frame_id))

    def say(self, frame_id: str, control: str, said: LineSaid, *, by: Actor) -> SetupView:
        """What is said of one line of the TV's checklist, kept until the list is handed in. DisplayRefused:
        unknown_frame 404; no_display, not_an_answer (no such line) 409."""
        with self._db.transaction() as conn:
            frame = self._frame_in(conn, frame_id, lock=True)
            if frame["d_id"] is None:
                raise DisplayRefused(SetupRefusal.NO_DISPLAY, 409)
            if all(line.control != control for line in self._file.checklist):
                raise DisplayRefused(SetupRefusal.NOT_AN_ANSWER, 409)
            now = _CLOCK.now_in(conn)
            conn.execute(
                "INSERT INTO frame_setup_said (frame_id, display_id, lines, created_at, created_by, changed_at, changed_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (frame_id, display_id) DO UPDATE SET "
                "lines=frame_setup_said.lines || EXCLUDED.lines, changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
                (frame_id, frame["d_id"], Jsonb({control: said}), now, by, now, by))
            return self._read_in(conn, self._frame_in(conn, frame_id))

    def worked_in(self, conn: Any, frame_id: str) -> Worked | None:
        """The Frame's values as its standing matches make them; None before a setup, or with no display."""
        frame = self._frame_in(conn, frame_id)
        if frame["d_id"] is None:
            return None
        return facts(self._house_in(conn, frame, _CLOCK.now_in(conn))).worked

    # ---- a step ----

    def _begin_in(self, conn: Any, frame_id: str) -> tuple[Mapping[str, Any], House]:
        """The locks a step takes (module rules), then the Frame and the house."""
        acquire_runtime_locks(conn)
        PgHouseLock().changing_within(PgTransaction(conn))
        frame = self._frame_in(conn, frame_id, lock=True)
        _hold_sitting_in(conn, frame_id)
        if frame["device_id"] is None:
            raise DisplayRefused(SetupRefusal.FRAME_UNBOUND, 409)
        if frame["d_id"] is None:
            raise DisplayRefused(SetupRefusal.NO_DISPLAY, 409)
        return frame, self._house_in(conn, frame, _CLOCK.now_in(conn))

    def _apply_in(self, conn: Any, frame: Mapping[str, Any], house: House, row: _Row, outcome: Outcome, *,
                  by: Actor) -> SetupView:
        frame_id, display_id = frame["id"], frame["d_id"]
        if outcome.undo:
            _withdraw_newest_in(conn, frame_id, row.sitting_id, now=house.now, by=by)
        if outcome.keep:
            append_matches_in(conn, frame_id, display_id, outcome.keep, now=house.now, by=by, made_with=MadeWith(
                row.sitting_id, row.sitting.tool, self._version, self._file.number))
        if outcome.light_changes is not None:
            _choose_light_changes_in(conn, frame_id, outcome.light_changes, now=house.now, by=by)
        self._write_values_in(conn, frame, house, outcome, by=by)
        frame = self._frame_in(conn, frame_id)
        house = self._house_in(conn, frame, house.now)
        if outcome.sitting is None:
            _end_in(conn, frame, outcome.ended or "done", row.sitting_id, now=house.now, by=by)
            return self._view(conn, frame, house, None, outcome.ended, tool=row.sitting.tool)
        return self._view(conn, frame, house, self._put_in(
            conn, frame, house, row, outcome.sitting, sequence=row.sequence + 1, by=by), None)

    def _write_values_in(self, conn: Any, frame: Mapping[str, Any], house: House, outcome: Outcome, *, by: Actor) -> None:
        """Every value worked out again and written where it changed (module rules, 2)."""
        if not (outcome.keep or outcome.undo or outcome.neutral or outcome.signal_range):
            return
        dimming = self._work_out_in(conn, frame, house, outcome, by=by)
        powers = {} if dimming is None else {
            light.light: dimming[light.bulb] for light in house.lights.values() if light.bulb in dimming}
        if dimming is not None and dimming_changed_in(conn, powers):
            responses_changing_in(conn, PgHouseLock(), lambda: write_dimming_in(conn, powers, now=house.now, by=by), by=by)
            for other in begun_frames_in(conn, but=frame["id"]):
                seen = self._frame_in(conn, other)
                if _has_screen(seen):
                    try:
                        self._work_out_in(conn, seen, self._house_in(conn, seen, house.now), Outcome(None), by=by)
                    except DisplayRefused:      # lights it can't take now: its next match works them out
                        continue

    def _work_out_in(self, conn: Any, frame: Mapping[str, Any], house: House, outcome: Outcome, *,
                     by: Actor) -> Mapping[str, float] | None:
        """The Frame's own values from its standing matches, written where they changed; how each kind of
        bulb dims. None: nothing is known yet."""
        frame_id, display_id, stored = frame["id"], frame["d_id"], stored_picture(frame)
        matches, was = matches_in(conn, frame_id, display_id), facts(house).worked      # `house`: before this step's matches
        if (any(match.kind is Kind.ROOM for match in matches) and house.sun is not None
                and modelled_light(house) is None and not self._follows_daylight(frame, house)
                and add_daylight_in(conn, PgHouseLock(), frame_id, frame["name"], self._daylight_source, by=by)):
            house = self._house_in(conn, frame, house.now)
        worked = work_out(matches, responses=house.responses, dimming=house.dimming, fixed=fixed_light(house), modelled=modelled_light(house))
        picture, lighting = stored, house.lighting
        if outcome.neutral:
            picture = replace(picture, software=NEUTRAL_SOFTWARE)
        if outcome.signal_range is not None:
            picture = replace(picture, signal_range=SignalRange(outcome.signal_range))
        if worked is not None:
            picture = replace(picture, light=worked.display, correction=worked.correction or IDENTITY_CORRECTION,
                              software=software_trimmed(picture.software, None if was is None or outcome.neutral else was.trim,
                                                        worked.trim))
            lighting = lighting.model_copy(update={"lights": tuple(
                view for view in worked.lights if view.light in house.lights
                and house.lights[view.light].measured == (view.reference.kind == "at-reading"))})
        if picture != stored:
            write_picture(conn, display_id, set_up_record(picture), by=by)
            if picture.correction != stored.correction:
                forget_measured_correction_in(conn, display_id)
            notify_node_in(conn, frame["device_id"])
        if lighting != house.lighting:
            try:
                fitted = self._lighting.fitted_within(PgTransaction(conn), lighting)
            except FrameLightingRefused as refused:
                raise DisplayRefused(SetupRefusal.LIGHTS_REFUSED, 409) from refused
            self._registry.commit_setup_lights_in(conn, frame_id=frame_id, lighting=fitted, by=by)
        return None if worked is None else worked.dimming

    @staticmethod
    def _follows_daylight(frame: Mapping[str, Any], house: House) -> bool:
        """The Frame already sees a light a Sensor measures."""
        return any(view.light in house.lights and house.lights[view.light].measured for view in house.lighting.lights)

    def _put_in(self, conn: Any, frame: Mapping[str, Any], house: House, row: _Row, sitting: Sitting, *,
                sequence: int, by: Actor) -> _Row:
        """The sitting with what it shows and asks, its lease renewed; Node and hub woken for what
        changed."""
        drawing = drawing_of(sitting, house)
        lamps = self._lamp_asks_in(conn, sitting)
        if lamps is not None or sitting.kind is not None:
            self._hold_lamps_in(conn, frame["id"])
        new_picture = drawing != row.drawing or house.now - row.asked_at >= ASK_AGAIN_SECONDS
        same_lamps = lamps == row.lamp_asks
        put = _Row(row.sitting_id, sitting, sequence,
                   house.now + LEASE_SECONDS, drawing, row.ask + (new_picture and row.sequence > 0),
                   house.now if new_picture else row.asked_at, lamps, row.lamps_at if same_lamps else house.now)
        conn.execute(
            "INSERT INTO frame_setup_sittings (frame_id, sitting_id, display_id, sitting, sequence, lease_until, drawing, "
            "ask, asked_at, lamp_asks, lamps_at, created_at, created_by, changed_at, changed_by) "
            "VALUES (%(frame)s, %(id)s, %(display)s, %(sitting)s, %(sequence)s, %(lease)s, %(drawing)s, %(ask)s, "
            "%(asked_at)s, %(lamps)s, %(lamps_at)s, %(now)s, %(by)s, %(now)s, %(by)s) ON CONFLICT (frame_id) DO UPDATE SET "
            "created_at=CASE WHEN frame_setup_sittings.sitting_id=EXCLUDED.sitting_id THEN frame_setup_sittings.created_at "
            "ELSE EXCLUDED.created_at END, created_by=CASE WHEN frame_setup_sittings.sitting_id=EXCLUDED.sitting_id "
            "THEN frame_setup_sittings.created_by ELSE EXCLUDED.created_by END, "
            "sitting_id=EXCLUDED.sitting_id, display_id=EXCLUDED.display_id, sitting=EXCLUDED.sitting, "
            "sequence=EXCLUDED.sequence, lease_until=EXCLUDED.lease_until, drawing=EXCLUDED.drawing, ask=EXCLUDED.ask, "
            "asked_at=EXCLUDED.asked_at, lamp_asks=EXCLUDED.lamp_asks, lamps_at=EXCLUDED.lamps_at, "
            "changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by, ended=NULL",
            {"frame": frame["id"], "id": put.sitting_id, "display": frame["d_id"],
             "sitting": Jsonb(sitting.model_dump(mode="json")), "sequence": put.sequence, "lease": put.lease_until,
             "drawing": None if drawing is None else Jsonb([list(box) for box in drawing]), "ask": put.ask,
             "asked_at": put.asked_at, "lamps": None if lamps is None else Jsonb(lamps), "lamps_at": put.lamps_at,
             "now": house.now, "by": by})
        _wake_in(conn, frame["device_id"], lamps=lamps is not None or not same_lamps)
        return put

    def _lamp_asks_in(self, conn: Any, sitting: Sitting) -> list[dict[str, Any]] | None:
        """The asked lights Home Assistant can set, as its asks; None when they are left as they are."""
        if sitting.lamps is None:
            return None
        lights = lights_of(setup_in(conn))
        asks = [{"entity_id": light.reporter.address, "on": level > 0,
                 "brightness_percent": max(1, min(100, round(level * 100))) if level > 0 else None}
                for light_id, level in sitting.lamps.items()
                if (light := lights.get(light_id)) is not None and self._is_lamp(light)]
        return sorted(asks, key=lambda ask: ask["entity_id"])[:LAMP_ASKS_MAX] or None

    @staticmethod
    def _hold_lamps_in(conn: Any, frame_id: str) -> None:
        """Refused lamps_busy while a measured setup runs or another Frame's setup steps the house's lamps, or
        matches a card by them as they are."""
        now = _CLOCK.now_in(conn)
        if conn.execute(
                f"SELECT 1 FROM frame_setup_sittings WHERE frame_id<>%s AND {NEEDS_LAMPS} AND {SITTING_LIVE} "  # noqa: S608
                "UNION ALL SELECT 1 FROM display_setup_runs WHERE state='running'", (frame_id, now)).fetchone() is not None:
            raise DisplayRefused(SetupRefusal.LAMPS_BUSY, 409)

    # ---- reads ----

    @staticmethod
    def _frame_in(conn: Any, frame_id: str, *, lock: bool = False) -> Mapping[str, Any]:
        row = conn.execute(_FRAME + (" FOR NO KEY UPDATE OF f" if lock else ""), (frame_id,)).fetchone()
        if row is None:
            raise DisplayRefused(SetupRefusal.UNKNOWN_FRAME, 404)
        return row

    def _is_lamp(self, light: RoomLight) -> bool:
        return (isinstance(light, ReportedLight) and light.reporter.source == self._lamps_source
                and light.reporter.address.split(".", 1)[0] in LAMP_DOMAINS)

    def _house_in(self, conn: Any, frame: Mapping[str, Any], now: float) -> House:
        """The house as the flow sees it (central/frame_setup/model.py)."""
        picture = stored_picture(frame)
        lighting = FrameLighting.model_validate(frame["lighting"])
        place = house_time_in(conn).place
        plain, responses = picture.correction == IDENTITY_CORRECTION, measured_responses_in(conn)
        return House(
            now=now, sun=None if place is None else sun_position(place.latitude, place.longitude, now),
            screen=_screen(frame), display=picture.light, signal_range=picture.signal_range.value,
            software=picture.software,
            correction=None if plain else (picture.correction.tone, picture.correction.matrix), lighting=lighting,
            lights=self._lights_in(conn, frame["id"], lighting), matches=matches_in(conn, frame["id"], frame["d_id"]),
            responses=responses, dimming=dimming_elsewhere_in(conn, responses, but=frame["id"]),
            light_changes=frame["light_changes"] or "start-again", said=frame["said"] or {})

    def _lights_in(self, conn: Any, frame_id: str, lighting: FrameLighting) -> dict[RoomLightId, HouseLight]:
        setup, kept, clock = setup_in(conn), facts_in(conn), clock_in(conn)
        named = {view.light for view in lighting.lights}
        out: dict[RoomLightId, HouseLight] = {}
        for light_id, light in lights_of(setup).items():
            entry = entry_of(light, kept, setup.sensors, setup.colour_sensors, clock)
            bulb, on, level = _bulb(light), True, None
            if isinstance(light, MeasuredLight):
                sensor = setup.sensors.get(light.sensor)
                if sensor is not None and sensor.at.source == self._daylight_source:
                    if sensor.at.address != frame_id and light_id not in named:
                        continue                                # another Frame's window
                    bulb = MODELLED if sensor.at.address == frame_id else bulb
            if isinstance(entry, MeasuredEntry):
                level = entry.state.lux if isinstance(entry.state, Measured) else None
                on = level is not None and level > 0
            elif isinstance(entry, ReportedEntry):
                level = entry.state.brightness if isinstance(entry.state, Dimmer) else None
                on = isinstance(entry.state, Dimmer) and entry.state.on
            assert isinstance(entry, (FixedEntry, MeasuredEntry, ReportedEntry))
            lamp = self._is_lamp(light)
            out[light_id] = HouseLight(
                light=light_id, name=light.name, lamp=lamp,
                dimmable=lamp and isinstance(light, ReportedLight) and light.reporter.address.startswith("light."),
                fixed=isinstance(light, FixedLight), measured=isinstance(light, MeasuredLight), on=on, level=level,
                colour=colour_light(entry.colour), bulb=bulb)
        return out

    def _view(self, conn: Any, frame: Mapping[str, Any], house: House, row: _Row | None, ended: str | None,
              *, tool: ToolId | None = None) -> SetupView:
        sitting = None
        if row is not None:
            shown, waited = _picture_shown(frame, row), house.now - row.lamps_at
            settled = row.lamp_asks is not None or waited >= LAMPS_LATE_SECONDS or _as_they_were(row.sitting, house)
            sitting = sitting_view(
                row.sitting_id, row.sequence, row.sitting, house, self._file, frame["display_name"], shown=shown and settled,
                late=waited >= LAMPS_LATE_SECONDS, unseen=not shown and house.now - row.asked_at >= PICTURE_LATE_SECONDS)
        return setup_view(frame["id"], frame["display_name"] or "This display", house, self._file, sitting=sitting, hold=setup_hold(frame),
                          ended=None if ended is None else ended_view(tool, ended, house, self._file),
                          closed=None if row is not None else _closed_in(conn, frame, house.now))


def hold_end(house: HouseTime, now: float) -> float:
    """The next sunrise or sunset after `now`; 12 hours on where the house has no place or no such sun."""
    later = now + 12 * 3600
    if house.place is None:
        return later
    days = [house_date(house, at) for at in (now, now + 86400)]
    ends = [at for day in days for which in ("sunrise", "sunset")
            if (at := moment(SunAt(at=which), house, day)) is not None and at > now + 60]
    return min(ends, default=later)


def _step(run: Callable[[], Outcome]) -> Outcome:
    try:
        return run()
    except SetupRefused as refused:
        raise DisplayRefused(SetupRefusal(refused.code), 409) from None


def _bulb(light: RoomLight) -> str:
    """The kind of bulb a light is taken to be: of one Home Assistant domain, those that follow their
    own bulb's colour are one kind; others by the colour typed for them (a colour sensor's, by that
    sensor)."""
    source = light.colour
    kind = light.reporter.address.split(".", 1)[0] if isinstance(light, ReportedLight) else "room"
    if isinstance(source, BulbColour):
        return f"{kind}:own-colour"
    return f"{kind}:sensor-{source.sensor}" if isinstance(source, SensedColour) else f"{kind}:typed-{source.kelvin}"


def _region(frame: Mapping[str, Any]) -> Any:
    return frame_region(frame["id"], Calibration.model_validate(frame["calibration"]).fit, frame_screen_px(frame),
                        frame["turn"] or 0)


def _has_screen(frame: Mapping[str, Any]) -> bool:
    """A display is on the Frame and states its resolution."""
    return frame["d_id"] is not None and _region(frame) is not None


def _screen(frame: Mapping[str, Any]) -> Screen:
    """The screen as it hangs, the picture's place on it, and its scale; DisplayRefused no_screen where
    the display states no resolution."""
    turn, region = frame["turn"] or 0, _region(frame)
    if region is None:
        raise DisplayRefused(SetupRefusal.NO_SCREEN, 409)
    size = frame_display_mm(frame)
    wide = None if size is None else size[0] if turn in (0, 180) else size[1]
    rect = region.rect
    return Screen(width=region.screen[0], height=region.screen[1], picture=(rect.x, rect.y, rect.width, rect.height),
                  mm_per_px=None if not wide else wide / region.screen[0])


def _hold_sitting_in(conn: Any, frame_id: str) -> None:
    """The sitting's row, held: an answer, a Stop and the open page's word wait for each other."""
    conn.execute("SELECT 1 FROM frame_setup_sittings WHERE frame_id=%s FOR UPDATE", (frame_id,))


def _sitting_in(conn: Any, frame: Mapping[str, Any], now: float) -> _Row | None:
    """The live sitting at the Frame on its Display."""
    row = conn.execute(f"SELECT * FROM frame_setup_sittings WHERE frame_id=%s AND display_id=%s AND {SITTING_LIVE}",  # noqa: S608
                       (frame["id"], frame["d_id"], now)).fetchone()
    if row is None:
        return None
    return _Row(row["sitting_id"], Sitting.model_validate_json(json.dumps(row["sitting"])), row["sequence"], row["lease_until"],
                None if row["drawing"] is None else tuple(tuple(box) for box in row["drawing"]), row["ask"],
                row["asked_at"], row["lamp_asks"], row["lamps_at"])


def _end_in(conn: Any, frame: Mapping[str, Any], how: str, sitting_id: UUID, *, now: float, by: Actor) -> None:
    """The sitting ends now, if it has not: its lease does, so nobody reads it as under way, and its row says how."""
    if conn.execute("UPDATE frame_setup_sittings SET ended=%s, lease_until=%s, changed_at=%s, changed_by=%s WHERE frame_id=%s "
                    f"AND sitting_id=%s AND {SITTING_LIVE}",
                    (how, now, now, by, frame["id"], sitting_id, now)).rowcount:
        _wake_in(conn, frame["device_id"], lamps=True)


def _closed_in(conn: Any, frame: Mapping[str, Any], now: float) -> ClosedView | None:
    """The tool used last at the Frame, if it closed by itself in the last CLOSED_SAID_SECONDS."""
    row = conn.execute("SELECT sitting->>'tool' AS tool, COALESCE(ended, 'silent') AS why, lease_until, display_id "
                       f"FROM frame_setup_sittings WHERE frame_id=%s AND NOT {SITTING_LIVE} AND lease_until > %s",  # noqa: S608
                       (frame["id"], now, now - CLOSED_SAID_SECONDS)).fetchone()
    if row is None or row["why"] not in get_args(ClosedBy):
        return None
    return ClosedView(tool=ToolId(row["tool"]), why=row["why"], at=row["lease_until"], same_display=row["display_id"] == frame["d_id"])


def _picture_shown(frame: Mapping[str, Any], row: _Row) -> bool:
    """The Pi says its Player shows this drawing. With none, the Frame's own picture needs no word."""
    if row.drawing is None:
        return True
    report = stored_picture_report(frame)
    seen = None if report is None else report.test_pattern_shown
    return seen is not None and seen.pattern is TestPattern.DRAWING and seen.drawing == row.drawing


def _as_they_were(sitting: Sitting, house: House) -> bool:
    """After the lamps were handed back: each is as it was when the tool was opened, a dimmed one at its level."""
    return all(light not in house.lights or as_asked(house.lights[light], level) for light, level in sitting.began.items())


def _choose_light_changes_in(conn: Any, frame_id: str, choice: LightChanges, *, now: float, by: Actor) -> None:
    conn.execute(
        "INSERT INTO frame_setup_choices (frame_id, light_changes, created_at, created_by, changed_at, changed_by) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (frame_id) DO UPDATE SET light_changes=EXCLUDED.light_changes, "
        "changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by", (frame_id, choice, now, by, now, by))


def _withdraw_newest_in(conn: Any, frame_id: str, sitting_id: UUID, *, now: float, by: Actor) -> None:
    """The newest match this sitting kept is withdrawn; a light's, with every match of that light it kept."""
    newest = conn.execute(
        "SELECT match_id, kind, seen->>'light' AS light FROM setup_matches WHERE frame_id=%s AND sitting_id=%s "
        "AND withdrawn_at IS NULL ORDER BY at DESC LIMIT 1", (frame_id, sitting_id)).fetchone()
    if newest is None:
        return
    conn.execute(
        "UPDATE setup_matches SET withdrawn_at=%s, withdrawn_by=%s WHERE sitting_id=%s AND withdrawn_at IS NULL "
        "AND (match_id=%s OR (kind='light' AND %s='light' AND seen->>'light'=%s))",
        (now, by, sitting_id, newest["match_id"], newest["kind"], newest["light"]))


def _wake_in(conn: Any, device_id: str | None, *, lamps: bool) -> None:
    if device_id is not None:
        notify_node_in(conn, device_id)
    if lamps:
        conn.execute("SELECT pg_notify(%s, '')", (DISPLAY_SETUP_CHANNEL,))


__all__ = ["ASK_AGAIN_SECONDS", "LEASE_SECONDS", "PgFrameSetup", "hold_end"]
