"""Home's read (decision 0036; central/home_routes.py) over a hand-held store: the document with
its change number as the entity tag, and the conditional read that costs no body; and Home's changes
stream (decision 0039) over hand-held wakes. No database; the same routes over PostgreSQL are
tests/test_frame_status_store.py's, the stream under uvicorn tests/integration/test_central_presenting.py's.

Mutation probes: answer the body whatever `If-None-Match` says -> the 304 fails; compose the tag
from anything but `change` -> the tag assertions fail; send an event at connect -> the stream test fails;
drop `--timeout-graceful-shutdown` from the Dockerfile's CMD -> the stop test fails (the server is still
waiting for the open stream); drop the `admin` dependency -> the signed-out test fails at once (200, not 401).
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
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


REPO = Path(__file__).resolve().parents[1]


def _scope(path: str) -> dict:
    """An HTTP GET of `path`, as an ASGI server hands it to the app."""
    return {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
            "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
            "root_path": "", "headers": [], "client": ("127.0.0.1", 1), "server": ("test", 80)}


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
        served = asyncio.create_task(app(_scope(HOME_CHANGES), receive, send))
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
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    async def scenario() -> None:
        # Driven as raw ASGI and bounded: a stream wrongly opened never ends, so it must fail here, not hang.
        served = asyncio.create_task(app(_scope(HOME_CHANGES), receive, send))
        try:
            async with asyncio.timeout(2):
                while not any(each["type"] == "http.response.start" for each in sent):
                    await asyncio.sleep(.01)
        finally:
            served.cancel()
        start = next(each for each in sent if each["type"] == "http.response.start")
        assert start["status"] == 401

    asyncio.run(scenario())
    assert wakes.waiting == 0


def streaming_app() -> FastAPI:
    """Home's routes over a store and wakes by hand (the stop test's app, which uvicorn imports by name)."""
    app = FastAPI()
    mount_home_routes(app, admin=lambda: None, home=Home(), wakes=Wakes())
    return app


def _centrals_command() -> list[str]:
    """Central's server command as its image runs it (the Dockerfile's CMD)."""
    [command] = [line for line in (REPO / "Dockerfile").read_text().splitlines()
                 if line.startswith('CMD ["uvicorn", "central.app:create_app"')]
    return json.loads(command.removeprefix("CMD "))


def test_centrals_server_stops_promptly_with_a_changes_stream_open():
    """Central's image's server command, run over the real routes with one console's changes stream open: SIGTERM
    stops it within its graceful limit and a little more. uvicorn runs the app's shutdown only once every answer has
    ended, and the stream never ends by itself, so with no limit the server waits for the client for ever."""
    argv = _centrals_command()
    limit = "--timeout-graceful-shutdown"
    grace = float(argv[argv.index(limit) + 1]) if limit in argv else 0.0
    assert grace <= 10, "a stop waits this long for open streams"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    flags = argv[argv.index("central.app:create_app") + 1:]
    flags[flags.index("--host") + 1], flags[flags.index("--port") + 1] = "127.0.0.1", str(port)
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "test_home_routes:streaming_app", *flags,
                               "--app-dir", str(REPO / "tests"), "--log-level", "warning"],
                              cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)})
    try:
        url = f"http://127.0.0.1:{port}{HOME_CHANGES}"
        deadline = time.monotonic() + 20
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.2):
                    break
            except OSError:
                assert server.poll() is None and time.monotonic() < deadline, "the server did not start"
                time.sleep(.05)
        with httpx.Client(timeout=httpx.Timeout(grace + 5)) as client, client.stream("GET", url) as stream:
            assert stream.status_code == 200
            chunks = stream.iter_text()             # held: a dropped iterator closes the stream
            assert next(chunks).startswith("retry:")
            server.send_signal(signal.SIGTERM)
            try:
                server.wait(timeout=grace + 3)
            except subprocess.TimeoutExpired:
                raise AssertionError(f"still serving the open stream {grace + 3} s after SIGTERM") from None
    finally:
        if server.poll() is None:
            server.kill()
            server.wait()
