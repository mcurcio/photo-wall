"""The log reader follows a journal and remembers where it got to (decision 0051; appliance/logs/runner.py).
A script stands for journalctl; the bus session is tests/integration's.

Mutation probes: write the cursor before the lines are sent -> the restart test loses a line; keep a line past
ENTRY_MAX -> the long-entry test reads it; ignore journalctl's end -> `follow` never returns.
"""
import json
import sys

from appliance.logs.runner import (
    ACK_SECONDS,
    ENTRY_MAX,
    IDLE_SECONDS,
    LogReader,
    follow,
    journal_command,
)
from contracts.node_logs import decode_log_batch

BOOT = "c" * 32


def _raw(n, text=None):
    return json.dumps({"MESSAGE": text or f"line {n}", "PRIORITY": "6", "_SYSTEMD_UNIT": "photo-wall-host.service",
                       "_BOOT_ID": BOOT, "__REALTIME_TIMESTAMP": str(n), "__CURSOR": f"at-{n}"}).encode() + b"\n"


def _said(sent):
    return [line.text for raw in sent for line in decode_log_batch(raw).lines]


def test_lines_are_sent_after_a_wait_and_the_place_is_kept_only_then(tmp_path):
    now, sent = [0.0], []
    cursor = tmp_path / "cursor"
    reader = LogReader(sent.append, waiting=lambda: 0, cursor_file=cursor, monotonic=lambda: now[0])
    assert reader.cursor() is None
    whole = _raw(1) + _raw(2)
    reader.read(whole[:30])
    reader.read(whole[30:])
    reader.turn()
    assert sent == [] and not cursor.exists() and 0 < reader.wait() <= 5
    now[0] = 5.0
    assert reader.wait() == 0
    reader.turn()
    assert _said(sent) == ["line 1", "line 2"]
    assert LogReader(sent.append, waiting=lambda: 0, cursor_file=cursor).cursor() == "at-2"


def test_the_place_is_kept_only_once_the_bus_has_the_lines(tmp_path):
    waiting, cursor = [1], tmp_path / "cursor"
    reader = LogReader(lambda raw: None, waiting=lambda: waiting[0], cursor_file=cursor)
    reader.read(_raw(1))
    reader.finish(0.0)
    assert not cursor.exists() and reader.wait() == ACK_SECONDS
    waiting[0] = 0
    reader.turn()
    assert cursor.read_text() == "at-1" and reader.wait() == IDLE_SECONDS


def test_lines_only_left_out_do_not_move_the_place(tmp_path, monkeypatch):
    monkeypatch.setattr("appliance.logs.lines.ALLOWANCE_BYTES", 10)
    cursor = tmp_path / "cursor"
    reader = LogReader(lambda raw: None, waiting=lambda: 0, cursor_file=cursor)
    reader.read(_raw(1))
    reader.finish()
    assert not cursor.exists()


def test_an_entry_too_long_or_not_json_is_skipped_and_the_next_is_read(tmp_path):
    sent = []
    reader = LogReader(sent.append, waiting=lambda: 0, cursor_file=tmp_path / "cursor")
    data = b"not json\n[1]\n" + _raw(1, "q" * (2 * ENTRY_MAX)) + _raw(2)
    for start in range(0, len(data), 60_000):
        reader.read(data[start:start + 60_000])
    reader.flush()
    assert _said(sent) == ["line 2"]


def test_it_ends_when_journalctl_does_with_everything_sent(tmp_path):
    sent = []
    reader = LogReader(sent.append, waiting=lambda: 0, cursor_file=tmp_path / "cursor")
    lines = (_raw(1) + _raw(2)).decode()
    command = (sys.executable, "-c", f"import sys; sys.stdout.write({lines!r}); sys.exit(3)")
    assert follow(reader, command) == 3
    assert _said(sent) == ["line 1", "line 2"] and reader.cursor() == "at-2"


def test_a_place_journalctl_refuses_is_forgotten_and_one_it_read_from_is_kept(tmp_path):
    cursor = tmp_path / "cursor"
    cursor.write_text("not a cursor")
    refuse = (sys.executable, "-c", "import sys; sys.exit(1)")
    assert follow(LogReader(lambda raw: None, waiting=lambda: 0, cursor_file=cursor), refuse) == 1
    assert not cursor.exists()
    stop = (sys.executable, "-c", f"import sys; sys.stdout.write({_raw(1).decode()!r}); sys.exit(1)")
    assert follow(LogReader(lambda raw: None, waiting=lambda: 0, cursor_file=cursor), stop) == 1
    assert cursor.read_text() == "at-1"


def test_it_asks_for_this_boot_from_its_start_or_after_the_kept_place():
    assert "--boot" in journal_command(None) and "--lines=all" in journal_command(None)
    assert not any(part.startswith("--after-cursor") for part in journal_command(None))
    assert journal_command("s=1;i=2")[-1] == "--after-cursor=s=1;i=2"
