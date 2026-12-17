"""A process's copy of what each Node states (decision 0042; decision 0038's rules): one value per
(stream, subject), replaced only by a higher sequence in the same epoch; a new epoch drops the old one's
values; a stream the bus no longer holds is dropped; a KV operation reads as removed; every value heard
reaches each `heard` callback after it is stored, and each stream dropped reaches it with no reads.

Mutation probes: replace on any sequence -> the stale read wins, fails; keep a stream the bus no longer
lists -> fails; call `heard` before storing -> the callback reads nothing, fails; tell no callback of a
dropped stream -> fails.
"""
from __future__ import annotations

from types import MappingProxyType

import pytest

from central.content_catalog.catalog import device_id_for_serial
from central.infra.node_state_mirror import NodeStateMirror, Stated
from contracts.time import ManualClock
from nodeapi.buffers import KV_OPERATION_HEADER
from nodeapi.epoch import Token
from nodeapi.pull import Read

SERIAL = "serial-mirror-unit"
DEVICE = device_id_for_serial(SERIAL)
STREAM = "KV_state_display"
SUBJECT = "$KV.state_display.state0"


def _read(epoch: str, seq: int, data: bytes, *, removed: bool = False, subject: str = SUBJECT) -> Read:
    headers = {KV_OPERATION_HEADER: "DEL"} if removed else {}
    return Read(Token(epoch, seq), subject, MappingProxyType(headers), data)


def test_a_higher_sequence_replaces_and_a_lower_one_does_not():
    mirror = NodeStateMirror(clock=ManualClock(100.0))
    sink = mirror.sink(SERIAL)
    sink.stated(STREAM, [_read("e1", 5, b"on")])
    sink.stated(STREAM, [_read("e1", 4, b"stale")])
    assert mirror.newest(DEVICE, STREAM, SUBJECT) == Stated(5, 100.0, False, b"on")
    sink.stated(STREAM, [_read("e1", 6, b"off")])
    assert mirror.newest(DEVICE, STREAM, SUBJECT).data == b"off"


def test_a_new_epoch_drops_the_old_ones_values():
    mirror = NodeStateMirror()
    sink = mirror.sink(SERIAL)
    other = "$KV.state_display.other"
    sink.stated(STREAM, [_read("e1", 5, b"on"), _read("e1", 6, b"x", subject=other)])
    sink.stated(STREAM, [_read("e2", 1, b"new")])
    assert mirror.newest(DEVICE, STREAM, SUBJECT).data == b"new"
    assert mirror.newest(DEVICE, STREAM, other) is None


def test_a_stream_the_bus_no_longer_holds_or_holds_anew_is_dropped():
    mirror = NodeStateMirror()
    sink = mirror.sink(SERIAL)
    sink.stated(STREAM, [_read("e1", 5, b"on")])
    sink.stated("KV_state_host", [_read("h1", 1, b"up", subject="$KV.state_host.node")])
    sink.epochs({STREAM: "e1"})
    assert mirror.newest(DEVICE, STREAM, SUBJECT) is not None
    assert mirror.newest(DEVICE, "KV_state_host", "$KV.state_host.node") is None
    sink.epochs({STREAM: "e2"})
    assert mirror.newest(DEVICE, STREAM, SUBJECT) is None


def test_a_removed_key_reads_as_removed_and_forget_drops_the_node():
    mirror = NodeStateMirror()
    sink = mirror.sink(SERIAL)
    sink.stated(STREAM, [_read("e1", 5, b"on"), _read("e1", 6, b"", removed=True)])
    assert mirror.newest(DEVICE, STREAM, SUBJECT).removed
    mirror.forget(DEVICE)
    assert mirror.newest(DEVICE, STREAM, SUBJECT) is None


def test_every_value_heard_reaches_the_callbacks_after_it_is_stored():
    seen = []
    mirror = NodeStateMirror(heard=(lambda device, stream, reads: seen.append(
        (device, stream, [read.data for read in reads], mirror.newest(device, stream, SUBJECT).data)),))
    mirror.sink(SERIAL).stated(STREAM, [_read("e1", 1, b"on")])
    assert seen == [(DEVICE, STREAM, [b"on"], b"on")]


def test_a_dropped_stream_reaches_the_callbacks_with_no_reads_and_its_epochs_are_read():
    seen = []
    mirror = NodeStateMirror(heard=(lambda device, stream, reads: seen.append((stream, len(reads))),))
    sink = mirror.sink(SERIAL)
    sink.stated(STREAM, [_read("e1", 1, b"on")])
    sink.stated("KV_state_host", [_read("h1", 1, b"up", subject="$KV.state_host.node")])
    assert mirror.epochs(DEVICE) == {STREAM: "e1", "KV_state_host": "h1"}
    sink.epochs({STREAM: "e1"})
    assert seen[2:] == [("KV_state_host", 0)]
    assert mirror.epochs(DEVICE) == {STREAM: "e1"}


def test_a_serial_with_no_device_id_is_refused():
    with pytest.raises(ValueError, match="node_state_serial"):
        NodeStateMirror().sink("")
