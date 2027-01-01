"""Central recognises a display from each Output's EDID (roadmap 1b, slice C1; owner q2, 2026-10-10).

Every report travels the real path: a `PgLinkStore` commit on the display line's state bucket, whose
`OutputReportJudge` records it on its Output in the same transaction. Bindings go through the
Registry. (1) A display with a usable serial is the same Display on another Pi, settings and all.
(2) A display with no usable serial is tied to its Frame: the same Display through a Pi swap, a new
one on another Frame. (3) The owner's case: two identical no-serial monitors on one Pi's two ports
are two Displays. (4) On an unbound Output it is pending until the Output is bound. (5) An unplug or
a blip keeps the Display and identity recorded. (6) Two Outputs reporting one serial at once make it
shared. (7) The Output document's change rises only when its body changes.
"""
from __future__ import annotations

import asyncio
import base64
import itertools
import threading
import time
import uuid

import psycopg
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from support.devices import node_of, seed_device
from support.frames import frame_create
from support.node_statements import link_commits
from support.trial_bus import worker_trials

from central import registry as registry_module
from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.coordination import OutputLossLedger
from central.db import DatabaseTransactionClock
from central.infra.display_store import (
    DOCUMENT_STREAM,
    REPORT_STREAM,
    DisplayDocuments,
    DisplayWakes,
    OutputReportJudge,
    record_report,
)
from central.infra.node_link_store import PgLinkStores
from central.registry import Enrollment, OutputReport, enrollment_message
from contracts.node_calibration import trial_document_key
from contracts.node_kept_pictures import KEPT_PICTURES_KEY
from contracts.node_link import Pipe
from contracts.node_names import NODE_NAMES_KEY, decode_node_names
from contracts.node_output import (
    BEST_DETECTED,
    DisplayIdentity,
    DisplayMode,
    Power,
    PowerMethod,
    decode_output_document,
    encode_output_report,
    output_document_key,
    output_report_key,
    region_document_key,
)
from contracts.node_output import OutputReport as WireReport
from contracts.node_picture import picture_document_key
from contracts.node_power import POWER_SETUP_KEY
from contracts.node_press import POWER_PRESS_KEY
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

ADMIN = "test-operator-" + "x" * 40
AUTH = {"Authorization": "Bearer " + ADMIN}
EPOCH = "0123456789abcdef"
MODE = (DisplayMode(1920, 1080, 60000, preferred=True),)
SERIAL_DISPLAY = DisplayIdentity("DEL", 41200, "DELL U2720Q", "CN0F1X7K")
NO_SERIAL = DisplayIdentity("XYM", 5475, "MNN", None)          # the test Pi's portable monitor (spike)
_SEQ = itertools.count(1)


def enroll_pi(registry, serial: str) -> str:
    """A Pi with two HDMI ports, enrolled under its bus serial's device id; its player id."""
    device_id = device_id_for_serial(serial)
    with registry.db.transaction() as conn:
        seed_device(conn, device_id, serial)
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw().hex()
    boot_id = str(uuid.uuid4())
    nonce = registry.challenge(public)["nonce"]
    outputs = tuple(OutputReport(output_id=f"HDMI-A-{i + 1}", width_px=1920, height_px=1080) for i in range(2))
    request = Enrollment(public_key=public, nonce=nonce, outputs=outputs, device_id=device_id, boot_id=boot_id,
                         signature=base64.b64encode(key.sign(enrollment_message(
                             nonce, outputs, device_id, boot_id))).decode())
    return registry.enroll(request)["player_id"]


def _enrolment(registry, device_id: str) -> Enrollment:
    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw().hex()
    boot_id = str(uuid.uuid4())
    nonce = registry.challenge(public)["nonce"]
    outputs = tuple(OutputReport(output_id=f"HDMI-A-{i + 1}", width_px=1920, height_px=1080) for i in range(2))
    return Enrollment(public_key=public, nonce=nonce, outputs=outputs, device_id=device_id, boot_id=boot_id,
                      signature=base64.b64encode(key.sign(enrollment_message(nonce, outputs, device_id, boot_id))).decode())


def _frame(registry, frame_id: str) -> str:
    registry.create_frame(frame_create(frame_id), by="console")
    return frame_id


def _generation(registry, frame_id: str) -> int:
    with registry.db.transaction() as conn:
        return conn.execute("SELECT generation FROM frames WHERE id=%s", (frame_id,)).fetchone()["generation"]


