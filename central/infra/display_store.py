"""Displays in PostgreSQL (roadmap 1b; run ledger .claude/runs/display-1b.md, slice C1; migration 072).

Three adapters over the pure rules in central/displays/model.py, which stay the one home of "same
display" and of the Output document's body:

Each HDMI port is one `outputs` row (decision 0034, migration 122): the Pi's enrollment observation,
the Display seen there and its Output report, the Output, Frame region and picture documents with
their change numbers and digests, and the picture report. This module is its one repository; each
writer writes the row only when a column it holds changes, and stamps its audit fields.

- `OutputReportJudge`: the `RecordJudge` of the display line's state bucket. Inside the link
  store's commit it decodes each newly recorded Output report and records it on its Output
  (`record_report`), recognising the Display there in the same transaction, and each picture
  report (`record_picture_report`); its writes are the Pi's (`node`).
- `DisplayDocuments`: the `DocumentSources` of every link. The fleet pipe's display desired bucket
  holds an Output document and a picture document per Output row of the Node;
  `outputs.document_change` rises only when the body's digest differs. Everything else is `{}`.
- `PgDisplayQueries`: the operator API's reads (`DisplayQueries`).
- `PgDisplayCommands`: the Power tab's writes (`DisplayCommands`, slice C3; migration 074): a
  console test (`power_requests`, one per Frame, ending at `ends_at` on Central's clock, or
  deleted by Turn on) and a Display's power settings. Each wakes the worker's document source in the same transaction by
  `NOTIFY OUTPUT_DOCUMENTS_CHANNEL, '<device_id>'`, sent from app code (no trigger); the worker
  `LISTEN`s on one connection (`DisplayWakes.listen`), and the source also wakes at the earliest
  live `ends_at` of its Node, so a test leaves the document when it ends with no other write.
- Picture (roadmap 1c's Live model; decision 0022, the picture split, slice S2; migration 092):
  each Output also has a picture document on its own key (`outputs.picture_document`), the picture in
  force on the Display last seen there (central/displays/picture.py `effective_picture`), with its
  own `picture_change` that rises only when `picture_digest` differs (never with the Output
  document's change); the judge records each picture report on its Output (`outputs.picture_report`);
  `PgPictureSessions` is the Picture tab (`PictureQueries`, `PictureCommands`): the session, its
  edits, Done, Revert, Copy and Restore. Done and Copy store through `write_picture`, the one kept
  picture write, which appends the Display's kept picture history entry in the same transaction
  (configuration snapshots, migration 096; central/infra/picture_history_store.py); each rise of a
  port's `picture_change` with a Display seen there appends the port's sent entry
  (`picture_history.sent_record`: a draft, the wall put back, or the kept values), so what Central
  sent at any time stays readable. Display tuning (decision 0024; migration 094): the Display's
  signal range is stored beside its picture and a session's draft carries it; the session's test
  pattern (the session's `test_pattern`, `test_pattern_ask`) rides the picture document only
  while the session is live (`picture.session_test_pattern`). The source also wakes at the earliest idle deadline of a
  picture session on its Node's Displays, so an abandoned session's revert reaches the Pi with no
  reaper.

Readiness (slice C2; migration 073) is worked out by `model.readiness` from facts read here and
nowhere else: `POSITION_COLUMNS` over `SEEN_DISPLAY_JOIN` gives every reader (the Registry's
configuration and inventory, the installation repository, the Hardware tab) the same
`FramePosition`; `commit_position` is what both Position commits write; the judge adopts a first
Display (`model.adopts`) on the Frame bound where it is recorded.

`resolve_output` is what `Registry.bind` calls in its own transaction: a binding can turn the
identity recorded on the Output (pending, or tied to another Frame) into a Display.

A port is the Node's, Player or no Player (decision 0038, step 4): it is recorded when the Node
reports it, keyed by `device_id`, and every view of it names the Node.

Ordering. Both the judge and the document source first lock the Node's `devices` row (the judge
`FOR NO KEY UPDATE`, the source `FOR SHARE`), so a source woken by the judge (`DisplayWakes`, from
the judge's worker thread) reads only after the judge's transaction committed: a wake is never
read ahead of its facts.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import threading
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Final
from uuid import UUID

from psycopg.types.json import Jsonb

from central.actor import Actor
from central.content_catalog.catalog import device_id_for_serial
from central.db import Database, DatabaseTransactionClock, PoolName, TransactionClock
from central.displays.hardware import HardwareRow, hardware_rows, kept_report, offered_for
from central.displays.model import (
    DEFAULT_SETTINGS,
    TEST_SECONDS,
    DisplayKey,
    DisplaySettings,
    FramePosition,
    PowerTest,
    Readiness,
    Sighting,
    adopts,
    display_key,
    frame_region,
    live_test,
    power_result,
    power_status,
    project_output,
    readiness,
    region_digest,
    screen_px,
    serial_usable,
)
from central.displays.picture import (
    PICTURE_IDLE_SECONDS,
    PictureRefused,
    PictureSession,
    copied,
    default_picture,
    edited_correction,
    edited_hardware,
    edited_light,
    edited_signal_range,
    edited_software,
    edited_test_pattern,
    effective_picture,
    hardware_answered,
    kept_alive,
    picture_digest,
    picture_document,
    picture_status,
    presented,
    restore_answered,
    restore_of,
    restored,
    session_test_pattern,
    signal_answered,
    software_touch,
    tab_picture,
    test_pattern_state,
    with_befores,
    with_restore,
)
from central.displays.picture_history import (
    PictureEntryKind,
    PictureRecord,
    Port,
    copied_record,
    done_record,
    sent_record,
    unrecorded_record,
)
from central.displays.ports import DisplayRefused, OutputLosses, TrialInForce, TrialProjection
from central.displays.views import (
    ChoiceView,
    CopyOutcome,
    CorrectionEdit,
    DisplayPowerSettings,
    DisplayView,
    ExternalSwitchView,
    FrameDisplayView,
    FramePictureView,
    FramePowerView,
    HardwareEdit,
    HardwareRangeView,
    HardwareResultView,
    HardwareSettingView,
    LightEdit,
    ModeView,
    OfferedView,
    PictureCopyRequest,
    PictureCopyResult,
    PictureRestore,
    PictureRestoreResult,
    PictureSequence,
    PictureSessionView,
    PowerTestAccepted,
    PowerTestView,
    SignalRangeEdit,
    SignalView,
    SoftwareEdit,
    TestPatternEdit,
    TestPatternView,
    in_force_view,
    light_view,
    software_view,
)
from central.fleet.node_bus_presence import bus_links_in, node_reach
from central.fleet.node_names import node_names_in
from central.infra.equipment_wakes import notify_equipment_if_written_in
from central.infra.frame_setup_rows import (
    SETUP_COLUMNS,
    SETUP_JOIN,
    next_setup_deadline_in,
    setup_hold,
    setup_plain_lux,
    setup_signal_range,
    setup_test_pattern,
    sitting_open_in,
    typed_picture_in,
)
from central.infra.house_store import house_time_in
from central.infra.kept_picture_rows import picture_to_keep
from central.infra.listen import listen
from central.infra.node_link_latest import latest_values_in
from central.infra.node_link_store import PgLinkStores
from central.infra.node_players import NODE_S_PLAYER, hold_node_in
from central.infra.output_wakes import (
    OUTPUT_DOCUMENTS_CHANNEL,
    notify_node_in,
    notify_nodes_in,
)
from central.infra.picture_columns import (
    PICTURE_COLUMNS,
    PICTURE_FIELDS,
    picture_fields,
    stored_picture,
)
from central.infra.picture_history_store import (
    append_kept_in,
    append_sent_in,
    latest_kept_in,
    latest_sent_in,
    picture_entry_in,
)
from central.infra.power_store import power_policy_in, press_terms_in, take_press_in
from central.installation_models import FrameOutput
from central.live_session import Lease, begin_lease
from central.transaction_locks import acquire_runtime_locks
from contracts.display_correction import IDENTITY_CORRECTION, correction_from_wire
from contracts.models import Calibration, frame_output, frame_size_mm
from contracts.node_calibration import TrialDocument, encode_trial_document, trial_document_key
from contracts.node_kept_pictures import (
    KEPT_PICTURES_KEY,
    DisplayPicture,
    KeptPictures,
    encode_kept_pictures,
)
from contracts.node_link import Pipe
from contracts.node_names import NODE_NAMES_KEY, FedFrameName, NodeNames, encode_node_names
from contracts.node_output import (
    OUTPUT_IDS,
    DisplayIdentity,
    DisplayMode,
    FrameRegionDocument,
    OutputBinding,
    OutputDocument,
    OutputReport,
    Power,
    PowerMethod,
    decode_output_document,
    decode_output_report,
    encode_output_document,
    encode_output_report,
    encode_region_document,
    output_document_key,
    output_report_key,
    region_document_key,
)
from contracts.node_picture import (
    NEUTRAL_SOFTWARE,
    PICTURE_LIST,
    TEST_PATTERN_SECONDS,
    DisplayLight,
    HardwareSetting,
    PictureDocument,
    PictureReport,
    TestPatternAsk,
    decode_picture_document,
    decode_picture_report,
    encode_picture_document,
    encode_picture_report,
    picture_document_key,
    picture_report_key,
)
from contracts.node_power import POWER_SETUP_KEY, encode_power_setup
from contracts.node_press import (
    POWER_PRESS_KEY,
    PowerPress,
    decode_stated_press,
    encode_press_terms,
)
from contracts.node_switch import POWER_SWITCH_KEY, PowerSwitches, decode_power_switches
from contracts.tuning import TestPattern
from nodeapi.buffers import KV_OPERATION_HEADER, desired_stream, state_prefix, state_stream
from nodeapi.hub import DocumentSource
from nodeapi.pull import Read
from rules.house_time import day_start, house_date
from rules.kept_pictures import TRYING_SAID_SECONDS, held
from rules.power_setup import setup_of
from rules.power_timetable import frame_timetable, unbound_timetable

log = logging.getLogger(__name__)

REPORT_STREAM: Final = state_stream("display")       # the display line's state bucket: Output and picture reports
DOCUMENT_STREAM: Final = desired_stream("display")   # the display line's desired bucket: Output and picture documents
REPORT_SUBJECT: Final = state_prefix("display")
_CLOCK: Final = DatabaseTransactionClock()
_LISTEN_RETRY_SECONDS: Final = 1.0
_LISTEN_APPLICATION: Final[PoolName] = "photo-wall-output-documents"
_CONSOLE_TEST: Final = "console-test"            # power_requests.reason of 1b's console test


# --- Readiness facts -----------------------------------------------------------------------------

# A frames row `f` (its binding: `f.device_id`, `f.output_id`) and this join give POSITION_COLUMNS.
SEEN_DISPLAY_JOIN: Final = ("LEFT JOIN outputs seen ON seen.device_id=f.device_id "
                            "AND seen.output_id=f.output_id")
POSITION_FACTS: Final = ("bound", "generation", "position_generation", "position_display_id",
                         "seen_display_id")
POSITION_COLUMNS: Final = ("f.device_id IS NOT NULL AS bound, f.generation, f.position_generation, "
                           "f.position_display_id, seen.display_id AS seen_display_id")


def frame_outputs_in(conn: Any) -> tuple[FrameOutput, ...]:
    """Every Frame's FrameOutput, ordered by frame id, in the caller's transaction (follow-ups
    2026-10-11, slice A1; frame box run fb-8): frames LEFT JOIN outputs on its binding
    (device_id, output_id) and the Display seen there; `display_px` is `model.screen_px` of the
    Output report's `current_mode` (outputs.display_report) and that Display's modes; `turn` is `f.turn`; `output_px` is `contracts.models.frame_output` at that
    turn; `video` is `f.video`; `size_mm` is `contracts.models.frame_size_mm` of the Position's box
    and the seen Display's size (`frame_display_mm`). The one read of Frame outputs: the media
    worker's rendition choice (PgPhotoLibrary), the Planner's slots, authoring, the source preview
    and the fit analysis all ask here. Never raises for a Frame without an Output."""
    rows = conn.execute(
        f"SELECT f.id, f.video, f.calibration, f.turn, {SCREEN_COLUMNS} FROM frames f "  # noqa: S608
        f"{SCREEN_JOIN} ORDER BY f.id").fetchall()
    frames = []
    for row in rows:
        calibration = Calibration.model_validate(row["calibration"])
        display = frame_screen_px(row)
        frames.append(FrameOutput(
            frame_id=row["id"], turn=row["turn"], video=row["video"], display_px=display,
            output_px=frame_output(calibration, display, row["turn"]),
            size_mm=frame_size_mm(calibration.fit, frame_display_mm(row), row["turn"])))
    return tuple(frames)


# After SEEN_DISPLAY_JOIN, this join gives DISPLAY_SIZE_COLUMNS: the seen Display's size
# (`frame_display_mm`), which a binding carries (frame box run fb-9) and SCREEN_COLUMNS include.
DISPLAY_SIZE_JOIN: Final = "LEFT JOIN displays d ON d.id=seen.display_id"
DISPLAY_SIZE_COLUMNS: Final = "d.width_mm AS display_width_mm, d.height_mm AS display_height_mm"

# A frames row `f` (its binding on the row) and this join give SCREEN_COLUMNS: the mode
# Weston runs on the Output, from its Output report (`seen.display_report`'s `current_mode`, issue #124),
# and the Display seen there (`frame_screen_px`, `frame_display_mm`).
SCREEN_JOIN: Final = f"{SEEN_DISPLAY_JOIN} {DISPLAY_SIZE_JOIN}"
SCREEN_COLUMNS: Final = ("(seen.display_report->'current_mode'->>0)::int AS current_width_px, "
                         "(seen.display_report->'current_mode'->>1)::int AS current_height_px, d.modes AS display_modes, "
                         f"{DISPLAY_SIZE_COLUMNS}")
SCREEN_FACTS: Final = ("current_width_px", "current_height_px", "display_modes", "display_width_mm",
                       "display_height_mm")


def frame_screen_px(row: Mapping[str, Any]) -> tuple[int, int] | None:
    """`model.screen_px` of a row selected with SCREEN_COLUMNS."""
    width, height = row["current_width_px"], row["current_height_px"]
    current = None if width is None or height is None else (width, height)
    return screen_px(current, tuple(DisplayMode(**mode) for mode in row["display_modes"] or ()))


def frame_display_mm(row: Mapping[str, Any]) -> tuple[int, int] | None:
    """The seen Display's size of a row selected with DISPLAY_SIZE_COLUMNS (or SCREEN_COLUMNS, which
    hold them; None: none seen, or none stated)."""
    return _size_mm(row["display_width_mm"], row["display_height_mm"])


def _size_mm(width_mm: int | None, height_mm: int | None) -> tuple[int, int] | None:
    """A displays row's size columns as (width, height); None unless both are stated."""
    return None if width_mm is None or height_mm is None else (width_mm, height_mm)


