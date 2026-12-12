"""Home's read (decision 0036; central/home_routes.py) over a hand-held store: the document with
its change number as the entity tag, and the conditional read that costs no body; and Home's changes
stream (decision 0039) over hand-held wakes. No database; the same routes over PostgreSQL are
tests/test_frame_status_store.py's, the stream under uvicorn tests/integration/test_node_bus_presenting.py's.

Mutation probes: answer the body whatever `If-None-Match` says -> the 304 fails; compose the tag
from anything but `change` -> the tag assertions fail; send an event at connect -> the stream test fails.
"""
from __future__ import annotations

import asyncio

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from central.frame_status.model import HouseStatus
from central.frame_status.views import HomeView, home_view
from central.home_routes import (
    HOME,
    HOME_CHANGE_EVENT,
    HOME_CHANGES,
    HOME_RETRY_MS,
    etag,
    mount_home_routes,
)


class Home:
    """HomeQueries with one document, counting its reads."""

    def __init__(self) -> None:
        self.reads = 0
        self.view = home_view(house=HouseStatus(word="all-good"), walls=(), overrides=(), now_next=())

    def home(self) -> HomeView:
        self.reads += 1
        return self.view


class Wakes:
    """HomeWakes by hand: `wake` moves the count; `waiting` counts the waits not yet answered."""

    def __init__(self) -> None:
        self._count, self.waiting = 0, 0
        self._moved = asyncio.Event()

    def count(self) -> int:
        return self._count

    def wake(self) -> None:
        self._count += 1
        self._moved.set()

    async def after(self, seen: int) -> int:
        self.waiting += 1
        try:
            while self._count == seen:
                self._moved.clear()
                await self._moved.wait()
            return self._count
        finally:
            self.waiting -= 1


def _client(home: Home, asked: list[str]) -> TestClient:
    app = FastAPI()
    mount_home_routes(app, admin=lambda: asked.append("admin"), home=home, wakes=Wakes())
    return TestClient(app)


def test_home_answers_its_document_tagged_with_its_change_number():
    home, asked = Home(), []
    response = _client(home, asked).get(HOME)
    assert response.status_code == 200 and HomeView.model_validate(response.json()) == home.view
    assert response.headers["etag"] == etag(home.view.change) == f'"{home.view.change}"'
    assert asked == ["admin"]                        # the read asks for the operator's `admin`


def test_an_unchanged_document_costs_no_body_and_a_changed_one_is_answered_in_full():
    home, asked = Home(), []
    client = _client(home, asked)
    tag = etag(home.view.change)
    for header in (tag, "W/" + tag, f'"1", {tag}', "*"):
        response = client.get(HOME, headers={"If-None-Match": header})
        assert (response.status_code, response.content, response.headers["etag"]) == (304, b"", tag), header
    assert client.get(HOME, headers={"If-None-Match": '"1"'}).status_code == 200
    home.view = home_view(house=HouseStatus(word="showing"), walls=(), overrides=(), now_next=())
    changed = client.get(HOME, headers={"If-None-Match": tag})
    assert changed.status_code == 200 and changed.headers["etag"] != tag
    assert changed.json()["house"]["word"] == "showing"


def test_the_change_number_is_of_the_document_alone():
    """Equal documents carry equal numbers (across reads, processes and restarts); any difference
    moves it; it is whole in a JavaScript number."""
    first = home_view(house=HouseStatus(word="all-good"), walls=(), overrides=(), now_next=())
    again = home_view(house=HouseStatus(word="all-good"), walls=(), overrides=(), now_next=())
    other = home_view(house=HouseStatus(word="resting"), walls=(), overrides=(), now_next=())
    assert first == again and first.change != other.change
    assert 0 <= first.change < 2 ** 53


def test_changes_stream_sends_one_event_per_wake_and_ends_with_the_client():
    """Driven as an ASGI server drives it: opened with `retry:`, nothing more until a wake, one event per wake
    (two wakes before it can send are one), and its task freed when the client goes."""
    wakes, asked = Wakes(), []
    app = FastAPI()
    mount_home_routes(app, admin=lambda: asked.append("admin"), home=Home(), wakes=wakes)
    sent: list[dict] = []
    requested, gone = [], asyncio.Event()

    async def receive() -> dict:
        if not requested:
            requested.append(True)
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict) -> None:
        sent.append(message)

    def body() -> str:
        return b"".join(each.get("body", b"") for each in sent if each["type"] == "http.response.body").decode()

    async def until(holds) -> None:
        async with asyncio.timeout(2):
            while not holds():
                await asyncio.sleep(.01)

    async def scenario() -> None:
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                 "method": "GET", "scheme": "http", "path": HOME_CHANGES, "raw_path": HOME_CHANGES.encode(),
                 "query_string": b"", "root_path": "", "headers": [], "client": ("127.0.0.1", 1),
                 "server": ("test", 80)}
        served = asyncio.create_task(app(scope, receive, send))
        await until(lambda: "retry:" in body())
        start = next(each for each in sent if each["type"] == "http.response.start")
        headers = {name.decode(): value.decode() for name, value in start["headers"]}
        assert start["status"] == 200 and headers["content-type"].startswith("text/event-stream")
        assert headers["cache-control"] == "no-store" and headers["x-accel-buffering"] == "no"
        await asyncio.sleep(.2)
        assert body() == f"retry: {HOME_RETRY_MS}\n\n"            # no event without a wake
        event = f"event: {HOME_CHANGE_EVENT}\ndata: \n\n"
        wakes.wake()
        await until(lambda: body().count(event) == 1)
        wakes.wake()
        wakes.wake()
        await until(lambda: body().count(event) == 2)
        await asyncio.sleep(.2)
        assert body().count(event) == 2
        gone.set()
        async with asyncio.timeout(2):
            await served
        assert wakes.waiting == 0

    asyncio.run(scenario())
    assert asked == ["admin"]


def test_changes_stream_refuses_a_signed_out_reader():
    wakes = Wakes()

    def signed_out() -> None:
        raise HTTPException(401, "signed out")

    app = FastAPI()
    mount_home_routes(app, admin=signed_out, home=Home(), wakes=wakes)
    response = TestClient(app).get(HOME_CHANGES)
    assert response.status_code == 401 and wakes.waiting == 0
