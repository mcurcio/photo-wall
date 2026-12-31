"""Which journal entries leave the Node, and how they are gathered (decision 0051). Pure.

- **Which:** everything Photo Wall's own units say from info up, and from any other source what is a
  warning or worse. Debug never. What a program writes to its standard error the journal takes as
  information, so the level a Python line states of itself counts (`Chooser`), and a traceback is an error.
- **How much:** an allowance of bytes that fills again over time (`Allowance`). A Node that logs faster has
  its lines counted, not sent; information stops at half of the allowance, so a warning still fits.
- **How:** a line repeated in a row is one line with a count; lines wait up to FLUSH_SECONDS for more, so a
  burst is one record and a quiet Node sends nothing at all."""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any, Final

from contracts.node_logs import (
    KERNEL_SOURCE,
    LEVEL_ERROR,
    LEVEL_INFO,
    LEVEL_WARNING,
    LOG_BATCH_LINES,
    LOG_SOURCE_MAX,
    LOG_TEXT_MAX,
    LogBatch,
    LogLine,
)

OUR_UNITS: Final = "photo-wall-"
_TRACEBACK: Final = "Traceback (most recent call last)"
_STATED: Final = re.compile(r"(CRITICAL|ERROR|WARNING)\b[: ]")
_LEVELS: Final = {"CRITICAL": 2, "ERROR": LEVEL_ERROR, "WARNING": LEVEL_WARNING}
FLUSH_SECONDS: Final = 5.0
ALLOWANCE_BYTES: Final = 512 * 1024            # what may be sent at once after a quiet time: a whole boot
ALLOWANCE_PER_SECOND: Final = 1024 * 1024 / 3600    # 1 MiB an hour for as long as it lasts
LINE_OVERHEAD: Final = 80                      # a line's field names, time, level and count on the wire
_BATCH_BYTES: Final = 32 * 1024                # gathered before a batch is sent at once; one more line fits its record


def _text(value: object) -> str | None:
    """A journal field as a string: the journal writes one that is not UTF-8 text as a list of bytes."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and all(type(item) is int and 0 <= item <= 255 for item in value):
        return bytes(value).decode(errors="replace")
    return None


def _clean(text: str) -> str:
    """Printable characters, tabs and newlines; anything else (a colour code, a control) is a space."""
    return "".join(char if char.isprintable() or char in "\n\t" else " " for char in text[:LOG_TEXT_MAX]).rstrip()


class Chooser:
    """Reads the journal's entries in order; it remembers only which sources are inside a traceback."""

    def __init__(self) -> None:
        self._tracing: set[str] = set()

    def _level(self, source: str, text: str, level: int) -> int:
        """`level`, or the worse one the text states (Python's logging, "ERROR name: ...")."""
        if text.startswith(_TRACEBACK):
            self._tracing.add(source)
            return min(level, LEVEL_ERROR)
        if source in self._tracing:
            if not text.startswith(" "):      # the exception itself, a traceback's last line
                self._tracing.discard(source)
            return min(level, LEVEL_ERROR)
        stated = _STATED.match(text)
        return level if stated is None else min(level, _LEVELS[stated[1]])

    def line(self, entry: Mapping[str, Any]) -> tuple[str, LogLine] | None:
        """The boot and line of one entry (journalctl's JSON), or None for one that stays on the Node:
        not chosen (above), empty, or not an entry as the journal writes it."""
        return _line(entry, self._level)


def _line(entry: Mapping[str, Any], level_of: Callable[[str, str, int], int]) -> tuple[str, LogLine] | None:
    unit = _text(entry.get("_SYSTEMD_UNIT")) or ""
    source = (KERNEL_SOURCE if entry.get("_TRANSPORT") == "kernel"
              else unit.removesuffix(".service") if unit
              else _text(entry.get("SYSLOG_IDENTIFIER")) or "")
    try:
        level = int(entry.get("PRIORITY", LEVEL_INFO))
        at = int(entry["__REALTIME_TIMESTAMP"]) / 1_000_000
        boot = str(entry["_BOOT_ID"])
        text = _clean(_text(entry.get("MESSAGE")) or "")
        if not text:
            return None
        ours = source.startswith(OUR_UNITS)
        level = level_of(source, text, level) if ours else level
        if level > (LEVEL_INFO if ours else LEVEL_WARNING):
            return None
        source = "".join(char for char in source if char.isprintable())[:LOG_SOURCE_MAX] or "unknown"
        LogBatch(boot, (line := LogLine(at, source, level, text),))
    except (KeyError, TypeError, ValueError):
        return None
    return boot, line


def _wire_bytes(text: str) -> int:
    """`text` as the record holds it, escapes included."""
    return len(json.dumps(text, ensure_ascii=False).encode())


class Allowance:
    """The bytes that may leave: full at the start, filling by ALLOWANCE_PER_SECOND."""

    def __init__(self, now: float) -> None:
        self._bytes, self._at = float(ALLOWANCE_BYTES), now

    def take(self, size: int, level: int, now: float) -> bool:
        self._bytes = min(float(ALLOWANCE_BYTES), self._bytes + max(0.0, now - self._at) * ALLOWANCE_PER_SECOND)
        self._at = now
        left = self._bytes - size
        if left < (ALLOWANCE_BYTES / 2 if level > LEVEL_WARNING else 0):
            return False
        self._bytes = left
        return True


class Gathering:
    """The lines waiting to be sent, and since when. `now` is a monotonic time throughout."""

    def __init__(self, now: float) -> None:
        self._allowance = Allowance(now)
        self._boot = ""
        self._lines: list[LogLine] = []
        self._size = self._left_out = 0
        self._since: float | None = None

    def add(self, boot: str, line: LogLine, now: float) -> tuple[LogBatch, ...]:
        """Take one line; the batches that are complete because of it."""
        ready: tuple[LogBatch, ...] = ()
        if boot != self._boot:
            ready = self.take()
            self._boot = boot
        if self._lines and (last := self._lines[-1]).text == line.text and (last.source, last.level) == (line.source, line.level):
            self._lines[-1] = replace(last, repeated=last.repeated + 1)
            return ready
        size = _wire_bytes(line.text) + _wire_bytes(line.source) + LINE_OVERHEAD
        if not self._allowance.take(size, line.level, now):
            self._left_out += 1
            return ready
        self._lines.append(line)
        self._size += size
        if self._since is None:
            self._since = now
        if len(self._lines) >= LOG_BATCH_LINES or self._size >= _BATCH_BYTES:
            ready += self.take()
        return ready

    def left_out(self) -> int:
        """Lines left out that no batch has counted yet."""
        return self._left_out

    def due_in(self, now: float) -> float | None:
        """Seconds until what waits is sent; None: nothing waits."""
        return None if self._since is None else max(0.0, self._since + FLUSH_SECONDS - now)

    def take(self) -> tuple[LogBatch, ...]:
        """Everything that waits. Lines left out with nothing after them wait for the next line."""
        if not self._lines:
            return ()
        batch = LogBatch(self._boot, tuple(self._lines), self._left_out)
        self._lines, self._size, self._left_out, self._since = [], 0, 0, None
        return (batch,)


__all__ = ["ALLOWANCE_BYTES", "ALLOWANCE_PER_SECOND", "FLUSH_SECONDS", "Allowance", "Chooser", "Gathering"]
