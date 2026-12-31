"""The HTTP of the Pi's own page (decision 0048): what it answers, what one visitor may cost, that it ends
when nobody looks, the socket it takes from systemd and its unit files; and the question it asks Central.

Mutation probes: draw per request; drop EXCHANGE_SECONDS; answer a POST; let the ask to Central run on the
visitor's time: each fails here."""
from __future__ import annotations

import asyncio
import json
import socket
import threading

import pytest
from support.repo import REPO
from test_netboot_liveness import _parse_unit

from appliance.host.node_health import PAGE_UNITS
from appliance.page.central import ASK_EVERY, PATIENCE, CentralCheck, central_origin
from appliance.page.server import MAX_OPEN, PageServer, systemd_listener
from appliance.page.view import CentralAnswer
from contracts.node_link import NODE_PAGE_PORT
from uplink.origin import Origin


def visit(drive, *, page=b"<!doctype html>page", idle=.3, **limits):
    """`drive(ask)` against a server; `ask(raw)` sends bytes and returns the whole answer. Returns what
    drive returned and how many times the page was drawn, once the server has ended by itself."""
    drawn = []

    async def draw() -> bytes:
        drawn.append(1)
        await asyncio.sleep(.02)
        if isinstance(page, Exception):
            raise page
        return page

    async def main():
        listener = socket.create_server(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        serving = asyncio.create_task(PageServer(draw, idle=idle, **limits).serve(listener))

        async def ask(raw: bytes) -> bytes:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(raw)
            try:
                return await reader.read()
            except ConnectionError:
                return b""
            finally:
                writer.close()
        ask.port = port
        found = await drive(ask)
        await asyncio.wait_for(serving, 5)
        return found
    return asyncio.run(main()), len(drawn)


def once(raw: bytes, **given) -> bytes:
    return visit(lambda ask: ask(raw), **given)[0]


def test_it_serves_the_page_with_its_fences():
    head, _, body = once(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n").partition(b"\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200 OK\r\n") and body == b"<!doctype html>page"
    for fence in (b"Content-Security-Policy: default-src 'none'", b"frame-ancestors 'none'", b"X-Content-Type-Options: nosniff",
                  b"Cache-Control: no-store", b"Referrer-Policy: no-referrer", b"Connection: close"):
        assert fence in head, fence
    assert b"unsafe" not in head and b"Server:" not in head


@pytest.mark.parametrize(("request_", "status"), [
    (b"POST / HTTP/1.1\r\nContent-Length: 2\r\n\r\nhi", b"405"), (b"DELETE / HTTP/1.1\r\n\r\n", b"405"),
    (b"GET /etc/passwd HTTP/1.1\r\n\r\n", b"404"), (b"GET /../ HTTP/1.1\r\n\r\n", b"404"),
    (b"GET http://elsewhere/ HTTP/1.1\r\n\r\n", b"404"), (b"nonsense\r\n\r\n", b"400"),
    (b"GET / HTTP/1.1\r\nA: " + b"a" * 9000 + b"\r\n\r\n", b"400"), (b"GET /?again HTTP/1.1\r\n\r\n", b"200")])
def test_everything_else_is_refused(request_, status):
    assert once(request_).split(b" ")[1] == status


def test_head_has_no_body_and_a_page_that_cannot_be_drawn_is_one_500():
    head = once(b"HEAD / HTTP/1.1\r\n\r\n")
    assert head.startswith(b"HTTP/1.1 200") and head.endswith(b"\r\n\r\n") and b"Content-Length: 19" in head
    assert once(b"GET / HTTP/1.1\r\n\r\n", page=RuntimeError("x")).startswith(b"HTTP/1.1 500")


def test_visitors_at_once_share_one_drawing():
    async def together(ask):
        return await asyncio.gather(*(ask(b"GET / HTTP/1.1\r\n\r\n") for _ in range(10)))
    answers, drawn = visit(together)
    assert len(answers) == 10 and all(b"200 OK" in each for each in answers) and drawn == 1


def test_one_who_says_nothing_is_dropped_and_too_many_are_turned_away():
    async def silent(ask):
        held = [await asyncio.open_connection("127.0.0.1", ask.port) for _ in range(MAX_OPEN)]
        await asyncio.sleep(.05)
        turned_away = await ask(b"GET / HTTP/1.1\r\n\r\n")
        dropped = []
        for reader, writer in held:
            try:
                dropped.append(await asyncio.wait_for(reader.read(), 2))
            except ConnectionError:
                dropped.append(b"")
            writer.close()
        return turned_away, dropped, await ask(b"GET / HTTP/1.1\r\n\r\n")
    (turned_away, dropped, after), _ = visit(silent, exchange=.4, idle=1)
    assert turned_away == b"" and dropped == [b""] * MAX_OPEN and b"200 OK" in after


def test_the_socket_is_the_one_systemd_passed_or_nothing():
    for environment in ({}, {"LISTEN_PID": "7", "LISTEN_FDS": "2"}, {"LISTEN_PID": "8", "LISTEN_FDS": "1"}):
        with pytest.raises(RuntimeError, match="page_socket"):
            systemd_listener(environment, 7)


def test_the_units_hold_the_port_the_user_and_the_order_of_the_wall():
    page_socket, service = ((REPO / "appliance/systemd" / name).read_text() for name in PAGE_UNITS)
    assert _parse_unit(page_socket)["Socket"]["ListenStream"] == [f"0.0.0.0:{NODE_PAGE_PORT}"]
    unit = _parse_unit(service)
    assert unit["Service"]["User"] == ["pw-page"] and unit["Service"]["CapabilityBoundingSet"] == [""]
    assert unit["Service"]["Restart"] == ["on-failure"] and unit["Unit"]["StartLimitIntervalSec"] == ["0"]
    wants = next(line for line in (REPO / "appliance/systemd/photo-wall-node.target").read_text().splitlines()
                 if line.startswith("Wants=")).split("=", 1)[1].split()
    assert "photo-wall-page.socket" in wants and "photo-wall-page.service" not in wants
    assert NODE_PAGE_PORT == 80          # the console links `http://<address>/` (domain/node-layer.tsx)


# --- asking Central ---------------------------------------------------------------------------------

class Asked:
    def __init__(self, origin="http://central.invalid:8000"):
        self.now, self.asks, self.answers, self.done = 100.0, 0, True, threading.Event()
        self.done.set()
        self.check = CentralCheck(lambda: None if origin is None else Origin.parse_root(origin), self._ask,
                                  monotonic=lambda: self.now)

    def _ask(self, _origin) -> bool:
        self.asks += 1
        self.done.wait(5)
        if self.answers is None:
            raise RuntimeError("a bug")
        return self.answers

    def settled(self) -> CentralAnswer:
        for thread in threading.enumerate():
            if thread.name == "page-central":
                thread.join(5)
        return self.check.answer()


def test_a_visitor_never_waits_for_central_and_one_answer_stands_a_while():
    asked = Asked()
    asked.done.clear()
    assert asked.check.answer() is CentralAnswer.ASKING
    assert asked.check.answer() is CentralAnswer.ASKING
    asked.now += PATIENCE
    assert asked.check.answer() is CentralAnswer.NO_ANSWER       # it takes too long: said now, not when it ends
    asked.done.set()
    assert asked.settled() is CentralAnswer.ANSWERS and asked.asks == 1
    asked.now += ASK_EVERY - 1
    assert asked.settled() is CentralAnswer.ANSWERS and asked.asks == 1
    asked.answers, asked.now = False, asked.now + 1
    asked.check.answer()
    assert asked.settled() is CentralAnswer.NO_ANSWER and asked.asks == 2


def test_an_ask_that_breaks_is_no_answer_and_no_address_is_said():
    broken = Asked()
    broken.answers = None
    broken.check.answer()
    assert broken.settled() is CentralAnswer.NO_ANSWER
    assert Asked(origin=None).check.answer() is CentralAnswer.NO_ADDRESS


@pytest.mark.parametrize("text", [None, "", "{}", "[]", json.dumps({"central_origin": "ftp://x"}), json.dumps({"central_origin": 4})])
def test_a_node_not_told_where_central_is_has_no_address(tmp_path, text):
    path = tmp_path / "public.json"
    if text is not None:
        path.write_text(text)
    assert central_origin(path) is None


def test_the_address_is_the_handoffs(tmp_path):
    (tmp_path / "public.json").write_text(json.dumps({"schema": 1, "central_origin": "http://192.0.2.1:8000"}))
    assert central_origin(tmp_path / "public.json") == Origin.parse_root("http://192.0.2.1:8000")
