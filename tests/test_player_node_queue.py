"""A Node's own queues (decisions 0063 and 0067) through the Player's service: followed from Content on this machine and
played with no Central at all, and still there when Central comes."""

from __future__ import annotations

import asyncio
import hashlib

import httpx
import pytest
from test_executor_node_queue import queue, queues
from test_player_service import boot_context, close, finder_rig, finding

from contracts.models import Variant
from contracts.node_queue import NodeQueues
from player.own_content import NodeContent
from player.queue_turns import is_own
from uplink.causes import Cause, UplinkError


class Content:
    """Content on this Pi: what it states, and the photos it serves."""

    def __init__(self) -> None:
        self.changed = None
        self.serves: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.stopped = False

    def follow(self, changed) -> None:
        self.changed = changed

    def holds(self, *names: str) -> None:
        self.serves |= {hashlib.sha256(name.encode()).hexdigest(): name.encode() for name in names}

    async def photo(self, variant: Variant) -> bytes | None:
        self.asked.append(variant.sha256)
        return self.serves.get(variant.sha256)

    def stop(self) -> None:
        self.stopped = True


def player_id() -> str:
    return "p-" + hashlib.sha256(boot_context().device_id.encode()).hexdigest()[:32]


def own(*names: str) -> NodeQueues:
    return queues(queue(*names), player=player_id())


async def until(found, seconds: float = 10):
    async with asyncio.timeout(seconds):
        while not (value := found()):
            await asyncio.sleep(.01)
        return value


def presents(service):
    """What the Player says it presents on the Frame, after a turn of its main loop."""
    if service.executor is None:
        return None
    service.executor.prepare_imminent()
    service.tick_main()
    [report] = service.frame_reports().frames or [None]
    return None if report is None else report.presenting


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr("player.service.BACKOFF", (.01,) * 4)
    monkeypatch.setattr("player.service.MEDIA_RETRY_BACKOFF", (.02,) * 4)
    monkeypatch.setattr("player.service.CACHE_INTERVAL", .02)


def test_with_no_central_at_all_the_player_shows_it_and_central_takes_the_frame_later(quick):
    """Requirement R1 through the service. Mutation probe: start `_own_loop` inside the Central cycle."""
    async def check():
        there = False

        async def find():
            if not there:
                raise UplinkError(Cause.CONFIGURATION, "absent", detail="not_discovered")
            return await finding("http://central")()

        service, server = await finder_rig(find)
        service.own_content = content = Content()
        content.holds("own1", "own2")
        content.follow(service.queues_stated)
        task = asyncio.create_task(service.run())
        try:
            await asyncio.sleep(.05)
            assert service.executor is None
            content.changed(own("own1", "own2", "own3"))
            shown = await until(lambda: presents(service))
            assert shown.own and is_own(shown.assignment_id)
            made, there = service.executor, True
            await until(lambda: service.registration)
            assert service.executor is made, "one executor, whichever came first"
            assert presents(service).own, "Central has placed nothing yet: the picture stays"
        finally:
            service.stop()
            await asyncio.wait_for(task, 10)
            await close(service)
        assert server.proofs
    asyncio.run(check())


def test_a_photo_content_cannot_serve_yet_is_asked_for_again(quick):
    async def check():
        async def nowhere():
            raise UplinkError(Cause.CONFIGURATION, "absent", detail="not_discovered")

        service, _ = await finder_rig(nowhere)
        service.own_content = content = Content()
        content.follow(service.queues_stated)
        task = asyncio.create_task(service.run())
        try:
            content.changed(own("own1"))
            await until(lambda: len(content.asked) > 2)
            assert presents(service) is None
            content.holds("own1")
            await until(lambda: presents(service))
        finally:
            service.stop()
            await asyncio.wait_for(task, 10)
            await close(service)
    asyncio.run(check())


def test_with_all_its_photos_held_it_asks_for_none_until_the_cache_lets_one_go(quick):
    """By event. Mutation probes: wait a while instead of for ever with nothing wanted; leave the event
    out of `_cache_loop`."""
    async def check():
        async def nowhere():
            raise UplinkError(Cause.CONFIGURATION, "absent", detail="not_discovered")

        service, _ = await finder_rig(nowhere)
        service.own_content = content = Content()
        content.holds("own1", "own2")
        content.follow(service.queues_stated)
        task = asyncio.create_task(service.run())
        try:
            content.changed(stated := own("own1", "own2"))
            await until(lambda: service.executor is not None and len(content.asked) == 2 and not service.executor.own_wanted())
            await asyncio.sleep(.2)
            assert len(content.asked) == 2
            service.cache.held(stated.queues[0].items[1].variant).unlink()
            await until(lambda: len(content.asked) == 3)
        finally:
            service.stop()
            await asyncio.wait_for(task, 10)
            await close(service)
    asyncio.run(check())


@pytest.mark.parametrize("body, status, taken", [(b"own1", 200, True), (b"own", 200, False), (b"own11", 200, False),
                                                 (b"own1", 404, False)])
def test_only_the_stated_photo_is_taken_from_content(monkeypatch, body, status, taken):
    """From this machine alone, whatever a queue says."""
    asked = []

    def handle(request):
        asked.append(str(request.url))
        return httpx.Response(status, content=body)

    real = httpx.AsyncClient
    monkeypatch.setattr("player.own_content.httpx.AsyncClient",
                        lambda **given: real(transport=httpx.MockTransport(handle), **given))
    [photo] = queue("own1").items
    got = asyncio.run(NodeContent().photo(photo.variant))
    assert got == (b"own1" if taken else None)
    assert asked == [f"http://127.0.0.1:8094{photo.variant.path}"]
