"""Which journal entries leave the Node and how they are gathered (decision 0051; appliance/logs/lines.py).

Mutation probes: send information from every source -> the choice test fails; let information draw the whole
allowance -> the warning after a flood is left out; drop the traceback memory -> its lines read as information.
"""
import json
import math
from dataclasses import replace

import pytest

from appliance.logs.lines import ALLOWANCE_BYTES, FLUSH_SECONDS, Chooser, Gathering
from contracts.node_logs import (
    LOG_BATCH_BYTES,
    LOG_BATCH_LINES,
    LOG_TEXT_MAX,
    LogBatch,
    LogLine,
    decode_log_batch,
    encode_log_batch,
)

BOOT = "a" * 32


def _entry(text, *, unit="photo-wall-player.service", level="6", **more):
    return {"MESSAGE": text, "PRIORITY": level, "_SYSTEMD_UNIT": unit, "_BOOT_ID": BOOT,
            "__REALTIME_TIMESTAMP": "1700000000500000", **more}


def _line(text="said", level=6, source="photo-wall-player"):
    return LogLine(1.0, source, level, text)


@pytest.mark.parametrize("entry, chosen", [
    (_entry("x"), ("photo-wall-player", 6)),
    (_entry("x", level="7"), None),
    (_entry("x", unit="ssh.service"), None),
    (_entry("x", unit="ssh.service", level="4"), ("ssh", 4)),
    (_entry("x", unit="", level="3", _TRANSPORT="kernel"), ("kernel", 3)),
    (_entry("x", unit="", level="4", SYSLOG_IDENTIFIER="weston"), ("weston", 4)),
    (_entry("WARNING:player.service:late"), ("photo-wall-player", 4)),
    (_entry("ERROR cannot read"), ("photo-wall-player", 3)),
    (_entry("WARNINGS are not a level"), ("photo-wall-player", 6)),
    (_entry("ERROR: not ours", unit="ssh.service"), None),
    (_entry(""), None),
    (_entry(None), None),
    (_entry("x", level="high"), None),
    ({"MESSAGE": "no time"}, None),
])
def test_ours_from_information_up_and_the_rest_from_warnings_up(entry, chosen):
    found = Chooser().line(entry)
    assert (None if found is None else (found[1].source, found[1].level)) == chosen


def test_a_traceback_is_an_error_to_its_last_line_and_only_for_its_source():
    chooser = Chooser()
    said = ["Traceback (most recent call last):", '  File "x.py", line 1, in <module>', "ValueError: no", "going on"]
    levels = []
    for text in said:
        levels.append(chooser.line(_entry(text))[1].level)
        assert chooser.line(_entry("steady", unit="photo-wall-host.service"))[1].level == 6
    assert levels == [3, 3, 3, 6]


def test_text_is_cut_and_cleaned_and_bytes_are_read():
    line = Chooser().line(_entry(list("\x1b[31mred\x00\u00e9".encode()) ))[1]
    assert line.text == " [31mred \u00e9" and line.at == 1700000000.5
    assert len(Chooser().line(_entry("y" * 9000))[1].text) == LOG_TEXT_MAX


def test_repeats_are_one_line_and_a_quiet_time_sends_nothing():
    waiting = Gathering(0.0)
    assert waiting.due_in(0.0) is None and waiting.take() == ()
    for now in (1.0, 2.0, 3.0):
        assert waiting.add(BOOT, _line(), now) == ()
    assert waiting.due_in(3.0) == FLUSH_SECONDS - 2.0
    (batch,) = waiting.take()
    assert [(line.text, line.repeated) for line in batch.lines] == [("said", 3)] and waiting.due_in(9.0) is None


def test_a_full_batch_and_another_boot_each_end_a_batch():
    waiting = Gathering(0.0)
    ready = [batch for n in range(LOG_BATCH_LINES) for batch in waiting.add(BOOT, _line(f"line {n}"), 0.0)]
    assert [len(batch.lines) for batch in ready] == [LOG_BATCH_LINES]
    waiting.add(BOOT, _line("old"), 0.0)
    (old,) = waiting.add("b" * 32, _line("new"), 0.0)
    assert (old.boot, [line.text for line in old.lines]) == (BOOT, ["old"])


def test_a_flood_is_counted_and_a_warning_still_fits():
    waiting = Gathering(0.0)
    sent = [batch for n in range(2000) for batch in waiting.add(BOOT, _line(f"{n} " + "z" * 1000), 0.0)]
    sent += waiting.add(BOOT, _line("needs a person", level=4), 0.0)
    (last,) = waiting.take()
    lines = [line for batch in (*sent, last) for line in batch.lines]
    assert lines[-1].text == "needs a person"
    assert sum(batch.left_out for batch in (*sent, last)) == 2001 - len(lines) > 0
    assert sum(len(line.text) for line in lines) < ALLOWANCE_BYTES
    # An hour later there is room again.
    waiting.add(BOOT, _line("later"), 3600.0)
    assert waiting.take()[0].left_out == 0


@pytest.mark.parametrize("worst_character", ["\U0001f600", '"', "\n", "\\"])
def test_the_worst_batch_fits_one_record_and_reads_back(worst_character):
    waiting, worst = Gathering(0.0), []
    for n in range(300):
        worst += waiting.add(BOOT, _line(f"{n}" + worst_character * 1990), 0.0)
    assert worst
    for batch in worst:
        assert decode_log_batch(encode_log_batch(batch)) == batch


@pytest.mark.parametrize("raw", [b"", b"{}", b"[]", json.dumps({"boot": "a", "lines": [], "left_out": 0}).encode(),
                                 b"x" * (LOG_BATCH_BYTES + 1)])
def test_anything_else_is_not_a_batch(raw):
    with pytest.raises(ValueError):
        decode_log_batch(raw)


def test_a_batch_holds_what_it_may():
    with pytest.raises(ValueError):
        LogBatch(BOOT, ())
    with pytest.raises(ValueError):
        LogBatch("A" * 32, (_line(),))


@pytest.mark.parametrize("change", [{"text": "a\x1b[2J"}, {"text": "a\rb"}, {"text": "\ud800"}, {"source": "a\nb"},
                                    {"at": 1e300}, {"at": math.inf}, {"at": math.nan}, {"at": -1.0}])
def test_a_line_no_reader_writes_is_refused(change):
    """Central does not trust a Node to have cleaned its lines."""
    with pytest.raises(ValueError):
        replace(_line(), **change)
