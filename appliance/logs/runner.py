"""The log reader's unit (`photo-wall-logs.service`, uid pw-logs; decision 0051): it follows the Node's
journal of this boot through `journalctl` and puts what appliance/logs/lines.py chooses on the bus's `logs`
line. It judges nothing, and nothing on the Node waits for it.

The journal's cursor of the last line the bus has is kept in the unit's runtime directory, so a restart of
the unit goes on where it stopped (a line may then come twice, none is lost unsaid); a new boot starts at the boot's first line, so what happened before the
network was up is sent too. A place `journalctl` refuses is forgotten. When `journalctl` ends the program
ends, and PID1 starts it again. While the bus is away the session's outbox holds the newest records and
counts the rest."""
from __future__ import annotations

import json
import os
import selectors
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Final

from appliance.logs.lines import Chooser, Gathering
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_logs import (
    LOG_BATCH_BYTES,
    LOG_LINES_RECORD,
    LOGS_LINE,
    LogBatch,
    encode_log_batch,
)
from nodeapi.buffers import Slice, event_buffer, state_bucket
from nodeapi.node import NodeSession, Release

LOGS_VERSION: Final = "1.0.0"
LOGS_SCHEMA_MAJOR: Final = 1
CURSOR_FILE: Final = Path("/run/photo-wall-logs/cursor")
JOURNALCTL: Final = "/usr/bin/journalctl"
FIELDS: Final = ("MESSAGE", "PRIORITY", "_SYSTEMD_UNIT", "SYSLOG_IDENTIFIER", "_TRANSPORT", "_BOOT_ID")
ENTRY_MAX: Final = 256 * 1024     # one entry's JSON; a longer one is skipped whole
IDLE_SECONDS: Final = 60.0
ACK_SECONDS: Final = 1.0          # how often it asks whether the bus has what was sent
DRAIN_SECONDS: Final = 3.0        # what the bus may still take once the unit is told to stop


def _slice() -> Slice:
    """The record buffer takes every byte of the logs line the state bucket leaves."""
    state = state_bucket(LOGS_LINE)
    return Slice(LOGS_LINE, (event_buffer(LOGS_LINE, "record", STORE_LINES[LOGS_LINE].max_bytes - state.max_bytes,
                                          max_msg_size=LOG_BATCH_BYTES + 1024), state))


LOGS_SLICE: Final = _slice()


def logs_session(url: str = NODE_BUS_URL) -> NodeSession:
    """The log reader's session, not started."""
    return NodeSession(LOGS_LINE, LOGS_SLICE, Release(LOGS_VERSION, LOGS_SLICE.digest, {LOGS_LINE: LOGS_SCHEMA_MAJOR}), url=url)


def journal_command(cursor: str | None) -> tuple[str, ...]:
    """This boot's journal, from its start or after `cursor`, then each new entry, one JSON object a line."""
    return (JOURNALCTL, "--quiet", "--no-pager", "--boot", "--follow", "--lines=all", "--output=json", "--all",
            f"--output-fields={','.join(FIELDS)}", *(() if cursor is None else (f"--after-cursor={cursor}",)))


class Entries:
    """The journal's JSON lines out of raw reads: whole lines only, one past ENTRY_MAX skipped."""

    def __init__(self) -> None:
        self._held = b""
        self._skipping = False

    def feed(self, data: bytes) -> Iterator[dict]:
        *lines, self._held = (self._held + data).split(b"\n")
        for line in lines:
            skipped, self._skipping = self._skipping, False
            if skipped or len(line) > ENTRY_MAX:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                yield entry
        if len(self._held) > ENTRY_MAX:
            self._held, self._skipping = b"", True


class LogReader:
    """What is read, gathered, sent and remembered. `send` queues one record and never waits; `waiting` is
    how many queued ones the bus has not taken yet."""

    def __init__(self, send: Callable[[bytes], None], *, waiting: Callable[[], int], cursor_file: Path = CURSOR_FILE,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self._waiting = waiting
        self._sent_to: str | None = None      # read and sent up to here, not known to be on the bus
        self._send, self._cursor_file, self._monotonic = send, cursor_file, monotonic
        self._entries, self._chooser, self._gathering = Entries(), Chooser(), Gathering(monotonic())
        self._cursor: str | None = None

    def cursor(self) -> str | None:
        """The last line an earlier run of the unit sent, in this boot."""
        try:
            return self._cursor_file.read_text().strip() or None
        except (OSError, UnicodeError):
            return None

    def forget(self) -> None:
        """Begin at the boot's first line next time: journalctl read nothing from the kept place."""
        if self._cursor is None:
            self._cursor_file.unlink(missing_ok=True)

    def read(self, data: bytes) -> None:
        for entry in self._entries.feed(data):
            chosen = self._chooser.line(entry)
            if chosen is not None:
                self._put(self._gathering.add(*chosen, self._monotonic()))
            cursor = entry.get("__CURSOR")
            self._cursor = cursor if isinstance(cursor, str) else self._cursor

    def wait(self) -> float:
        due = self._gathering.due_in(self._monotonic())
        return min(IDLE_SECONDS if due is None else due, IDLE_SECONDS if self._sent_to is None else ACK_SECONDS)

    def turn(self) -> None:
        """Send what has waited long enough, and remember how far it got."""
        if self._gathering.due_in(self._monotonic()) == 0:
            self.flush()
        self._keep()

    def flush(self) -> None:
        self._put(self._gathering.take())
        if not self._gathering.left_out():       # else the next run counts them again
            self._sent_to = self._cursor

    def finish(self, seconds: float = DRAIN_SECONDS) -> None:
        """Send what waits, and give the bus `seconds` to take it."""
        self.flush()
        until = time.monotonic() + seconds
        while self._waiting() and time.monotonic() < until:
            time.sleep(0.05)
        self._keep()

    def _keep(self) -> None:
        """Remember how far the bus has it all."""
        if self._sent_to is None or self._waiting():
            return
        temporary = self._cursor_file.with_suffix(".new")
        temporary.write_text(self._sent_to)
        os.replace(temporary, self._cursor_file)
        self._sent_to = None

    def _put(self, batches: tuple[LogBatch, ...]) -> None:
        for batch in batches:
            self._send(encode_log_batch(batch))


def follow(reader: LogReader, command: tuple[str, ...]) -> int:
    """Read `command`'s output until it ends; its exit status."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
    assert process.stdout is not None
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while True:
                if selector.select(timeout=reader.wait()):
                    data = os.read(process.stdout.fileno(), 64 * 1024)
                    if not data:
                        break
                    reader.read(data)
                reader.turn()
    finally:
        reader.finish()
        process.stdout.close()
        process.terminate()
        status = process.wait()
    if status != 0:
        reader.forget()
    return status


def main() -> None:
    def ended(*_: object) -> None:
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, ended)
    session = logs_session()
    session.start()
    reader = LogReader(lambda raw: session.events.emit(LOG_LINES_RECORD, raw, schema_major=LOGS_SCHEMA_MAJOR),
                       waiting=session.events.waiting)
    try:
        status = follow(reader, journal_command(reader.cursor()))
    finally:
        session.stop()
    raise SystemExit(f"journalctl ended with status {status}")


if __name__ == "__main__":
    main()