def frame_position(row: Mapping[str, Any]) -> FramePosition:
    """The readiness facts of a row selected with POSITION_COLUMNS."""
    return FramePosition(bool(row["bound"]), row["generation"], row["position_generation"],
                         row["position_display_id"], row["seen_display_id"])


def frame_readiness(row: Mapping[str, Any]) -> Readiness:
    """`model.readiness` of a row selected with POSITION_COLUMNS."""
    return readiness(frame_position(row))


def frame_readiness_in(conn: Any, frame_id: str) -> Readiness | None:
    """The Frame's readiness in the caller's transaction; None for an unknown Frame."""
    row = conn.execute(f"SELECT {POSITION_COLUMNS} FROM frames f "  # noqa: S608
                       f"{SEEN_DISPLAY_JOIN} WHERE f.id=%s", (frame_id,)).fetchone()
    return None if row is None else frame_readiness(row)


def commit_position(conn: Any, frame_id: str, *, now: float, by: Actor) -> None:
    """A Position commit, in the committing transaction: it is made at the Frame's current
    generation, against the Display last seen on its bound Output (NULL when none)."""
    conn.execute("UPDATE frames f SET position_generation=f.generation, position_display_id=("
                 "SELECT seen.display_id FROM outputs seen WHERE seen.device_id=f.device_id "
                 "AND seen.output_id=f.output_id), changed_at=%s, changed_by=%s "
                 "WHERE f.id=%s", (now, by, frame_id))


def _adopt(conn: Any, device_id: str, output_id: str, seen_before: UUID | None, display_id: UUID, *,
           now: float) -> None:
    """The Frame bound to this Output takes `display_id`, newly recorded there, as its Position's
    Display when `model.adopts` says so (a first sighting, and its Position commit names none)."""
    frame = conn.execute(f"SELECT f.id, {POSITION_COLUMNS} FROM frames f "  # noqa: S608
                         f"{SEEN_DISPLAY_JOIN} WHERE f.device_id=%s AND f.output_id=%s FOR NO KEY UPDATE OF f",
                         (device_id, output_id)).fetchone()
    if frame is not None and adopts(frame_position(frame), seen_before, display_id):
        conn.execute("UPDATE frames SET position_display_id=%s, changed_at=%s, changed_by='node' WHERE id=%s",
                     (display_id, now, frame["id"]))


# --- Recognising a Display -----------------------------------------------------------------------

def _identity(value: Mapping[str, Any] | None) -> DisplayIdentity | None:
    return None if value is None else DisplayIdentity(value["maker"], value["product"], value["name"], value["serial"])


def _identity_json(identity: DisplayIdentity) -> Jsonb:
    return Jsonb({"maker": identity.maker, "product": identity.product, "name": identity.name,
                  "serial": identity.serial})


def _modes_json(modes: tuple[DisplayMode, ...]) -> Jsonb:
    return Jsonb([{"width": mode.width, "height": mode.height, "refresh_millihertz": mode.refresh_millihertz,
                   "preferred": mode.preferred} for mode in modes])


def _recognise(conn: Any, device_id: str, output_id: str, identity: DisplayIdentity,
               modes: tuple[DisplayMode, ...], size_mm: tuple[int, int] | None, *, before: DisplayIdentity | None, recorded: UUID | None,
               now: float, by: Actor, present: bool = True) -> UUID | None:
    """The Display `identity` is on this Output, by the model's rules: a serial another connected
    Output reports at the same time is recorded shared (for good), and every Output already holding
    that serial's Display is keyed again (`_rekey_shared`); pending (no key) keeps what was recorded
    for the same identity and is None for a new one. "At the same time" counts only Outputs this
    Node reports and those of a Node Central's hub holds now (presence): a dead or switched-off Pi
    never says it was unplugged, so its last rows are not a sighting. `present` False (the identity
    last recorded on a disconnected Output) is no sighting at all: it marks nothing shared."""
    sighting = Sighting(device_id, output_id, identity)
    others: tuple[Sighting, ...] = ()
    if identity.serial is not None and present:
        rows = conn.execute(
            "SELECT o.device_id, o.output_id, o.display_identity FROM outputs o "
            "JOIN devices d ON d.device_id=o.device_id "
            "LEFT JOIN node_links n ON n.device_id=o.device_id "
            "WHERE d.retired_at IS NULL AND o.connected AND (o.device_id=%s OR n.linked) "
            "AND o.display_identity->>'maker'=%s AND (o.display_identity->>'product')::int=%s "
            "AND o.display_identity->>'serial'=%s",
            (device_id, identity.maker, identity.product, identity.serial)).fetchall()
        others = tuple(Sighting(row["device_id"], row["output_id"], _identity(row["display_identity"]))
                       for row in rows)
        if not serial_usable(sighting, others, ()):   # reported elsewhere at once: never usable again
            conn.execute("UPDATE displays SET shared_serial=TRUE, changed_at=%s, changed_by=%s WHERE maker=%s "
                         "AND product=%s AND serial=%s AND NOT shared_serial",
                         (now, by, identity.maker, identity.product, identity.serial))
            _rekey_shared(conn, identity, now, by=by)
    shared = {(row["maker"], row["product"], row["serial"]) for row in conn.execute(
        "SELECT maker, product, serial FROM displays WHERE maker=%s AND product=%s AND shared_serial",
        (identity.maker, identity.product)).fetchall()}
    bound = conn.execute("SELECT id AS frame_id FROM frames WHERE device_id=%s AND output_id=%s",
                         (device_id, output_id)).fetchone()
    key = display_key(identity, serial_counts=serial_usable(sighting, others, shared),
                      bound_frame_id=None if bound is None else bound["frame_id"])
    if key is None:
        return recorded if identity == before else None
    return _display_for(conn, key, identity, modes, size_mm, now, by=by)


def _rekey_shared(conn: Any, identity: DisplayIdentity, now: float, *, by: Actor) -> None:
    """`identity`'s serial was just found shared: every Output that holds the Display keyed by it is
    recognised again without the serial (tied to its bound Frame, or pending when unbound), and the
    bound Frame's Position commit that named the serial's Display names the new one. The same
    monitor on the same port is not a display change, whichever port reported first."""
    rows = conn.execute(
        "SELECT o.device_id, o.output_id, o.display_identity, o.display_id, o.display_report, f.id AS frame_id "
        "FROM outputs o JOIN displays d ON d.id=o.display_id LEFT JOIN frames f ON f.device_id=o.device_id "
        "AND f.output_id=o.output_id WHERE d.maker=%s AND d.product=%s AND d.serial=%s FOR UPDATE OF o",
        (identity.maker, identity.product, identity.serial)).fetchall()
    for row in rows:
        held = _identity(row["display_identity"]) or identity
        key = display_key(held, serial_counts=False, bound_frame_id=row["frame_id"])
        modes, size_mm = _sighted(row["display_report"])
        display_id = None if key is None else _display_for(conn, key, held, modes, size_mm, now, by=by)
        _set_seen_display(conn, row["device_id"], row["output_id"], display_id, now, by=by)
        if display_id is not None:
            conn.execute("UPDATE frames SET position_display_id=%s, changed_at=%s, changed_by=%s "
                         "WHERE id=%s AND position_display_id=%s",
                         (display_id, now, by, row["frame_id"], row["display_id"]))


def _sighted(report: Mapping[str, Any] | None) -> tuple[tuple[DisplayMode, ...], tuple[int, int] | None]:
    """The modes and the size of a stored Output report (an outputs row's `display_report`)."""
    size_mm = (report or {}).get("size_mm")
    return (tuple(DisplayMode(**mode) for mode in (report or {}).get("modes", ())),
            None if size_mm is None else (size_mm[0], size_mm[1]))