def _bind(registry, frame_id: str, player_id: str, output_id: str) -> None:
    registry.bind(frame_id, node_of(registry, player_id), output_id, expected_generation=_generation(registry, frame_id), by="console")


def _unbind(registry, frame_id: str) -> None:
    registry.unbind(frame_id, expected_generation=_generation(registry, frame_id), by="console")


def _report(registry, serial: str, output_id: str, identity: DisplayIdentity | None, *, connected: bool = True,
            data: bytes | None = None, current_mode: tuple[int, int] | None = None) -> None:
    """The Pi's Output report, recorded by Central's link store on the display line's state bucket."""
    report = WireReport(output_id, connected, identity, MODE if identity else (), (), None, None, None, None,
                        None, current_mode)
    token = Token(EPOCH, next(_SEQ))
    read = Read(token, "$KV.state_display." + output_report_key(output_id), {},
                encode_output_report(report) if data is None else data)
    link_commits(registry.db, serial, Pipe.FLEET, REPORT_STREAM, Batch((read,), token, False),
                 {REPORT_STREAM: OutputReportJudge(DisplayWakes(), losses=OutputLossLedger())})


def _seen(registry, player_id: str, output_id: str) -> dict:
    """The Output's row joined to the Display recorded there."""
    with registry.db.transaction() as conn:
        return conn.execute(
            "SELECT o.connected, o.display_identity AS identity, o.display_id, d.serial, d.frame_id, d.power_method, "
            "d.switch_input_on_power_on, d.never_off_on_other_input, d.modes FROM outputs o "
            "LEFT JOIN displays d ON d.id=o.display_id WHERE o.device_id=(SELECT device_id FROM players WHERE id=%s) AND o.output_id=%s",
            (player_id, output_id)).fetchone()


def _sql(registry, sql: str, params=()) -> list[dict]:
    with registry.db.transaction() as conn:
        cursor = conn.execute(sql, params)
        return cursor.fetchall() if cursor.description else []


def _documents(registry, serial: str, pipe: Pipe = Pipe.FLEET) -> dict:
    stores = PgLinkStores(registry.db)
    source = DisplayDocuments(stores, DisplayWakes(), times=DatabaseTransactionClock(),
                              trials=worker_trials(registry.db)).source(serial, pipe)
    return asyncio.run(source.documents(DOCUMENT_STREAM))


def test_a_display_with_a_usable_serial_keeps_its_settings_on_another_pi(registry):
    pi_a, pi_b = enroll_pi(registry, "pi-a"), enroll_pi(registry, "pi-b")
    _report(registry, "pi-a", "HDMI-A-1", SERIAL_DISPLAY)
    first = _seen(registry, pi_a, "HDMI-A-1")
    assert first["display_id"] is not None and first["serial"] == "CN0F1X7K" and first["frame_id"] is None
    _sql(registry, "UPDATE displays SET power_method='ddc-ci', switch_input_on_power_on=false WHERE id=%s",
         (first["display_id"],))

    _report(registry, "pi-a", "HDMI-A-1", None, connected=False)   # unplugged from Pi A
    _report(registry, "pi-b", "HDMI-A-2", SERIAL_DISPLAY)           # and plugged into Pi B

    moved = _seen(registry, pi_b, "HDMI-A-2")
    assert moved["display_id"] == first["display_id"]
    assert (moved["power_method"], moved["switch_input_on_power_on"]) == ("ddc-ci", False)
    document = decode_output_document(_documents(registry, "pi-b")[output_document_key("HDMI-A-2")])
    assert (document.method, document.switch_input_on_power_on) == (PowerMethod.DDC_CI, False)
    assert _sql(registry, "SELECT count(*) AS n FROM displays")[0]["n"] == 1


