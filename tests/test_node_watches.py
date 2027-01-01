"""NodeWatches' life (central/fleet/node_watches.py): a database that does not answer never ends the
watching, and what each Node stated is kept until a look says otherwise. No hub: `run_node_watch` is faked."""
from __future__ import annotations

import asyncio

import psycopg
import pytest

from central.content_catalog.catalog import device_id_for_serial
from central.fleet import node_watches
from central.fleet.node_watches import NodeWatches
from nodeapi.hub import HubUnavailable, NodeWatch

SERIAL, OTHER = "a" * 16, "b" * 16


class Wakes:
    def __init__(self) -> None:
        self._count, self._event = 0, asyncio.Event()

    def count(self) -> int:
        return self._count

    async def after(self, seen: int) -> int:
        while self._count == seen:
            self._event.clear()
            await self._event.wait()
        return self._count

    def wake(self) -> None:
        self._count += 1
        self._event.set()


class Mirror:
    def __init__(self) -> None:
        self.forgotten: list[str] = []

    def sink(self, serial: str) -> str:
        return serial

    def forget(self, device_id: str) -> None:
        self.forgotten.append(device_id)


async def eventually(true) -> None:
    async with asyncio.timeout(5):
        while not true():
            await asyncio.sleep(0.001)


@pytest.fixture
def started(monkeypatch):
    """Each watch started, by serial; a serial in `raising` fails as soon as it is watched."""
    log: list[str] = []
    raising: set[str] = set()

    async def watch(_url, serial, _sink, stop, *, watching) -> None:
        log.append(serial)
        if serial in raising:
            raising.discard(serial)
            raise RuntimeError("watch_failed")
        await stop.wait()
    monkeypatch.setattr(node_watches, "run_node_watch", watch)
    return log, raising


def watches_over(answers, mirror) -> NodeWatches:
    watches = NodeWatches(None, "nats://hub", mirror)   # type: ignore[arg-type]

    def enrolled() -> frozenset[str]:
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return frozenset(answer)
    watches._enrolled = enrolled    # type: ignore[method-assign]
    return watches


def test_a_database_that_does_not_answer_keeps_every_watch_and_what_it_heard(started):
    async def scene():
        log, _ = started
        mirror, wakes = Mirror(), Wakes()
        answers = [{SERIAL}, psycopg.OperationalError("the database restarted"), {SERIAL, OTHER}]
        watches = watches_over(answers, mirror)
        task = asyncio.create_task(watches.run(wakes))
        await eventually(lambda: watches.watched == {SERIAL})
        wakes.wake()                                      # this look finds no database
        await eventually(lambda: len(answers) == 1)
        await asyncio.sleep(0.02)
        assert not task.done()
        assert watches.watched == {SERIAL} and mirror.forgotten == []
        wakes.wake()                                      # and this one finds it back
        await eventually(lambda: watches.watched == {SERIAL, OTHER})
        await eventually(lambda: OTHER in log)            # named as watched before its watch has run once
        assert log == [SERIAL, OTHER]                     # the first watch was never started again
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scene())


def test_a_database_error_at_the_first_look_is_looked_at_again(started, monkeypatch):
    monkeypatch.setattr(node_watches, "HUB_LOOK_SECONDS", 0.01)

    async def scene():
        watches = watches_over([psycopg.OperationalError("not up yet"), {SERIAL}], Mirror())
        task = asyncio.create_task(watches.run(Wakes()))
        await eventually(lambda: watches.watched == {SERIAL})
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scene())


def test_the_web_process_starts_watching_again_after_a_watch_fails(started, monkeypatch):
    monkeypatch.setattr(node_watches, "WATCH_AGAIN_SECONDS", 0.01)

    async def scene():
        log, raising = started
        raising.add(SERIAL)
        watches = watches_over([{SERIAL}], Mirror())
        task = asyncio.create_task(watches.run_always(Wakes()))
        await eventually(lambda: log == [SERIAL, SERIAL])
        assert not task.done()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scene())


def test_a_call_while_the_connection_is_down_is_refused_and_never_sent_later():
    """The client keeps what is published while it reconnects and sends it then: a Skip its caller was told had no
    answer would be done minutes later. Mutation probe: drop the `is_connected` check in NodeWatch.call -> fails."""
    sent = []

    class Down:
        is_connected = False

        def jetstream(self, **kwargs):
            return None

        async def request(self, *args, **kwargs):
            sent.append(args)

    with pytest.raises(HubUnavailable):
        asyncio.run(NodeWatch(Down(), None).call("content", "skip", b"", timeout=1))
    assert sent == []


def test_a_watch_that_ends_late_leaves_the_next_ones_place_alone():
    """A Node retired and enrolled again. Mutation probe: pop whatever is there -> the Node is never reached, fails."""
    watches = NodeWatches(None, "nats://nowhere", None)
    device_id = device_id_for_serial("serial-again")
    before, after = object(), object()
    old, new = watches._watching("serial-again"), watches._watching("serial-again")
    old(before)
    new(after)
    old(None)
    assert watches._running == {device_id: after}
    new(None)
    assert watches._running == {}