def _display_for(conn: Any, key: DisplayKey, identity: DisplayIdentity, modes: tuple[DisplayMode, ...],
                 size_mm: tuple[int, int] | None, now: float, *, by: Actor) -> UUID:
    """The Display keyed `key`, made on its first sighting; its modes follow the latest sighting
    that states any, its size (width_mm, height_mm) the latest that states one."""
    where, value = ("serial", key.serial) if key.serial is not None else ("frame_id", key.frame_id)
    select = f"SELECT id FROM displays WHERE maker=%s AND product=%s AND {where}=%s"   # noqa: S608 (a column name)
    row = conn.execute(select, (key.maker, key.product, value)).fetchone()
    if row is None:
        light = default_picture().light   # a new Display's light: the placeholder until the paper match
        width, height = size_mm or (None, None)
        conn.execute("INSERT INTO displays(id, maker, product, name, serial, frame_id, modes, width_mm, height_mm, "
                     "matched_lux, panel_black, created_at, created_by, changed_at, changed_by) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                     (uuid.uuid4(), key.maker, key.product, identity.name, key.serial, key.frame_id,
                      _modes_json(modes), width, height, light.matched_lux, light.black, now, by, now, by))
        row = conn.execute(select, (key.maker, key.product, value)).fetchone()
    else:
        if modes:
            conn.execute("UPDATE displays SET modes=%s, changed_at=%s, changed_by=%s WHERE id=%s "
                         "AND modes IS DISTINCT FROM %s", (_modes_json(modes), now, by, row["id"], _modes_json(modes)))
        if size_mm is not None:
            conn.execute("UPDATE displays SET width_mm=%s, height_mm=%s, changed_at=%s, changed_by=%s WHERE id=%s "
                         "AND (width_mm, height_mm) IS DISTINCT FROM (%s, %s)", (*size_mm, now, by, row["id"], *size_mm))
    return row["id"]


def _seen_in(conn: Any, device_id: str, output_id: str, lock: str = "") -> Mapping[str, Any] | None:
    """The Output's recorded Display facts (`display_identity`, `display_id`, `display_report`,
    `connected`); None when the Output has no row."""
    return conn.execute("SELECT display_identity, display_id, display_report, connected FROM outputs "  # noqa: S608
                        f"WHERE device_id=%s AND output_id=%s {lock}", (device_id, output_id)).fetchone()


def _set_seen_display(conn: Any, device_id: str, output_id: str, display_id: UUID | None, now: float,
                      *, by: Actor) -> None:
    """The Display recorded on the Output, written only when it differs."""
    conn.execute("UPDATE outputs SET display_id=%s, changed_at=%s, changed_by=%s WHERE device_id=%s "
                 "AND output_id=%s AND display_id IS DISTINCT FROM %s",
                 (display_id, now, by, device_id, output_id, display_id))


def record_report(conn: Any, device_id: str, report: OutputReport, now: float) -> None:
    """Record `report` on its Output: the latest report and connection always; the identity and the
    Display only from a readable identity (None, an unplug or a blip, keeps both). A report equal to
    the one recorded is no new sighting and writes nothing (it neither locks nor stamps the row)."""
    stored = _report_json(report)
    row = _seen_in(conn, device_id, report.output_id)
    if row is not None and row["display_report"] == stored:
        return
    row = _seen_in(conn, device_id, report.output_id, "FOR UPDATE")
    before = None if row is None else _identity(row["display_identity"])
    seen_before = display_id = None if row is None else row["display_id"]
    if report.identity is not None:
        display_id = _recognise(conn, device_id, report.output_id, report.identity, report.modes,
                                report.size_mm, before=before, recorded=display_id, now=now, by="node")
    if display_id is not None and display_id != seen_before:   # a Display newly recorded here
        _adopt(conn, device_id, report.output_id, seen_before, display_id, now=now)
    identity = report.identity or before
    conn.execute(
        "INSERT INTO outputs(device_id, output_id, connected, display_identity, display_id, display_report, "
        "display_reported_at, created_at, created_by, changed_at, changed_by) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'node', %s, 'node') ON CONFLICT (device_id, output_id) DO UPDATE SET "
        "connected=EXCLUDED.connected, display_identity=EXCLUDED.display_identity, display_id=EXCLUDED.display_id, "
        "display_report=EXCLUDED.display_report, display_reported_at=EXCLUDED.display_reported_at, "
        "changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
        (device_id, report.output_id, report.connected, None if identity is None else _identity_json(identity),
         display_id, Jsonb(stored), now, now, now))


def resolve_output(conn: Any, device_id: str, output_id: str) -> None:
    """After a bind of this Output, in the binding's transaction: the identity recorded on it is
    recognised again under the new binding (a pending identity resolves; a display tied to another
    Frame starts over on this one), whether or not it is connected now: a display switched off at
    the bind is the same display when it comes back, so the Position commit made meanwhile names the
    Display it will be seen as. A disconnected Output's identity is no sighting (it marks no serial
    shared). Times are PostgreSQL's, as the judge's; the write is Central's own (`central`)."""
    row = _seen_in(conn, device_id, output_id, "FOR UPDATE")
    identity = None if row is None else _identity(row["display_identity"])
    if identity is None:
        return
    modes, size_mm = _sighted(row["display_report"])
    now = _CLOCK.now_in(conn)
    display_id = _recognise(conn, device_id, output_id, identity, modes, size_mm, before=identity,
                            recorded=row["display_id"], now=now, by="central", present=row["connected"])
    _set_seen_display(conn, device_id, output_id, display_id, now, by="central")


# --- The Registry's Output facts: the Player's observation at enrollment --------------------------

def observe_outputs_in(conn: Any, device_id: str, observations: Mapping[str, Mapping[str, Any]],
                       now: float) -> None:
    """Enrollment's observation of its Node's Outputs (output id -> observation), by the Player
    (`node`): every Output it no longer reports is disconnected, each one it reports is recorded.
    A row is written only when its observation changes."""
    conn.execute("UPDATE outputs SET observation=jsonb_set(observation, '{connected}', 'false'), changed_at=%s, "
                 "changed_by='node' WHERE device_id=%s AND observation IS NOT NULL AND NOT output_id=ANY(%s) "
                 "AND observation->'connected' IS DISTINCT FROM 'false'::jsonb", (now, device_id, list(observations)))
    for output_id, observation in observations.items():
        conn.execute("INSERT INTO outputs(device_id, output_id, observation, created_at, created_by, changed_at, "
                     "changed_by) VALUES (%s, %s, %s, %s, 'node', %s, 'node') ON CONFLICT (device_id, output_id) "
                     "DO UPDATE SET observation=EXCLUDED.observation, changed_at=EXCLUDED.changed_at, "
                     "changed_by=EXCLUDED.changed_by WHERE outputs.observation IS DISTINCT FROM EXCLUDED.observation",
                     (device_id, output_id, Jsonb(dict(observation)), now, now))


_OBSERVED: Final = ("SELECT o.device_id, o.output_id, o.observation, o.connected, o.display_report, "
                    "o.display_reported_at FROM outputs o WHERE o.observation IS NOT NULL ")


def _observed(row: Mapping[str, Any]) -> Mapping[str, Any]:
    """What is known of a screen on the Output now: Display Host's report once there is one (whether a
    screen is connected, and the mode Weston runs), so a screen that appeared after the Player started
    counts; else the enrollment's (a Player with no Display Host, as the demo's)."""
    enrolled = row["observation"]
    if row["display_report"] is None:
        return enrolled
    mode = row["display_report"].get("current_mode")
    size = {} if mode is None else {"width_px": mode[0], "height_px": mode[1]}
    return {**enrolled, **size, "connected": row["connected"]}


def output_observation_in(conn: Any, device_id: str, output_id: str) -> Mapping[str, Any] | None:
    """What is known of the Output's screen now (`_observed`); None when no enrollment of the Node's
    Player named that Output."""
    row = conn.execute(f"{_OBSERVED} AND o.device_id=%s AND o.output_id=%s", (device_id, output_id)).fetchone()
    return None if row is None else _observed(row)


def observed_outputs_in(conn: Any) -> list[Mapping[str, Any]]:
    """Every Output a Player reported at enrollment, ordered by its Node: device_id, output_id,
    `observation` (what is known of its screen now, `_observed`) and `reported_at`, when Central recorded Display Host's
    report it is taken from (None: it is the enrollment's)."""
    return [{"device_id": row["device_id"], "output_id": row["output_id"],
             "observation": _observed(row), "reported_at": row["display_reported_at"]}
            for row in conn.execute(f"{_OBSERVED} ORDER BY o.device_id, o.output_id").fetchall()]


def _report_json(report: OutputReport) -> dict[str, Any]:
    return json.loads(encode_output_report(report))


# --- The Display's picture (decision 0022, the picture split, slice S2; migration 092) -----------

def write_picture(conn: Any, display_id: UUID, record: PictureRecord, *, by: Actor) -> None:
    """Store `record.picture` on the Display and append `record` as its next kept picture history
    entry, in the caller's transaction (a failed append fails the Done or Copy): the one kept picture
    write. First, when the stored values differ from the Display's newest kept entry, the change
    made outside Photo Wall is recorded (`picture_history.unrecorded_record`). A person's or a
    measured setup's change (KEPT_DONE, KEPT_COPIED) also stands as `typed` in the setup by eye
    (`typed_picture_in`), so working its values out again leaves it alone. `by` stamps the Display and
    both entries. ValueError("picture_history_kind") unless `record` is KEPT_DONE, KEPT_COPIED or
    KEPT_SET_UP."""
    if record.kind not in (PictureEntryKind.KEPT_DONE, PictureEntryKind.KEPT_COPIED, PictureEntryKind.KEPT_SET_UP):
        raise ValueError("picture_history_kind")
    row = conn.execute(f"SELECT {PICTURE_COLUMNS} FROM displays d WHERE d.id=%s FOR NO KEY UPDATE",  # noqa: S608
                       (display_id,)).fetchone()
    stored = stored_picture(row)
    unrecorded = unrecorded_record(latest_kept_in(conn, display_id), stored)
    if unrecorded is not None:
        append_kept_in(conn, display_id, unrecorded, by=by)
    now = _CLOCK.now_in(conn)
    if record.kind is not PictureEntryKind.KEPT_SET_UP:
        typed_picture_in(conn, display_id, stored, record.picture, now=now, by=by)
    fields = picture_fields(record.picture)
    fields = {**fields, "hardware_picture": Jsonb(dict(record.picture.hardware)),
              "correction": None if fields["correction"] is None else Jsonb(fields["correction"])}
    conn.execute(f"UPDATE displays SET {', '.join(f + '=%s' for f in PICTURE_FIELDS)}, "  # noqa: S608
                 "changed_at=%s, changed_by=%s WHERE id=%s",
                 (*(fields[f] for f in PICTURE_FIELDS), now, by, display_id))
    append_kept_in(conn, display_id, record, by=by)


# A displays row `d` gives these: the Display's open picture session (`displays.picture_session`, a
# JSON object: id, frame_id, sequence, draft, began_at_change, hardware_before, touched_hardware,
# touched_software, idle_until, created_at, test_pattern, test_pattern_ask, restored_from; one per
# Display by construction); `picture_session` reads them.
_SESSION_COLUMNS: Final = "d.id AS session_display_id, d.picture_session"


def picture_session(row: Mapping[str, Any]) -> PictureSession | None:
    """The picture session of a row selected with `_SESSION_COLUMNS` (None when it has none). It has
    no hard deadline: the console's keepalive holds it, and its idle deadline ends it."""
    stored = row["picture_session"]
    if stored is None:
        return None
    pattern = stored["test_pattern"]
    return PictureSession(UUID(stored["id"]), row["session_display_id"], stored["sequence"],
                          stored_picture(stored["draft"]), stored["began_at_change"],
                          {code: int(value) for code, value in stored["hardware_before"].items()},
                          frozenset(stored["touched_hardware"]),
                          frozenset(software_touch(name) for name in stored["touched_software"]),
                          Lease(stored["idle_until"], None),
                          None if pattern is None else TestPatternAsk(
                              TestPattern(pattern), stored["test_pattern_ask"],
                              None if stored.get("test_pattern_level") is None
                              else tuple(stored["test_pattern_level"])),
                          None if stored["restored_from"] is None else UUID(stored["restored_from"]))