def test_a_display_without_a_serial_is_tied_to_the_frame_it_feeds(registry):
    pi_a, pi_b = enroll_pi(registry, "pi-a"), enroll_pi(registry, "pi-b")
    frame, other = _frame(registry, "kitchen"), _frame(registry, "hall")
    _bind(registry, frame, pi_a, "HDMI-A-1")
    _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
    first = _seen(registry, pi_a, "HDMI-A-1")
    assert first["display_id"] is not None and (first["serial"], first["frame_id"]) == (None, frame)
    _sql(registry, "UPDATE displays SET power_method='hdmi-cec' WHERE id=%s", (first["display_id"],))

    # A Pi swap: the Frame is rebound to Pi B's port, the same display on it.
    _unbind(registry, frame)
    _bind(registry, frame, pi_b, "HDMI-A-1")
    _report(registry, "pi-b", "HDMI-A-1", NO_SERIAL)
    assert _seen(registry, pi_b, "HDMI-A-1")["display_id"] == first["display_id"]

    # The display moved to another Frame starts over: a new Display with default settings.
    _bind(registry, other, pi_b, "HDMI-A-2")
    _report(registry, "pi-b", "HDMI-A-2", NO_SERIAL)
    moved = _seen(registry, pi_b, "HDMI-A-2")
    assert moved["display_id"] not in (None, first["display_id"]) and moved["frame_id"] == other
    assert (moved["power_method"], moved["switch_input_on_power_on"], moved["never_off_on_other_input"]) == (
        None, True, True)

    # So does the display left on Pi A's port when another Frame is bound there: no report needed.
    third = _frame(registry, "landing")
    _bind(registry, third, pi_a, "HDMI-A-1")
    rebound = _seen(registry, pi_a, "HDMI-A-1")
    assert rebound["display_id"] not in (first["display_id"], moved["display_id"]) and rebound["frame_id"] == third


def test_two_identical_monitors_without_a_serial_on_one_pi_are_two_displays(registry):
    """Owner, 2026-10-10: "There might be duplicate make/model attached to both pi HDMI's"."""
    pi = enroll_pi(registry, "pi-a")
    left, right = _frame(registry, "left"), _frame(registry, "right")
    _bind(registry, left, pi, "HDMI-A-1")
    _bind(registry, right, pi, "HDMI-A-2")
    _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
    _report(registry, "pi-a", "HDMI-A-2", NO_SERIAL)
    one, two = _seen(registry, pi, "HDMI-A-1"), _seen(registry, pi, "HDMI-A-2")
    assert None not in (one["display_id"], two["display_id"]) and one["display_id"] != two["display_id"]
    assert (one["frame_id"], two["frame_id"]) == (left, right)


def test_a_display_without_a_serial_on_an_unbound_output_is_pending_until_bound(registry):
    pi = enroll_pi(registry, "pi-a")
    frame = _frame(registry, "kitchen")
    _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
    pending = _seen(registry, pi, "HDMI-A-1")
    assert pending["display_id"] is None and pending["identity"]["maker"] == "XYM"
    assert _sql(registry, "SELECT count(*) AS n FROM displays")[0]["n"] == 0

    _bind(registry, frame, pi, "HDMI-A-1")
    resolved = _seen(registry, pi, "HDMI-A-1")
    assert resolved["display_id"] is not None and resolved["frame_id"] == frame
    assert resolved["modes"] == [{"width": 1920, "height": 1080, "refresh_millihertz": 60000, "preferred": True}]


def test_an_unplug_or_a_blip_keeps_the_display_recorded(registry):
    pi = enroll_pi(registry, "pi-a")
    _bind(registry, _frame(registry, "kitchen"), pi, "HDMI-A-1")
    _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
    before = _seen(registry, pi, "HDMI-A-1")
    _report(registry, "pi-a", "HDMI-A-1", None, connected=False)   # unplug, or the HDMI signal blips
    after = _seen(registry, pi, "HDMI-A-1")
    assert after["connected"] is False
    assert (after["display_id"], after["identity"]) == (before["display_id"], before["identity"])
    _report(registry, "pi-a", "HDMI-A-1", None)                      # connected, EDID unreadable now
    assert _seen(registry, pi, "HDMI-A-1")["display_id"] == before["display_id"]


def test_one_serial_reported_by_two_outputs_at_once_is_shared(registry):
    pi = enroll_pi(registry, "pi-a")
    left, right = _frame(registry, "left"), _frame(registry, "right")
    _bind(registry, left, pi, "HDMI-A-1")
    _bind(registry, right, pi, "HDMI-A-2")
    _report(registry, "pi-a", "HDMI-A-1", SERIAL_DISPLAY)
    _report(registry, "pi-a", "HDMI-A-2", SERIAL_DISPLAY)
    assert _sql(registry, "SELECT maker, product, serial FROM displays WHERE shared_serial") == [
        {"maker": "DEL", "product": 41200, "serial": "CN0F1X7K"}]
    second = _seen(registry, pi, "HDMI-A-2")
    assert (second["serial"], second["frame_id"]) == (None, right)
    assert second["display_id"] != _seen(registry, pi, "HDMI-A-1")["display_id"]


def _spare(registry) -> str:
    enroll_pi(registry, "pi-spare")
    return "pi-spare"


