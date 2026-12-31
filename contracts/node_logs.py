"""A Node's log on its bus (decision 0051): what the log reader sends and Central keeps. Stdlib and
contracts only: the Pi runs it.

The `logs` store line (contracts.node_link.STORE_LINES, fleet pipe) carries one kind of record,
LOG_LINES_RECORD: a `LogBatch`, some lines of the Node's journal in the journal's order. A line is what a
person reads: printable characters, tabs and newlines, cut to LOG_TEXT_MAX; how much is left out is counted, never silent."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

from contracts.wire_codec import decode, encode, fields_of, list_of, printable, require, whole

LOGS_LINE: Final = "logs"
LOG_LINES_RECORD: Final = "record.lines"      # the record's subject, under the line's own
LOG_RECORDS_STREAM: Final = "RECORD_logs"     # the stream it lands in (nodeapi.buffers.event_buffer)
LOG_LINES_SUBJECT: Final = f"{LOGS_LINE}.{LOG_LINES_RECORD}"

LOG_TEXT_MAX: Final = 2000                     # characters of one line kept
LOG_SOURCE_MAX: Final = 80
LOG_AT_MAX: Final = 253_402_300_799.0          # the last second of the year 9999, the last a date can say
LOG_BATCH_LINES: Final = 200
LOG_BATCH_BYTES: Final = 64 * 1024             # one record; a batch of a few long lines still fits

LEVEL_ERROR: Final = 3                         # syslog's levels: 0 worst .. 7 debug
LEVEL_WARNING: Final = 4
LEVEL_INFO: Final = 6
KERNEL_SOURCE: Final = "kernel"


@dataclass(frozen=True, slots=True)
class LogLine:
    """One line. `at`: when the Node's journal took it, epoch seconds on the Node's own clock, which may be
    wrong early in a boot. `source`: the unit without ".service", KERNEL_SOURCE, or the name the program
    logs under. `repeated`: how many times in a row it said exactly this."""
    at: float
    source: str
    level: int
    text: str
    repeated: int = 1

    def __post_init__(self) -> None:
        require(type(self.at) is float and math.isfinite(self.at) and 0 <= self.at <= LOG_AT_MAX, "log_line")
        require(printable(self.source, 1, LOG_SOURCE_MAX), "log_line")
        require(whole(self.level, 0, 7) and whole(self.repeated, 1), "log_line")
        require(isinstance(self.text, str) and len(self.text) <= LOG_TEXT_MAX, "log_line")
        require(all(char.isprintable() or char in "\n\t" for char in self.text), "log_line")


@dataclass(frozen=True, slots=True)
class LogBatch:
    """Lines of one kernel boot (`boot`, 32 hex). `left_out`: lines before these the reader did not send
    because the Node logged faster than its allowance."""
    boot: str
    lines: tuple[LogLine, ...]
    left_out: int = 0

    def __post_init__(self) -> None:
        require(isinstance(self.boot, str) and len(self.boot) == 32 and not set(self.boot) - set("0123456789abcdef"),
                "log_batch")
        require(1 <= len(self.lines) <= LOG_BATCH_LINES and whole(self.left_out, 0), "log_batch")


def encode_log_batch(batch: LogBatch) -> bytes:
    """ValueError("log_batch_too_large") past LOG_BATCH_BYTES."""
    return encode(batch, LOG_BATCH_BYTES, "log_batch_too_large")


def decode_log_batch(raw: bytes) -> LogBatch:
    """ValueError("log_batch") for anything `encode_log_batch` does not write."""
    return decode(raw, LOG_BATCH_BYTES, LogBatch, lambda value: LogBatch(
        boot=value["boot"], left_out=value["left_out"],
        lines=tuple(LogLine(**fields_of(LogLine, line)) for line in list_of(value["lines"]))), "log_batch")


__all__ = ["KERNEL_SOURCE", "LEVEL_ERROR", "LEVEL_INFO", "LEVEL_WARNING", "LOGS_LINE", "LOG_BATCH_BYTES",
           "LOG_BATCH_LINES", "LOG_LINES_RECORD", "LOG_LINES_SUBJECT", "LOG_RECORDS_STREAM", "LOG_SOURCE_MAX",
           "LOG_TEXT_MAX", "LogBatch", "LogLine", "decode_log_batch", "encode_log_batch"]