def _session_json(session: PictureSession) -> dict[str, Any]:
    """The fields of `picture_session` an edit changes, as stored (merged into the stored object)."""
    pattern = session.test_pattern
    return {"sequence": session.sequence, "draft": picture_fields(session.draft),
            "touched_hardware": sorted(session.touched_hardware),
            "touched_software": sorted(setting.value for setting in session.touched_software),
            "idle_until": session.lease.idle_until, "hardware_before": dict(session.hardware_before),
            "test_pattern": None if pattern is None else pattern.pattern.value,
            "test_pattern_ask": None if pattern is None else pattern.ask,
            "test_pattern_level": None if pattern is None or pattern.level is None else list(pattern.level),
            "restored_from": None if session.restored_from is None else str(session.restored_from)}


def _write_session(conn: Any, session: PictureSession, now: float, *, by: Actor) -> None:
    """Merge `session`'s changing fields into its Display's stored session, stamped `by`."""
    conn.execute("UPDATE displays SET picture_session = picture_session || %s, changed_at=%s, changed_by=%s "
                 "WHERE id=%s", (Jsonb(_session_json(session)), now, by, session.display_id))


def record_picture_report(conn: Any, device_id: str, report: PictureReport, now: float) -> None:
    """Record `report` as its Output's latest picture report (`outputs.picture_report`), as
    `hardware.kept_report` of the one recorded before (a "not known yet" never replaces a known list
    for the same display, nor while none is connected); then the session on the Display recorded on
    that Output, if any, keeps the befores the report brings (`picture.with_befores`), and an ended
    one goes once the report answers the document that puts the display back
    (`picture.restore_answered`). The Output row is written only when the kept report differs from
    the one recorded. Locks after the Node's `devices` row (the judge's): the Output row, then the session row
    and its Display."""
    previous = conn.execute("SELECT picture_report FROM outputs WHERE device_id=%s AND output_id=%s FOR UPDATE",
                            (device_id, report.output_id)).fetchone()
    report = kept_report(None if previous is None else stored_picture_report(previous), report)
    stored = json.loads(encode_picture_report(report))
    if previous is None or previous["picture_report"] != stored:
        conn.execute(
            "INSERT INTO outputs(device_id, output_id, picture_report, picture_reported_at, created_at, created_by, "
            "changed_at, changed_by) VALUES (%s, %s, %s, %s, %s, 'node', %s, 'node') ON CONFLICT (device_id, output_id) "
            "DO UPDATE SET picture_report=EXCLUDED.picture_report, picture_reported_at=EXCLUDED.picture_reported_at, "
            "changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
            (device_id, report.output_id, Jsonb(stored), now, now, now))
    row = conn.execute(f"SELECT {_SESSION_COLUMNS}, {PICTURE_COLUMNS}, o.picture_document "  # noqa: S608
                       "FROM outputs o JOIN displays d ON d.id=o.display_id "
                       "WHERE o.device_id=%s AND o.output_id=%s AND d.picture_session IS NOT NULL FOR UPDATE OF d",
                       (device_id, report.output_id)).fetchone()
    session = None if row is None else picture_session(row)
    if session is not None:
        kept = with_befores(session, report)
        if kept.hardware_before != session.hardware_before:
            _write_session(conn, kept, now, by="node")
        session = kept
    display = conn.execute(f"SELECT d.id AS d_id, {PICTURE_COLUMNS}, d.hardware_restore, "  # noqa: S608
                           "o.picture_document FROM outputs o JOIN displays d ON d.id=o.display_id "
                           "WHERE o.device_id=%s AND o.output_id=%s FOR UPDATE OF d",
                           (device_id, report.output_id)).fetchone()
    if display is None:
        return
    stored, restore = stored_picture(display), dict(display["hardware_restore"])
    if session is not None and not session.lease.live(now):
        restore = {**restore, **_fold_session_in(conn, stored, session, now, by="node")}   # ended unseen: fold it now
        session = None
    in_force = stored if session is None else session.draft
    if restore and restore_answered(restore, in_force, _stored_picture_document(display), report):
        conn.execute("UPDATE displays SET hardware_restore='{}'::jsonb, changed_at=%s, changed_by='node' WHERE id=%s",
                     (now, display["d_id"]))
        notify_nodes_in(conn, _NODES_SEEING, (display["d_id"],))


# --- The Output report judge ---------------------------------------------------------------------

class OutputReportJudge:
    """`RecordJudge` for REPORT_STREAM: each newly recorded `output-…` report is recorded on its
    Output (`record_report`), and each `picture-…` report as its Output's picture report
    (`record_picture_report`), and a press on the Node's own page is taken up (power_store.py
    `take_press_in`, decision 0061), in the commit that records it; a record that is not a valid report
    for its key is logged with its coordinates and skipped. A Node's ports are recorded
    with a Player enrolled on it or none; a retired Node's are not. `wakes` tells this process's document source that the Node's facts changed.

    An Output report is also the one judge of an Output's loss (decision 0034, S4b part 2): one
    turning a bound Output's `connected` from True to False is a loss (`losses.lost_in`), one turning
    it from False or NULL to True while a loss of that Output is unresolved resolves it
    (`losses.restored_in`), each after `record_report` in this commit. NULL -> False (never seen
    connected) is neither. Lock order: what is due is decided unlocked (`outputs.connected` has this
    judge as its only writer and a Node's stream is judged serially, so the unlocked read is
    authoritative); only when a loss or a restore is due are Coordination then Runtime taken, before
    this judge's first row lock (the Node's `devices` row). Every other report takes neither advisory
    lock (issue #127)."""

    def __init__(self, wakes: DisplayWakes, *, losses: OutputLosses) -> None:
        self._wakes = wakes
        self._losses = losses

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        if stream != REPORT_STREAM or not items:
            return
        presses = tuple(press for item in items if (press := self._press_of(device_id, item)) is not None)
        reports = tuple(report for report in (self._report_of(device_id, stream, item) for item in items)
                        if report is not None)
        if not reports and not presses:
            return
        if _losses_due(conn, device_id, reports):
            acquire_runtime_locks(conn)
        if not hold_node_in(conn, device_id):
            log.info("output reports of %s: unknown or retired", device_id)
            return
        now = _CLOCK.now_in(conn)
        for report in reports:
            if isinstance(report, OutputReport):
                change = _connection_change(conn, device_id, report)
                record_report(conn, device_id, report, now)
                if change == "lost":
                    self._losses.lost_in(conn, device_id=device_id, output_id=report.output_id,
                                         cause_layer="display_host", cause_kind="output_disconnected",
                                         detail={"cause": "output_disconnected"}, at=now)
                elif change == "restored":
                    self._losses.restored_in(conn, device_id=device_id, output_id=report.output_id, at=now)
            else:
                record_picture_report(conn, device_id, report, now)
        for press in presses:
            take_press_in(conn, device_id, press, now)
        self._wakes.wake(device_id)

    @staticmethod
    def _press_of(device_id: str, item: Read) -> PowerPress | None:
        if item.subject.removeprefix(REPORT_SUBJECT) != POWER_PRESS_KEY or (item.headers or {}).get(KV_OPERATION_HEADER):
            return None
        try:
            return decode_stated_press(item.data)
        except ValueError as refused:
            log.warning("press refused: device=%s epoch=%s seq=%s: %s", device_id, item.token.epoch, item.token.seq, refused)
            return None

    @staticmethod
    def _report_of(device_id: str, stream: str, item: Read) -> OutputReport | PictureReport | None:
        key = item.subject.removeprefix(REPORT_SUBJECT)
        if not key.startswith(("output-", "picture-")) or (item.headers or {}).get(KV_OPERATION_HEADER):
            return None
        try:
            return _decoded_report(key, item.data)
        except ValueError as refused:
            log.warning("display report refused: device=%s stream=%s epoch=%s seq=%s key=%s: %s",
                        device_id, stream, item.token.epoch, item.token.seq, key, refused)
            return None


def _connection_change(conn: Any, device_id: str, report: OutputReport) -> str | None:
    """What `report` does to its Output's loss, from the connection recorded before it: "lost" (True
    -> False, a Frame bound there), "restored" (False or NULL -> True, a loss of that Output
    unresolved), else None. Read without a lock: `record_report` is `outputs.connected`'s only
    writer and the Node's stream is judged serially."""
    row = conn.execute(
        "SELECT o.connected, EXISTS (SELECT 1 FROM frames f WHERE f.device_id=o.device_id "  # noqa: S608
        "AND f.output_id=o.output_id) AS bound, EXISTS (SELECT 1 FROM output_losses l "
        "WHERE l.player_id=p.id AND l.output_id=o.output_id AND l.resolved_at IS NULL) AS lost "
        f"FROM outputs o {NODE_S_PLAYER.format(table='o')} WHERE o.device_id=%s AND o.output_id=%s",
        (device_id, report.output_id)).fetchone()
    before = None if row is None else row["connected"]
    if before is True and not report.connected and row["bound"]:
        return "lost"
    if before is not True and report.connected and row is not None and row["lost"]:
        return "restored"
    return None


def _losses_due(conn: Any, device_id: str, reports: tuple[OutputReport | PictureReport, ...]) -> bool:
    """Whether any Output report of the batch, taken in order, loses or restores an Output: each
    report's change judged against the connection the batch's earlier reports left."""
    connected: dict[str, bool | None] = {}
    for report in reports:
        if not isinstance(report, OutputReport):
            continue
        if report.output_id not in connected:
            if _connection_change(conn, device_id, report) is not None:
                return True
        elif connected[report.output_id] is not report.connected and (
                report.connected or connected[report.output_id] is True):
            return True
        connected[report.output_id] = report.connected
    return False


def _decoded_report(key: str, data: bytes) -> OutputReport | PictureReport:
    """The report a state-bucket record holds under `key` ("output-…" or "picture-…");
    ValueError for a record that is not a valid report for that key."""
    if key.startswith("output-"):
        report = decode_output_report(data)
        if output_report_key(report.output_id) != key:
            raise ValueError("output_report_key")
        return report
    picture = decode_picture_report(data)
    if picture_report_key(picture.output_id) != key:
        raise ValueError("picture_report_key")
    return picture


# --- The Output document source ------------------------------------------------------------------