def test_a_node_is_told_what_it_and_its_frames_are_called_and_told_again_after_a_rename(registry, monkeypatch):
    """Decision 0064. Mutation probe: drop the wake from `rename_frame` or `name_node` -> `woken` is short."""
    woken: list[str] = []
    monkeypatch.setattr(registry_module, "wake_every_node_in", lambda conn: woken.append("every"))
    pi = enroll_pi(registry, "pi-a")
    kitchen = _frame(registry, "kitchen")
    _bind(registry, kitchen, pi, "HDMI-A-2")

    def told():
        names = decode_node_names(_documents(registry, "pi-a")[NODE_NAMES_KEY])
        return names.node, [(each.output_id, each.name) for each in names.frames]

    registry.rename_frame(kitchen, "Mantel", by="console")
    assert told() == ("Mantel Node", [("HDMI-A-2", "Mantel")])
    registry.name_node(device_id_for_serial("pi-a"), "Mantel", by="console")
    assert told() == ("Mantel", [("HDMI-A-2", "Mantel")]) and woken == ["every", "every"]
    registry.retire(device_id_for_serial(_spare(registry)), by="console")
    assert len(woken) == 3                      # its name is free for another to be called by


def test_the_output_document_changes_only_when_its_body_does(registry):
    pi = enroll_pi(registry, "pi-a")
    _bind(registry, _frame(registry, "kitchen"), pi, "HDMI-A-1")
    first = _documents(registry, "pi-a")
    assert sorted(first) == sorted([output_document_key("HDMI-A-1"), output_document_key("HDMI-A-2"),
                             picture_document_key("HDMI-A-1"), picture_document_key("HDMI-A-2"), KEPT_PICTURES_KEY, NODE_NAMES_KEY, POWER_SETUP_KEY, POWER_PRESS_KEY,
                             region_document_key("HDMI-A-1"), region_document_key("HDMI-A-2"),
                             trial_document_key("HDMI-A-1"), trial_document_key("HDMI-A-2")])
    document = decode_output_document(first[output_document_key("HDMI-A-1")])
    assert (document.change, document.method, document.power.now, document.power.test) == (
        1, BEST_DETECTED, Power.ON, None)
    assert _documents(registry, "pi-a") == first                     # unchanged: the same bytes, change 1

    _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
    seen = _documents(registry, "pi-a")
    # A Display with default settings: only the region moves (its preferred mode is the screen now), and the
    # Pi is to keep the Display's picture from now on (decision 0060).
    still = [key for key in first if key != KEPT_PICTURES_KEY and not key.startswith("region-")]
    assert {key: seen[key] for key in still} == {key: first[key] for key in still}
    assert seen[KEPT_PICTURES_KEY] != first[KEPT_PICTURES_KEY]
    _sql(registry, "UPDATE displays SET power_method='signal-off'")
    changed = decode_output_document(_documents(registry, "pi-a")[output_document_key("HDMI-A-1")])
    assert (changed.change, changed.method) == (2, PowerMethod.SIGNAL_OFF)
    again = decode_output_document(_documents(registry, "pi-a")[output_document_key("HDMI-A-1")])
    assert again.change == 2
    assert decode_output_document(_documents(registry, "pi-a")[output_document_key("HDMI-A-2")]).change == 1
    assert _documents(registry, "pi-a", Pipe.SHOW) == {}


def test_an_undecodable_report_is_skipped_and_the_rest_recorded(registry):
    pi = enroll_pi(registry, "pi-a")
    _report(registry, "pi-a", "HDMI-A-1", None, data=b'{"not": "a report"}')
    assert _seen(registry, pi, "HDMI-A-1")["connected"] is None   # the enrolled Output, no report recorded
    assert _sql(registry, "SELECT cursors ? %s AS drained FROM node_links", (REPORT_STREAM,)) == [{"drained": True}]


def test_the_hardware_tab_reads_the_display_on_a_frames_output(registry):
    pi = enroll_pi(registry, "pi-a")
    frame = _frame(registry, "kitchen")
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)) as client:
        assert client.get("/v1/operator/frames/nowhere/display", headers=AUTH).json() == {"error": "unknown_frame"}
        unbound = client.get(f"/v1/operator/frames/{frame}/display", headers=AUTH).json()
        assert (unbound["readiness"], unbound["display"], unbound["connected"]) == ("unbound", None, None)
        _bind(registry, frame, pi, "HDMI-A-1")
        _report(registry, "pi-a", "HDMI-A-1", NO_SERIAL)
        response = client.get(f"/v1/operator/frames/{frame}/display", headers=AUTH)
        assert response.status_code == 200
        body = response.json()
        assert (body["device_id"], body["output_id"], body["connected"]) == (node_of(registry, pi), "HDMI-A-1", True)
        assert {key: body["display"][key] for key in ("maker", "product", "name", "serial", "tied_to_frame")} == {
            "maker": "XYM", "product": 5475, "name": "MNN", "serial": None, "tied_to_frame": True}
        assert client.get(f"/v1/operator/frames/{frame}/display").status_code == 401


