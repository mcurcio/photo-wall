"""A Node's log as Central answers it (decision 0051; central/fleet/node_log.py).

Mutation probes: order by the Node's own time -> the wrong-clock line moves; read every device's records ->
the other Node's line shows; hide what is missing under a filter -> the filter test fails; answer `older` as
the last batch read rather than the last shown -> the paging test loses lines.
"""
import pytest
from fastapi.testclient import TestClient
from support.devices import seed_device

import central.fleet.node_log as node_log
from central.content_catalog.catalog import device_id_for_serial
from central.fleet.models import NodeControlError
from central.fleet.node_log import PgNodeLogs
from central.infra.events import GapEvent, RecordEvent, gap_events_in, record_events_in
from contracts.node_logs import (
    LOG_LINES_SUBJECT,
    LOG_RECORDS_STREAM,
    LogBatch,
    LogLine,
    encode_log_batch,
)

pytestmark = pytest.mark.db

SERIAL, OTHER_SERIAL = "10000000e0e0e001", "10000000e0e0e002"
DEVICE, OTHER = device_id_for_serial(SERIAL), device_id_for_serial(OTHER_SERIAL)
BOOT, LATER_BOOT = "a" * 32, "b" * 32


@pytest.fixture
def logs(registry):
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)
        seed_device(conn, OTHER, OTHER_SERIAL)
    return PgNodeLogs(registry.db)


def _line(text, level=6, at=100.0, source="photo-wall-player", repeated=1):
    return LogLine(at, source, level, text, repeated)


def _keep(registry, seq, *lines, device=DEVICE, boot=BOOT, left_out=0, data=None):
    raw = encode_log_batch(LogBatch(boot, lines, left_out)) if data is None else data
    with registry.db.transaction() as conn:
        record_events_in(conn, [RecordEvent(device, LOG_RECORDS_STREAM, "e1", seq, LOG_LINES_SUBJECT, None, {}, raw, 1000.0 + seq)])


def _said(view):
    return [entry.text for entry in view.entries]


def _page(logs, *, before=None, problems=False, find=""):
    return logs.page(DEVICE, before=before, problems=problems, find=find)


def test_newest_first_in_the_order_it_arrived_and_only_this_nodes(registry, logs):
    assert _page(logs) == node_log.NodeLogView(entries=(), older=None, kept=False)
    _keep(registry, 1, _line("first", at=9e8), _line("second", at=5.0))   # the clock was set back
    _keep(registry, 1, _line("elsewhere"), device=OTHER)
    _keep(registry, 2, _line("third", 4, repeated=3), boot=LATER_BOOT)
    view = _page(logs)
    assert _said(view) == ["third", "second", "first"] and view.older is None and view.kept
    assert [(e.kind, e.boot, e.repeated) for e in view.entries[:2]] == [("warning", LATER_BOOT, 3), ("information", BOOT, 1)]


def test_a_filter_looks_at_part_and_text_and_what_is_missing_always_shows(registry, logs):
    _keep(registry, 1, _line("all well"), _line("Camera lost", 3), _line("late", 4, source="kernel"))
    _keep(registry, 2, _line("camera back"), left_out=1)
    _keep(registry, 3, data=b"not a batch")
    with registry.db.transaction() as conn:
        gap_events_in(conn, [GapEvent(DEVICE, LOG_RECORDS_STREAM, "e1", 3, 4, 1004.0)])
    lost, left = "Part of the log did not reach Central.", "1 line is missing here: the Node logged faster than it sends."
    assert _said(_page(logs, problems=True)) == [lost, left, "late", "Camera lost"]
    assert _said(_page(logs, find=" CAMERA ")) == [lost, "camera back", left, "Camera lost"]
    assert _said(_page(logs, find="kernel")) == [lost, left, "late"]
    with registry.db.transaction() as conn:       # the bus started again: whether any was lost nobody knows
        gap_events_in(conn, [GapEvent(DEVICE, LOG_RECORDS_STREAM, "e1", 7, None, 1005.0)])
    assert _said(_page(logs, find="kernel"))[0] == node_log.BUS_STARTED_AGAIN
    nothing = _page(logs, before=1)
    assert nothing.entries == () and nothing.older is None


def test_pages_follow_on_without_a_line_lost_or_shown_twice(registry, logs, monkeypatch):
    monkeypatch.setattr(node_log, "PAGE_LINES", 5)
    monkeypatch.setattr(node_log, "_READ_BATCHES", 4)
    monkeypatch.setattr(node_log, "PAGE_BATCHES", 8)
    for seq in range(1, 13):
        _keep(registry, seq, _line(f"{seq}a"), _line(f"{seq}b", 4 if seq == 1 else 6))
    said, before = [], None
    while True:
        view = _page(logs, before=before)
        said += _said(view)
        if (before := view.older) is None:
            break
    assert said == [f"{seq}{part}" for seq in range(12, 0, -1) for part in "ba"]
    # A search with nothing in the batches it may look through says there is more.
    first = _page(logs, problems=True)
    assert first.entries == () and first.older is not None and first.kept
    assert _said(_page(logs, problems=True, before=first.older)) == ["1b"]


def test_the_file_is_oldest_first_and_says_each_start(registry, logs, monkeypatch):
    monkeypatch.setattr(node_log, "_READ_BATCHES", 1)
    _keep(registry, 1, _line("one\ntwo", 3), _line("again", repeated=2))
    _keep(registry, 2, _line("up"), boot=LATER_BOOT)
    assert "".join(logs.text(DEVICE)) == (
        f"--- the Node started ({BOOT}) ---\n"
        "1970-01-01T00:01:40.000Z ERROR       photo-wall-player: one\n    two\n"
        "1970-01-01T00:01:40.000Z INFORMATION photo-wall-player: again (repeated 2 times)\n"
        f"--- the Node started ({LATER_BOOT}) ---\n"
        "1970-01-01T00:01:40.000Z INFORMATION photo-wall-player: up\n")


def test_a_node_central_does_not_know_is_refused(logs):
    for read in (lambda: logs.page("node-unknown", before=None, problems=False, find=""), lambda: logs.text("node-unknown")):
        with pytest.raises(NodeControlError, match="node_device_unavailable"):
            read()


def test_the_routes_ask_for_the_operator_and_answer_the_page_and_the_file(registry, logs):
    from central.app import create_app
    _keep(registry, 1, _line("hello"))
    path = f"/v1/operator/node/devices/{DEVICE}/log"
    with TestClient(create_app(registry.db, admin_token="t" * 32)) as client:
        assert client.get(path).status_code == client.get(path + ".txt").status_code == 401
        signed = {"Authorization": "Bearer " + "t" * 32}
        assert [e["text"] for e in client.get(path, headers=signed).json()["entries"]] == ["hello"]
        saved = client.get(path + ".txt", headers=signed)
        assert saved.text.endswith("hello\n") and saved.headers["content-disposition"].startswith("attachment")
        assert client.get(path + "?before=0", headers=signed).status_code == 422