class DisplayWakes:
    """Which Nodes' display facts changed: `wake` from any thread (the judge runs in a store worker
    thread), `after` on the event loop; `listen` carries other processes' commands (the operator
    API's NOTIFY). A count per Node, plus one for all, so a waiter never misses a wake that came
    between two waits."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {}
        self._all = 0
        self._waiters: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]] = {}

    def count(self, device_id: str) -> int:
        with self._lock:
            return self._counts.get(device_id, 0) + self._all

    def wake(self, device_id: str) -> None:
        with self._lock:
            self._counts[device_id] = self._counts.get(device_id, 0) + 1
            waiters = self._waiters.pop(device_id, [])
        self._set(waiters)

    def wake_all(self) -> None:
        """Every Node's facts may have changed (notifications may have been missed)."""
        with self._lock:
            self._all += 1
            waiters = [waiter for waiting in self._waiters.values() for waiter in waiting]
            self._waiters.clear()
        self._set(waiters)

    @staticmethod
    def _set(waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]) -> None:
        for loop, event in waiters:
            with contextlib.suppress(RuntimeError):   # that loop is closed: nobody waits there any more
                loop.call_soon_threadsafe(event.set)

    async def listen(self, dsn: str) -> None:
        """Until cancelled: `LISTEN OUTPUT_DOCUMENTS_CHANNEL` on one connection of its own and wake
        each notified Node. Every (re)connect wakes all, since notifications sent while no
        connection listened are lost; a lost connection is logged and retried."""
        await listen(dsn, OUTPUT_DOCUMENTS_CHANNEL, application=_LISTEN_APPLICATION, connected=self.wake_all,
                     notified=self.wake, retry_seconds=_LISTEN_RETRY_SECONDS)

    async def after(self, device_id: str, seen: int) -> int:
        """The Node's count, once it differs from `seen`."""
        loop = asyncio.get_running_loop()
        while True:
            event = asyncio.Event()
            with self._lock:
                count = self._counts.get(device_id, 0) + self._all
                if count != seen:
                    return count
                self._waiters.setdefault(device_id, []).append((loop, event))
            try:
                await event.wait()
            finally:
                with self._lock:
                    waiting = self._waiters.get(device_id, [])
                    if (loop, event) in waiting:
                        waiting.remove((loop, event))


class DisplayDocuments:
    """`DocumentSources` for both pipes: the fleet pipe's display desired bucket holds each Output's
    documents; every other stream, and the show pipe, is `{}`. Reads run behind the link stores'
    gate, in one transaction each. `trials` is what each Output's trial document carries (the
    Position trial's projection, injected: this module imports no `central.fleet` trial code)."""

    def __init__(self, stores: PgLinkStores, wakes: DisplayWakes, *, times: TransactionClock,
                 trials: TrialProjection) -> None:
        self._stores = stores
        self._wakes = wakes
        self._times = times
        self._trials = trials

    def source(self, serial: str, pipe: Pipe) -> DocumentSource:
        device_id = device_id_for_serial(serial)
        if device_id is None:
            raise ValueError("node_link_serial")
        if Pipe(pipe) is not Pipe.FLEET:
            return _NoDocuments()
        return _OutputDocuments(self._stores, self._wakes, device_id, self._times, self._trials)


class _NoDocuments:
    async def documents(self, stream: str) -> Mapping[str, bytes]:
        return {}

    async def changed(self) -> None:
        await asyncio.Event().wait()   # nothing here ever changes


class _OutputDocuments:
    def __init__(self, stores: PgLinkStores, wakes: DisplayWakes, device_id: str, times: TransactionClock,
                 trials: TrialProjection) -> None:
        self._stores = stores
        self._wakes = wakes
        self._device_id = device_id
        self._times = times
        self._trials = trials
        self._seen = wakes.count(device_id)

    async def documents(self, stream: str) -> Mapping[str, bytes]:
        if stream != DOCUMENT_STREAM:
            return {}
        return await self._stores.run(
            lambda conn: output_documents(conn, self._device_id, self._times.now_in(conn), trials=self._trials))

    async def changed(self) -> None:
        """When this Node's facts are woken, or at its next deadline (`_until_next_deadline`,
        measured from Central's clock, slept on this process's), so an ended test, an abandoned
        session's revert, a trial's lease and the timetable's roll forward reach the Pi with no
        other write and no reaper."""
        seen = self._seen
        remaining = await self._stores.run(
            lambda conn: _until_next_deadline(conn, self._device_id, self._times.now_in(conn), trials=self._trials))
        try:
            self._seen = await asyncio.wait_for(self._wakes.after(self._device_id, seen), remaining)
        except TimeoutError:
            return


def _until_next_deadline(conn: Any, device_id: str, now: float, *, trials: TrialProjection) -> float:
    """Seconds from Central's `now` until the earliest of: a live console test on the Node's
    Outputs ends, a picture session's idle deadline on a Display last seen on them, an active
    Position trial's idle or hard deadline on its Frames (`trials.next_deadline_in`), a setup by
    eye's lease or a hold's end on them (`next_setup_deadline_in`), the Node's
    timetables' first change after now (a hold's end is one when it changes the power; one that
    does not changes no document), and the next house midnight (the horizon moves), which always
    comes."""
    row = conn.execute(
        "SELECT least((SELECT min(r.ends_at) FROM frames f "
        "JOIN power_requests r ON r.frame_id=f.id WHERE f.device_id=%(device)s AND r.ends_at > %(now)s), "
        "(SELECT min((d.picture_session->>'idle_until')::float8) FROM outputs o "
        "JOIN displays d ON d.id=o.display_id WHERE o.device_id=%(device)s AND (d.picture_session->>'idle_until')::float8 > %(now)s)) AS deadline",
        {"device": device_id, "now": now}).fetchone()
    deadlines = [] if row["deadline"] is None else [row["deadline"]]
    setup = next_setup_deadline_in(conn, device_id, now)
    if setup is not None:
        deadlines.append(setup)
    trial = trials.next_deadline_in(conn, device_id=device_id, now=now)
    if trial is not None:
        deadlines.append(trial)
    house = house_time_in(conn)
    policy = power_policy_in(conn, now)
    deadlines.append(day_start(house, house_date(house, now) + timedelta(days=1)))
    for frame_id in _bound_frames(conn, device_id):
        following = frame_timetable(frame_id, policy, house, now).next_change_after(now)
        if following is not None:
            deadlines.append(following.at)
    return max(0.0, min(deadlines) - now)


def _bound_frames(conn: Any, device_id: str) -> tuple[str, ...]:
    return tuple(row["frame_id"] for row in conn.execute(
        "SELECT id AS frame_id FROM frames WHERE device_id=%s ORDER BY id", (device_id,)).fetchall())


def _power_test(row: Mapping[str, Any]) -> PowerTest | None:
    """The console test of a row selected with `r.id AS test_id, r.power AS test_power,
    r.for_seconds, r.ends_at` from power_requests `r` (None when the row has none)."""
    if row["test_id"] is None:
        return None
    return PowerTest(row["test_id"], Power(row["test_power"]), row["for_seconds"], row["ends_at"])


_TEST_COLUMNS: Final = "r.id AS test_id, r.power AS test_power, r.for_seconds, r.ends_at"
_TEST_JOIN: Final = f"LEFT JOIN power_requests r ON r.frame_id=f.id AND r.reason='{_CONSOLE_TEST}'"