def test_an_unchanged_output_report_writes_nothing(registry):
    """(8) Decision 0034: the judge writes an Output row only when a column it holds changes. Read
    again, the report a port last stated takes no transaction id (neither a write nor a row lock);
    a changed one is recorded, stamped by the Pi. Mutation probe: write the Output row unconditionally
    in `record_report` -> a transaction id is taken and this fails."""
    player, device_id = enroll_pi(registry, "pi-quiet"), device_id_for_serial("pi-quiet")
    _bind(registry, _frame(registry, "quiet"), player, "HDMI-A-1")
    _report(registry, "pi-quiet", "HDMI-A-1", SERIAL_DISPLAY)
    report = WireReport("HDMI-A-1", True, SERIAL_DISPLAY, MODE, (), None, None, None, None, None, None)
    with registry.db.transaction() as conn:
        record_report(conn, device_id, report, 5000.0)
        assert conn.execute("SELECT pg_current_xact_id_if_assigned() AS xid").fetchone()["xid"] is None
    changed = WireReport("HDMI-A-1", False, None, (), (), None, None, None, None, None, None)
    with registry.db.transaction() as conn:
        record_report(conn, device_id, changed, 5000.0)
        assert conn.execute("SELECT pg_current_xact_id_if_assigned() AS xid").fetchone()["xid"] is not None
    [row] = _sql(registry, "SELECT connected, display_reported_at, changed_at, changed_by FROM outputs "
                           "WHERE device_id=%s AND output_id='HDMI-A-1'", (device_id,))
    assert (row["connected"], row["display_reported_at"], row["changed_at"], row["changed_by"]) == (
        False, 5000.0, 5000.0, "node")


def test_a_bind_and_an_enrolment_take_the_nodes_row_first_as_the_report_judge_does(registry):
    """Two-session: while a judge holds the Node's `devices` row (central/infra/node_players.py
    `hold_node_in`), a bind that moves a Frame to the Node's other port, and an enrolment, wait on that row
    before taking `frames` or `players`, so neither can lock them in the judge's opposite order (it ended
    in DeadlockDetected). Mutation probe: drop `hold_node_in` from Registry.bind or Registry.enroll ->
    it never waits on the Node's row."""
    pi = enroll_pi(registry, "pi-a")
    device = node_of(registry, pi)
    _bind(registry, _frame(registry, "hall"), pi, "HDMI-A-1")
    generation = _generation(registry, "hall")
    for name, write, row_sql in (
            ("bind", lambda: registry.bind("hall", device, "HDMI-A-2", expected_generation=generation, by="console"),
             "SELECT 1 FROM frames WHERE id='hall' FOR UPDATE NOWAIT"),
            ("enrol", lambda: registry.enroll(_enrolment(registry, device)),
             "SELECT 1 FROM players WHERE device_id=%(device)s FOR UPDATE NOWAIT")):
        outcome: dict[str, object] = {}

        def run(write=write, outcome=outcome) -> None:
            try:
                outcome["answer"] = write()
            except Exception as error:   # noqa: BLE001 - reported below
                outcome["error"] = error

        with psycopg.connect(registry.db.dsn) as judge:
            judge.execute("SELECT 1 FROM devices WHERE device_id=%s FOR NO KEY UPDATE", (device,))
            writer = threading.Thread(target=run)
            writer.start()
            deadline = time.monotonic() + 10
            while not judge.execute("SELECT 1 FROM pg_stat_activity WHERE %s = ANY(pg_blocking_pids(pid))",
                                    (judge.info.backend_pid,)).fetchone():   # the writer waits on this judge
                assert time.monotonic() < deadline, f"{name} never waited on the Node's row"
                time.sleep(0.02)
            judge.execute(row_sql, {"device": device})    # not taken: the writer waits on the Node's row first
            judge.rollback()
        writer.join(10)
        assert "error" not in outcome, (name, outcome)