def output_documents(conn: Any, device_id: str, now: float, *, trials: TrialProjection) -> dict[str, bytes]:
    """The Node's power setup (POWER_SETUP_KEY, decision 0059) and the pictures its displays keep
    (KEPT_PICTURES_KEY, decision 0060), first, so a Pi has them before the documents that changed with them, what it and its Frames are called
    (NODE_NAMES_KEY, decision 0064), and key -> encoded document for each Output of the
    Node at Central's `now`: its Output document,
    raising `document_change` only when its body differs from the one recorded, and its picture
    document, raising `picture_change` only when `picture_digest` differs (each its own columns of the
    Output row, so neither number moves with the other; the row is written, by `central`, only when
    a number rises). A bound Output carries its Frame's timetable
    (`frame_timetable` over `power_policy_in` and `house_time_in`), an unbound one
    `unbound_timetable`; each carries its bound Frame's turn (frames.turn), 0 unbound, so a turn
    raises `change` like a power edit, and its binding (`OutputBinding` of frames.id, generation and
    configuration_revision; None unbound), so a bind, unbind, rebind or Position Save raises it too; an Output with no Display seen gets `default_picture()` and no test
    pattern, one seen carries its live session's test pattern (`picture.session_test_pattern`). Its
    Frame region document (issue #124) carries `model.frame_region` of the bound Frame's Position,
    its screen (`frame_screen_px`) and its turn, null unbound or with no screen known, raising
    `region_change` only when `region_digest` differs: a saved Position or a new mode never raises
    the Output document's `change`. Its trial document (decision 0034, S4b part 3) carries the bound
    Frame's trial in force (`trials.trial_in`; None unbound), raising `trial_change` only when
    `_trial_digest` differs (the trial's identity, sequence, candidate and Central's deadlines,
    never its durations); on a rise it is encoded with the leases' durations from `now` and kept in
    `outputs.trial_document`, which is served unchanged between rises, so a wake never re-arms a
    lease on the Pi. Last, what a Node is told of presses on its own page (POWER_PRESS_KEY, decision
    0061): naming one as taken ends it there, so everything it changed is before it. A Node with no Player is served too (its ports are unbound); a retired one gets
    nothing. Lock order: the Node's `devices` row (FOR SHARE), then `frames` (every trial
    projected first, `record_sent_in` appending), then `outputs`."""
    if not hold_node_in(conn, device_id, "FOR SHARE"):
        return {}
    house = house_time_in(conn)
    policy = power_policy_in(conn, now)
    rows = conn.execute(
        "SELECT seen.output_id, seen.display_identity, f.id AS frame_id, f.name AS frame_name, f.generation AS frame_generation, "
        "f.configuration_revision AS frame_revision, d.id AS d_id, d.power_method, d.switch_input_on_power_on, d.never_off_on_other_input, d.power_switch, "
        f"{PICTURE_COLUMNS}, d.hardware_restore, {_SESSION_COLUMNS}, {SETUP_COLUMNS}, seen.document_change, seen.document_digest, "
        "seen.region_change, seen.region_digest, seen.picture_change, f.calibration, "
        "seen.trial_change, seen.trial_digest, seen.trial_document, "
        f"seen.picture_digest, COALESCE(f.turn, 0) AS turn, {_TEST_COLUMNS}, {SCREEN_COLUMNS} "
        "FROM outputs seen LEFT JOIN displays d ON d.id=seen.display_id "
        "LEFT JOIN frames f ON f.device_id=seen.device_id AND f.output_id=seen.output_id "
        f"{_TEST_JOIN} {SETUP_JOIN} WHERE seen.device_id=%(device)s ORDER BY seen.output_id",
        {"device": device_id}).fetchall()
    in_force = {row["frame_id"]: trials.trial_in(conn, frame_id=row["frame_id"], now=now)
                for row in rows if row["frame_id"] is not None and row["output_id"] in OUTPUT_IDS}
    documents: dict[str, bytes] = {
        POWER_SETUP_KEY: encode_power_setup(setup_of(
            policy, house, frozenset(row["frame_id"] for row in rows if row["frame_id"] is not None), now)),
        KEPT_PICTURES_KEY: encode_kept_pictures(KeptPictures(tuple(
            kept for row in rows if (kept := picture_to_keep(row, trying=_trying(row, now), now=now)) is not None))),
        NODE_NAMES_KEY: encode_node_names(NodeNames(node=node_names_in(conn)[device_id].called, frames=tuple(
            FedFrameName(output_id=row["output_id"], name=row["frame_name"])
            for row in rows if row["frame_name"] is not None and row["output_id"] in OUTPUT_IDS)))}
    for row in rows:
        output_id = row["output_id"]
        if output_id not in OUTPUT_IDS:
            continue
        timetable = (unbound_timetable(house, now) if row["frame_id"] is None
                     else frame_timetable(row["frame_id"], policy, house, now))
        binding = (None if row["frame_id"] is None
                   else OutputBinding(row["frame_id"], row["frame_generation"], row["frame_revision"]))
        projected = project_output(output_id, timetable=timetable, test=_power_test(row),
                                   settings=_settings(row), turn=row["turn"], binding=binding, now=now)
        digest = projected.digest()
        change = (row["document_change"] or 0) + (row["document_digest"] != digest)
        document = projected.at_change(change)
        if change != row["document_change"]:
            conn.execute(
                "UPDATE outputs SET document_change=%s, document_digest=%s, document=%s, changed_at=%s, "
                "changed_by='central' WHERE device_id=%s AND output_id=%s",
                (change, digest, Jsonb(_document_json(document)), now, device_id, output_id))
        documents[output_document_key(output_id)] = encode_output_document(document)

        region = None if row["frame_id"] is None else frame_region(
            row["frame_id"], Calibration.model_validate(row["calibration"]).fit, frame_screen_px(row), row["turn"])
        digest = region_digest(region)
        region_change = (row["region_change"] or 0) + (row["region_digest"] != digest)
        if region_change != row["region_change"]:
            conn.execute("UPDATE outputs SET region_change=%s, region_digest=%s, changed_at=%s, changed_by='central' "
                         "WHERE device_id=%s AND output_id=%s", (region_change, digest, now, device_id, output_id))
        documents[region_document_key(output_id)] = encode_region_document(
            FrameRegionDocument(output_id, region_change, region))

        trial = in_force.get(row["frame_id"])
        digest = _trial_digest(trial)
        if row["trial_digest"] != digest:
            trial_change = (row["trial_change"] or 0) + 1
            stored = json.loads(encode_trial_document(
                TrialDocument(output_id, trial_change, None if trial is None else trial.trial)))
            conn.execute("UPDATE outputs SET trial_change=%s, trial_digest=%s, trial_document=%s, changed_at=%s, "
                         "changed_by='central' WHERE device_id=%s AND output_id=%s",
                         (trial_change, digest, Jsonb(stored), now, device_id, output_id))
        else:
            stored = row["trial_document"]
        # The stored document's canonical bytes, the same on every read between rises.
        documents[trial_document_key(output_id)] = json.dumps(
            stored, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()

        picture = _picture_in_force(row, now)
        drawing = setup_test_pattern(row, now)
        pattern = None if _no_display(row) else drawing or session_test_pattern(picture_session(row), now)
        digest = picture_digest(picture, pattern)
        picture_change = (row["picture_change"] or 0) + (row["picture_digest"] != digest)
        wanted = picture_document(output_id, picture_change, picture, pattern)
        if picture_change != row["picture_change"]:
            conn.execute(
                "UPDATE outputs SET picture_change=%s, picture_digest=%s, picture_document=%s, changed_at=%s, "
                "changed_by='central' WHERE device_id=%s AND output_id=%s",
                (picture_change, digest, Jsonb(json.loads(encode_picture_document(wanted))), now, device_id,
                 output_id))
            # A setup's picture, or its "before", is a press, not a value sent.
            if not _no_display(row) and drawing is None and setup_plain_lux(row, now) is None:
                port = Port(device_id, output_id)
                append_sent_in(conn, port, picture_change, display_id=row["d_id"], frame_id=row["frame_id"], by="central",
                               record=sent_record(session=picture_session(row), now=now,
                                                  previous=latest_sent_in(conn, port), picture=picture,
                                                  test_pattern=pattern, display_id=row["d_id"]))
        documents[picture_document_key(output_id)] = encode_picture_document(wanted)
    documents[POWER_PRESS_KEY] = encode_press_terms(press_terms_in(conn, device_id, policy))
    return documents


def _trial_digest(trial: TrialInForce | None) -> str:
    """What raises an Output's `trial_change`: the trial's identity, sequence, candidate and
    Central's deadlines (a keepalive moves the idle one), never the durations sent."""
    return hashlib.sha256(json.dumps(None if trial is None else {
        "trial_id": str(trial.trial.trial_id), "generation": trial.trial.generation,
        "sequence": trial.trial.sequence, "candidate_sha256": trial.trial.candidate_sha256,
        "expires_at": trial.expires_at, "hard_expires_at": trial.hard_expires_at,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _picture_in_force(row: Mapping[str, Any], now: float) -> DisplayPicture:
    """What the picture document carries for the Display last seen on the Output: the picture in
    force (its open session's draft while live, `reverted` once the lease ran out with no Done;
    `picture.effective_picture`), under the Frame's hold unless a session is live (what is being
    changed is shown as it is; rules/kept_pictures.py `held`), under the signal range a setup tries, with a
    Revert's pending instruction beside it (`picture.with_restore`), or a new Display's (`default_picture`)
    when none was seen."""
    if _no_display(row):
        return default_picture()
    session = picture_session(row)
    plain = setup_plain_lux(row, now)
    if plain is not None:                   # a setup's "before": nothing corrected, as bright as the display draws it
        stored = stored_picture(row)
        return replace(stored, software=NEUTRAL_SOFTWARE, correction=IDENTITY_CORRECTION,
                       light=replace(stored.light, matched_lux=plain))
    hold = None if session is not None and session.lease.live(now) else setup_hold(row)
    picture = effective_picture(stored_picture(row), session, now)
    tried = setup_signal_range(row, now)
    return with_restore(held(picture if tried is None else replace(picture, signal_range=tried), hold, now),
                        {code: int(value) for code, value in row["hardware_restore"].items()})


def _trying(row: Mapping[str, Any], now: float) -> int | None:
    """What `KeptPicture.trying` says of the Display: None without a live session; else a number that rises
    every TRYING_SAID_SECONDS as the console keeps the session alive (read from its idle deadline). A setup's
    "before", and the signal range it tries, are tried the same way, by the sitting's lease."""
    if setup_plain_lux(row, now) is not None or setup_signal_range(row, now) is not None:
        return int(row["setup_lease_until"] // TRYING_SAID_SECONDS)
    session = picture_session(row)
    return (int(session.lease.idle_until // TRYING_SAID_SECONDS)
            if session is not None and session.lease.live(now) else None)


def _no_display(row: Mapping[str, Any]) -> bool:
    """No Display was seen on the Output of a row `output_documents` reads (its displays columns are null)."""
    return row["colour_temperature_kelvin"] is None


def _settings(row: Mapping[str, Any]) -> DisplaySettings | None:
    """The power settings of a displays row's columns (None when the row has none)."""
    if row["switch_input_on_power_on"] is None:
        return None
    return DisplaySettings(None if row["power_method"] is None else PowerMethod(row["power_method"]),
                           row["switch_input_on_power_on"], row["never_off_on_other_input"], row["power_switch"])


def _document_json(document: OutputDocument) -> dict[str, Any]:
    return json.loads(encode_output_document(document))


# --- The operator API's reads --------------------------------------------------------------------

def _display_view(row: Mapping[str, Any]) -> DisplayView:
    return DisplayView(
        id=row["id"], maker=row["maker"], product=row["product"], name=row["name"], serial=row["serial"],
        tied_to_frame=row["serial"] is None, modes=tuple(ModeView(**mode) for mode in row["modes"]),
        power_method=row["power_method"], switch_input_on_power_on=row["switch_input_on_power_on"],
        never_off_on_other_input=row["never_off_on_other_input"], power_switch=row["power_switch"],
        size_mm=_size_mm(row["width_mm"], row["height_mm"]))


class PgDisplayQueries:
    """`DisplayQueries` over PostgreSQL."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def frame_display(self, frame_id: str) -> FrameDisplayView:
        with self._db.transaction() as conn:
            frame = conn.execute(f"SELECT {POSITION_COLUMNS}, f.device_id, f.output_id, seen.connected, "  # noqa: S608
                                 f"seen.display_reported_at AS reported_at FROM frames f "
                                 f"{SEEN_DISPLAY_JOIN} WHERE f.id=%s", (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            displays = {row["id"]: row for row in conn.execute(
                "SELECT * FROM displays WHERE id=ANY(%s)",
                ([i for i in (frame["seen_display_id"], frame["position_display_id"]) if i is not None],)).fetchall()}
        display, position_display = displays.get(frame["seen_display_id"]), displays.get(frame["position_display_id"])
        return FrameDisplayView(
            frame_id=frame_id, readiness=frame_readiness(frame), device_id=frame["device_id"],
            output_id=frame["output_id"], display=None if display is None else _display_view(display),
            position_display=None if position_display is None else _display_view(position_display),
            connected=frame["connected"], reported_at=frame["reported_at"])

    def frame_power(self, frame_id: str) -> FramePowerView:
        with self._db.transaction() as conn:
            frame = conn.execute(
                f"SELECT f.device_id, f.output_id, seen.display_id, seen.display_report AS report, "  # noqa: S608
                f"d.power_method, d.switch_input_on_power_on, d.never_off_on_other_input, d.power_switch, seen.document, "
                f"{_TEST_COLUMNS} FROM frames f "
                f"{SEEN_DISPLAY_JOIN} "
                f"LEFT JOIN displays d ON d.id=seen.display_id "
                f"LEFT JOIN power_requests r ON r.frame_id=f.id AND r.reason='{_CONSOLE_TEST}' WHERE f.id=%s",
                (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            now = _CLOCK.now_in(conn)
            house = house_time_in(conn)
            presence = None if frame["device_id"] is None else (
                bus_links_in(conn, (frame["device_id"],))[frame["device_id"]])
            external = None if frame["device_id"] is None else _external_switch(conn, frame["device_id"], frame["output_id"])
        test = _power_test(frame)
        live = live_test(test, now)
        linked = None if presence is None else presence["linked"]
        document, report = _stored_document(frame), _stored_report(frame)
        status = power_status(bound=frame["device_id"] is not None, test=test, document=document,
                              report=report, now=now)
        settings = _settings(frame) or DEFAULT_SETTINGS
        return FramePowerView(
            frame_id=frame_id, status=status, device_id=frame["device_id"], output_id=frame["output_id"],
            display_id=frame["display_id"], power_method=settings.power_method,
            switch_input_on_power_on=settings.switch_input_on_power_on,
            never_off_on_other_input=settings.never_off_on_other_input, power_switch=settings.power_switch,
            external=external,
            answers=() if report is None else report.answers,
            method_in_use=None if report is None else report.method,
            test=None if live is None else PowerTestView(request_id=live.request_id, power=live.power,
                                                         for_seconds=live.for_seconds, ends_at=live.ends_at),
            result=power_result(test=test, document=document, report=report, now=now),
            in_force=in_force_view(report, house, live, now), linked=linked,
            # While the Node reads Offline, by the Node page's own rule (node_reach): Central's time of
            # its last answered read of the Node (node_bus_presence.py `BusLink`).
            last_heard_at=presence["last_heard"]
            if presence is not None and node_reach(presence) == "offline" else None)


def _power_switches(conn: Any, device_id: str) -> PowerSwitches | None:
    """What the Node last stated of its external controller (decision 0065). None: nothing Central holds, so its
    release may not have the method at all: such a Node cannot read a document that names it."""
    for latest in latest_values_in(conn, "display", POWER_SWITCH_KEY, device_id=device_id, of_players=False):
        return latest.decoded(decode_power_switches, "power switches")
    return None


def _can_switch_externally(conn: Any, display_id: UUID) -> bool:
    """Whether the external controller may be this display's method: it is already, or a Node it was seen on has it
    (one it has moved away from may be off or older), or no Node has seen it."""
    if conn.execute("SELECT 1 FROM displays WHERE id=%s AND power_method=%s",
                    (display_id, PowerMethod.EXTERNAL.value)).fetchone() is not None:
        return True
    nodes = [row["device_id"] for row in conn.execute(_NODES_SEEING, (display_id,)).fetchall()]
    return not nodes or any(_power_switches(conn, node) is not None for node in nodes)


def _external_switch(conn: Any, device_id: str, output_id: str) -> ExternalSwitchView | None:
    stated = _power_switches(conn, device_id)
    if stated is None:
        return None
    said = next((port.said for port in stated.ports if port.output_id == output_id), None)
    return ExternalSwitchView(reads=None if said is None else said.reads, waiting=None if said is None else said.waiting)


def display_switches_in(conn: Any) -> tuple[tuple[str, str, str], ...]:
    """(device, HDMI port, Home Assistant switch) of every display now on a port that an external controller
    switches and that has a switch chosen."""
    return tuple((row["device_id"], row["output_id"], row["power_switch"]) for row in conn.execute(
        "SELECT seen.device_id, seen.output_id, d.power_switch FROM outputs seen JOIN displays d ON d.id=seen.display_id "
        "WHERE d.power_method=%s AND d.power_switch IS NOT NULL AND seen.output_id=ANY(%s) ORDER BY 1, 2",
        (PowerMethod.EXTERNAL.value, list(OUTPUT_IDS))).fetchall())


@dataclass(frozen=True)
class FramePowerFacts:
    """What Central holds about a Frame's display power, read in one transaction: whether it is
    bound to an Output, its 1b console test, its Output's latest document and the Pi's latest
    report (None when there is none, or under an older schema major)."""
    bound: bool
    test: PowerTest | None
    document: OutputDocument | None
    report: OutputReport | None


def power_facts_in(conn: Any, frame_id: str) -> FramePowerFacts | None:
    """The Frame's power facts in the caller's transaction; None for an unknown Frame."""
    frame = conn.execute(
        f"SELECT f.device_id, seen.display_report AS report, seen.document, {_TEST_COLUMNS} FROM frames f "  # noqa: S608
        f"{SEEN_DISPLAY_JOIN} "
        f"LEFT JOIN power_requests r ON r.frame_id=f.id AND r.reason='{_CONSOLE_TEST}' WHERE f.id=%s",
        (frame_id,)).fetchone()
    if frame is None:
        return None
    return FramePowerFacts(bound=frame["device_id"] is not None, test=_power_test(frame),
                           document=_stored_document(frame), report=_stored_report(frame))


def power_facts_of_frames_in(conn: Any) -> dict[str, FramePowerFacts]:
    """Every Frame's power facts by Frame id, in the caller's transaction: `power_facts_in`'s read
    for the whole wall in one statement (a Frame's status, central/infra/frame_status_store.py)."""
    rows = conn.execute(
        f"SELECT f.id, f.device_id, seen.display_report AS report, seen.document, {_TEST_COLUMNS} FROM frames f "  # noqa: S608
        f"{SEEN_DISPLAY_JOIN} "
        f"LEFT JOIN power_requests r ON r.frame_id=f.id AND r.reason='{_CONSOLE_TEST}'").fetchall()
    return {row["id"]: FramePowerFacts(bound=row["device_id"] is not None, test=_power_test(row),
                                       document=_stored_document(row), report=_stored_report(row))
            for row in rows}


def _json_bytes(value: Mapping[str, Any]) -> bytes:
    """A wire record stored as JSONB, back to bytes its strict decoder reads."""
    return json.dumps(value, ensure_ascii=False).encode()


class PgDisplayCommands:
    """`DisplayCommands` over PostgreSQL. Each command wakes the worker's document source of every
    Node it changes, in its own transaction (`notify_nodes_in`)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def request_power_test(self, frame_id: str, *, by: Actor) -> PowerTestAccepted:
        request_id = uuid.uuid4()
        with self._db.transaction() as conn:
            frame = conn.execute("SELECT device_id FROM frames WHERE id=%s FOR NO KEY UPDATE",
                                 (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            if frame["device_id"] is None:
                raise DisplayRefused("frame_unbound", 409)
            now = _CLOCK.now_in(conn)
            conn.execute(
                "INSERT INTO power_requests(id, frame_id, power, reason, for_seconds, created_at, ends_at, created_by, "
                "changed_at, changed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (frame_id, reason) DO UPDATE SET id=EXCLUDED.id, power=EXCLUDED.power, "
                "for_seconds=EXCLUDED.for_seconds, created_at=EXCLUDED.created_at, ends_at=EXCLUDED.ends_at, "
                "created_by=EXCLUDED.created_by, changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
                (request_id, frame_id, Power.OFF.value, _CONSOLE_TEST, TEST_SECONDS, now,
                 now + TEST_SECONDS, by, now, by))
            notify_node_in(conn, frame["device_id"])
        return PowerTestAccepted(request_id=request_id, for_seconds=TEST_SECONDS)

    def end_power_test(self, frame_id: str) -> None:
        with self._db.transaction() as conn:
            frame = conn.execute("SELECT device_id FROM frames WHERE id=%s FOR NO KEY UPDATE",
                                 (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            ended = conn.execute("DELETE FROM power_requests WHERE frame_id=%s AND reason=%s RETURNING id",
                                 (frame_id, _CONSOLE_TEST)).fetchone()
            if ended is not None and frame["device_id"] is not None:
                notify_node_in(conn, frame["device_id"])

    def set_power_settings(self, display_id: UUID, settings: DisplayPowerSettings, *,
                           by: Actor) -> DisplayPowerSettings:
        with self._db.transaction() as conn:
            if settings.power_method is PowerMethod.EXTERNAL and not _can_switch_externally(conn, display_id):
                raise DisplayRefused("node_without_external_controller", 409)
            row = conn.execute(
                "UPDATE displays SET power_method=%s, switch_input_on_power_on=%s, never_off_on_other_input=%s, power_switch=%s, "
                "changed_at=%s, changed_by=%s "
                "WHERE id=%s RETURNING power_method, switch_input_on_power_on, never_off_on_other_input, power_switch",
                (None if settings.power_method is None else PowerMethod(settings.power_method).value,
                 settings.switch_input_on_power_on, settings.never_off_on_other_input, settings.power_switch, _CLOCK.now_in(conn), by,
                 display_id)).fetchone()
            if row is None:
                raise DisplayRefused("unknown_display", 404)
            notify_nodes_in(conn, _NODES_SEEING, (display_id,))
            notify_equipment_if_written_in(conn)       # Galleria is told which switch is the display's
        return DisplayPowerSettings(**row)


# --- The Picture tab (roadmap 1c's Live model; the picture split, slice S2) ----------------------

# The Output's recorded identity, latest picture document and picture report, joined to a Frame
# `f` (its binding) and SEEN_DISPLAY_JOIN.
_PICTURE_FACTS: Final = (
    "seen.display_identity AS seen_identity, seen.picture_change AS output_picture_change, "
    "seen.picture_document, seen.picture_report")

# A Frame `f` with its binding, the Display last seen on its Output, that Display's open session
# and the Output's picture facts.
_PICTURE_FRAME: Final = (
    f"SELECT f.id AS frame_id, f.device_id, seen.display_id, seen.connected, {_PICTURE_FACTS}, "  # noqa: S608
    f"d.id AS d_id, {PICTURE_COLUMNS}, {_SESSION_COLUMNS}, {SETUP_COLUMNS} FROM frames f "
    f"{SEEN_DISPLAY_JOIN} LEFT JOIN displays d ON d.id=seen.display_id {SETUP_JOIN}")

# A session (by its id, as text) with its Display and the picture facts of the Output of the Frame it
# was opened on.
_PICTURE_SESSION: Final = (
    f"SELECT {_SESSION_COLUMNS}, {PICTURE_COLUMNS}, {_PICTURE_FACTS} FROM displays d "  # noqa: S608
    "LEFT JOIN frames f ON f.id=d.picture_session->>'frame_id' "
    f"{SEEN_DISPLAY_JOIN} WHERE d.picture_session->>'id'=%s FOR UPDATE OF d")

_NODES_SEEING: Final = "SELECT DISTINCT device_id FROM outputs WHERE display_id=%s"


def _stored_document(row: Mapping[str, Any]) -> OutputDocument | None:
    """The recorded document; None when there is none, or it was written under an older schema
    major (the source rewrites it at its next read: no backwards compatibility)."""
    try:
        return None if row["document"] is None else decode_output_document(_json_bytes(row["document"]))
    except ValueError:
        return None


def _stored_report(row: Mapping[str, Any]) -> OutputReport | None:
    """The recorded report; None when there is none, or it was written under an older schema major."""
    try:
        return None if row["report"] is None else decode_output_report(_json_bytes(row["report"]))
    except ValueError:
        return None


def _stored_picture_document(row: Mapping[str, Any]) -> PictureDocument | None:
    """The Output's recorded picture document; None when there is none, or it is the placeholder
    migration 092 left (the source rewrites it at its next read)."""
    try:
        return None if row["picture_document"] is None else decode_picture_document(
            _json_bytes(row["picture_document"]))
    except ValueError:
        return None


def stored_picture_report(row: Mapping[str, Any]) -> PictureReport | None:
    """The Output's recorded picture report; None when there is none."""
    try:
        return None if row["picture_report"] is None else decode_picture_report(_json_bytes(row["picture_report"]))
    except ValueError:
        return None


def _offered(row: Mapping[str, Any]) -> tuple[HardwareSetting, ...] | None:
    """What the display recorded on the Output offers (`hardware.offered_for` of the Output's
    recorded identity and picture report); None: not known."""
    return offered_for(_identity(row["seen_identity"]), stored_picture_report(row))


def _hardware_view(row: HardwareRow) -> HardwareSettingView:
    offered, result = row.offered, row.result
    return HardwareSettingView(
        code=row.code, name=PICTURE_LIST[row.code], value=row.value,
        offered=None if offered is None else OfferedView(
            range=HardwareRangeView(kind=offered.range.kind, maximum=offered.range.maximum,
                                    choices=tuple(ChoiceView(value=choice.value, name=choice.name)
                                                  for choice in offered.range.choices)),
            current=offered.current),
        result=None if result is None else HardwareResultView(result=result.result, before=result.before,
                                                              after=result.after),
        changed_on_buttons=row.changed_on_buttons)


class PgPictureSessions:
    """`PictureQueries` and `PictureCommands` over PostgreSQL (displays with their open session, and
    the picture document and report on each Output row). Each write is stamped with the operator's
    `by`. The rules are central/displays/picture.py's and
    hardware.py's; every write locks the Display row and wakes the document source of every Node
    that last saw that Display, in its own transaction (`notify_nodes_in`)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def frame_picture(self, frame_id: str) -> FramePictureView:
        with self._db.transaction() as conn:
            row = conn.execute(_PICTURE_FRAME + " WHERE f.id=%s", (frame_id,)).fetchone()
            if row is None:
                raise DisplayRefused("unknown_frame", 404)
            now = _CLOCK.now_in(conn)
            session = picture_session(row)
            picture = default_picture() if row["d_id"] is None else tab_picture(stored_picture(row), session, now)
        document, report = _stored_picture_document(row), stored_picture_report(row)
        offered = _offered(row)
        answered = report is not None and hardware_answered(picture.hardware, document, report)
        live = session is not None and session.lease.live(now)
        status = picture_status(bound=row["device_id"] is not None and row["display_id"] is not None,
                                picture=picture if live else held(picture, setup_hold(row), now), document=document, report=report)
        signal = None if report is None or report.signal is None else SignalView(
            in_force=report.signal.in_force, result=report.signal.result,
            answered=signal_answered(document, report))
        ask = session_test_pattern(session, now)
        return FramePictureView(
            frame_id=frame_id, display_id=row["display_id"], status=status, connected=row["connected"],
            offered_known=offered is not None,
            hardware=tuple(_hardware_view(hardware) for hardware in hardware_rows(
                picture.hardware, offered, report.results if answered and report is not None else None,
                connected=row["connected"] is True)),
            software=software_view(picture.software), light=light_view(picture.light),
            signal_range=picture.signal_range, signal=signal,
            test_pattern=None if ask is None else TestPatternView(
                pattern=ask.pattern, state=test_pattern_state(ask, document, report)),
            test_pattern_seconds=TEST_PATTERN_SECONDS,
            session=_session_view(session) if live and session is not None else None)

    def begin_picture(self, frame_id: str, *, by: Actor) -> PictureSessionView:
        with self._db.transaction() as conn:
            frame = conn.execute(_PICTURE_FRAME + " WHERE f.id=%s FOR NO KEY UPDATE OF f", (frame_id,)).fetchone()
            if frame is None:
                raise DisplayRefused("unknown_frame", 404)
            if frame["device_id"] is None:
                raise DisplayRefused("frame_unbound", 409)
            display_id = frame["display_id"]
            if display_id is None:
                raise DisplayRefused("no_display", 409)
            now = _CLOCK.now_in(conn)
            if sitting_open_in(conn, now=now, frame_id=frame_id, display_id=display_id):
                raise DisplayRefused("setup_open", 409)
            stored = _fold_in(conn, display_id, now, by=by)
            if stored is None:
                raise DisplayRefused("session_open", 409)
            lease = begin_lease(now, idle_seconds=PICTURE_IDLE_SECONDS, hard_seconds=None)
            session = PictureSession(uuid.uuid4(), display_id, 1, stored, frame["output_picture_change"] or 0, {},
                                     frozenset(), frozenset(), lease, None, None)
            conn.execute("UPDATE displays SET picture_session=%s, changed_at=%s, changed_by=%s WHERE id=%s",
                         (Jsonb({**_session_json(session), "id": str(session.session_id), "frame_id": frame_id,
                                 "began_at_change": session.began_at_change, "created_at": now}),
                          now, by, display_id))
            notify_nodes_in(conn, _NODES_SEEING, (display_id,))
        return _session_view(session)

    def edit_hardware(self, session_id: UUID, edit: HardwareEdit, *, by: Actor) -> PictureSequence:
        with self._db.transaction() as conn:
            row, session, now = self._session_in(conn, session_id)
            changed = edited_hardware(session, edit.code, edit.value, offered=_offered(row),
                                      expected_sequence=edit.expected_sequence, now=now)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def edit_software(self, session_id: UUID, edit: SoftwareEdit, *, by: Actor) -> PictureSequence:
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            changed = edited_software(session, edit.setting, edit.value, expected_sequence=edit.expected_sequence,
                                      now=now)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def edit_light(self, session_id: UUID, edit: LightEdit, *, by: Actor) -> PictureSequence:
        """The Display's light, live on the Display. unknown_session, session_ended, stale_sequence."""
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            changed = edited_light(session, DisplayLight(
                matched_lux=edit.matched_lux, black=edit.black, glass=session.draft.light.glass),
                                   expected_sequence=edit.expected_sequence, now=now)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def edit_correction(self, session_id: UUID, edit: CorrectionEdit, *, by: Actor) -> PictureSequence:
        """The Display's correction, live on the Display. unknown_session, session_ended,
        stale_sequence, out_of_range."""
        try:
            correction = correction_from_wire({"tone": [list(curve) for curve in edit.tone],
                                               "matrix": list(edit.matrix)})
        except ValueError:
            raise PictureRefused("out_of_range", 422) from None
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            changed = edited_correction(session, correction, expected_sequence=edit.expected_sequence, now=now)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def edit_signal_range(self, session_id: UUID, edit: SignalRangeEdit, *, by: Actor) -> PictureSequence:
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            changed = edited_signal_range(session, edit.signal_range, expected_sequence=edit.expected_sequence,
                                          now=now)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def edit_test_pattern(self, session_id: UUID, edit: TestPatternEdit, *, by: Actor) -> PictureSequence:
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            changed = edited_test_pattern(session, edit.test_pattern, expected_sequence=edit.expected_sequence,
                                          now=now, level=edit.level)
            self._write_session_in(conn, changed, now, by=by)
        return PictureSequence(sequence=changed.sequence)

    def keep_picture_alive(self, session_id: UUID, *, by: Actor) -> PictureSessionView:
        with self._db.transaction() as conn:
            _row, session, now = self._session_in(conn, session_id)
            kept = kept_alive(session, now)
            _write_session(conn, kept, now, by=by)
        return _session_view(kept)

    def picture_done(self, session_id: UUID, *, by: Actor) -> None:
        with self._db.transaction() as conn:
            row, session, now = self._session_in(conn, session_id)
            _require_live(session, now)
            if not presented(session.draft, _stored_picture_document(row), stored_picture_report(row)):
                raise PictureRefused("not_presented_yet", 409)
            self._end_in(conn, session, now, by=by)

    def revert_picture(self, session_id: UUID, *, by: Actor) -> None:
        """End the session: the stored values stay, and the display is put back once
        (`picture.restore_of`), until the Pi answers it (`record_picture_report`)."""
        with self._db.transaction() as conn:
            row, session, now = self._session_in(conn, session_id)
            _require_live(session, now)
            _fold_session_in(conn, stored_picture(row), session, now, by=by)
            notify_nodes_in(conn, _NODES_SEEING, (session.display_id,))

    def restore_picture(self, session_id: UUID, request: PictureRestore, *, by: Actor) -> PictureRestoreResult:
        """`PictureCommands.restore_picture`: the entry through picture_history_store
        `picture_entry_in`, the rule `picture.restored` (offered: `_offered(row)`; light_recorded:
        the entry's), the session written as an edit's (`_write_session_in`, with
        `restored_from`)."""
        with self._db.transaction() as conn:
            row, session, now = self._session_in(conn, session_id)
            entry = picture_entry_in(conn, request.entry_id)
            if entry is None:
                raise DisplayRefused("unknown_entry", 404)
            result = restored(session, entry_id=entry.entry_id, entry_display_id=entry.display_id,
                              picture=entry.record.picture, light_recorded=entry.record.light_recorded,
                              offered=_offered(row), expected_sequence=request.expected_sequence, now=now)
            self._write_session_in(conn, result.session, now, by=by)
        return PictureRestoreResult(sequence=result.session.sequence, hardware_skipped=result.hardware_skipped,
                                    light_kept=result.light_kept)

    def copy_picture(self, frame_id: str, request: PictureCopyRequest, *, by: Actor) -> tuple[PictureCopyResult, ...]:
        with self._db.transaction() as conn:
            frames = {row["frame_id"]: row for row in conn.execute(
                _PICTURE_FRAME + " WHERE f.id=ANY(%s)", ([frame_id, *request.to_frames],)).fetchall()}
            if frame_id not in frames or any(target not in frames for target in request.to_frames):
                raise DisplayRefused("unknown_frame", 404)
            source = frames[frame_id]
            if source["display_id"] is None:
                raise DisplayRefused("no_display", 409)
            values, source_offered = stored_picture(source), _offered(source)
            now = _CLOCK.now_in(conn)
            outcomes = []
            for target in request.to_frames:
                display_id = frames[target]["display_id"]
                skipped: tuple[str, ...] = ()
                if display_id is None:
                    outcome = CopyOutcome.NO_DISPLAY
                elif display_id == source["display_id"]:
                    outcome = CopyOutcome.SAME_DISPLAY
                elif sitting_open_in(conn, now=now, display_id=display_id):
                    outcome = CopyOutcome.SESSION_OPEN      # being set up by eye: as if it were being edited
                elif (stored := _fold_in(conn, display_id, now, by=by)) is None:
                    outcome = CopyOutcome.SESSION_OPEN
                else:
                    result, skipped = copied(values, stored, source_offered=source_offered,
                                             target_offered=_offered(frames[target]))
                    write_picture(conn, display_id, copied_record(result), by=by)
                    notify_nodes_in(conn, _NODES_SEEING, (display_id,))
                    outcome = CopyOutcome.COPIED
                outcomes.append(PictureCopyResult(frame_id=target, outcome=outcome, hardware_skipped=skipped))
        return tuple(outcomes)

    @staticmethod
    def _session_in(conn: Any, session_id: UUID) -> tuple[Mapping[str, Any], PictureSession, float]:
        """The session's row (its Display locked) and rules' view; unknown_session when there is none."""
        row = conn.execute(_PICTURE_SESSION, (str(session_id),)).fetchone()
        if row is None:
            raise DisplayRefused("unknown_session", 404)
        session = picture_session(row)
        assert session is not None
        return row, session, _CLOCK.now_in(conn)

    @staticmethod
    def _write_session_in(conn: Any, session: PictureSession, now: float, *, by: Actor) -> None:
        _write_session(conn, session, now, by=by)
        notify_nodes_in(conn, _NODES_SEEING, (session.display_id,))

    @staticmethod
    def _end_in(conn: Any, session: PictureSession, now: float, *, by: Actor) -> None:
        """Done: store the session's draft on the Display (its kept-done entry beside it) and end the
        session, in one transaction."""
        write_picture(conn, session.display_id, done_record(session), by=by)
        conn.execute("UPDATE displays SET picture_session=NULL, changed_at=%s, changed_by=%s WHERE id=%s",
                     (now, by, session.display_id))
        notify_nodes_in(conn, _NODES_SEEING, (session.display_id,))


def _fold_session_in(conn: Any, stored: DisplayPicture, session: PictureSession, now: float, *,
                     by: Actor) -> dict[str, int]:
    """End `session` without Done: its one-time instruction (`picture.restore_of`) joins the
    Display's pending one, the stored values unchanged, and the session goes. The instruction."""
    restore = restore_of(stored, session)
    conn.execute("UPDATE displays SET hardware_restore = hardware_restore || %s, picture_session=NULL, "
                 "changed_at=%s, changed_by=%s WHERE id=%s", (Jsonb(restore), now, by, session.display_id))
    return restore


def _fold_in(conn: Any, display_id: UUID, now: float, *, by: Actor) -> DisplayPicture | None:
    """The Display's stored picture with its row locked, after folding a session whose lease ran out
    (`_fold_session_in`: the stored values unchanged); None while a live session holds it."""
    row = conn.execute(f"SELECT {PICTURE_COLUMNS}, {_SESSION_COLUMNS} FROM displays d "  # noqa: S608
                       "WHERE d.id=%s FOR NO KEY UPDATE OF d", (display_id,)).fetchone()
    stored, session = stored_picture(row), picture_session(row)
    if session is None:
        return stored
    if session.lease.live(now):
        return None
    _fold_session_in(conn, stored, session, now, by=by)
    return stored


def _require_live(session: PictureSession, now: float) -> None:
    if not session.lease.live(now):
        raise PictureRefused("session_ended", 410)


def _session_view(session: PictureSession) -> PictureSessionView:
    return PictureSessionView(session_id=session.session_id, sequence=session.sequence,
                              idle_until=session.lease.idle_until)


__all__ = ["DOCUMENT_STREAM", "OUTPUT_DOCUMENTS_CHANNEL", "POSITION_COLUMNS", "POSITION_FACTS", "REPORT_STREAM", "SEEN_DISPLAY_JOIN",
           "DisplayDocuments", "DisplayWakes", "FramePowerFacts", "OutputReportJudge", "PgDisplayCommands", "PgDisplayQueries",
           "PgPictureSessions",
           "commit_position", "frame_position", "frame_readiness", "frame_readiness_in",
           "output_documents",
           "power_facts_in", "power_facts_of_frames_in", "record_picture_report", "record_report", "resolve_output", "stored_picture_report", "write_picture"]
