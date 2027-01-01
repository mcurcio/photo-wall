"""The HTTP of the Pi's own page (decision 0055): what it answers, what one visitor may cost, that it ends
when nobody looks, the socket it takes from systemd and its unit files; and the question it asks Central.

Mutation probes: draw per request; drop HEAD_SECONDS or EXCHANGE_SECONDS; answer a name anyone can register; take a press
without its Origin; turn away the newest visitor rather than the longest silent; end while an answer is being drawn; let
the ask to Central run on the visitor's time: each fails here."""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from support.repo import REPO
from test_netboot_liveness import _parse_unit

from appliance.host.node_health import PAGE_UNITS
from appliance.kernel.given_socket import systemd_listener
from appliance.page import runner, server
from appliance.page.central import (
    ASK_EVERY,
    PATIENCE,
    CentralCheck,
    central_answers,
    central_origin,
)
from appliance.page.server import MAX_OPEN, PageServer
from appliance.page.view import CentralAnswer
from contracts.central_identity import identity_body
from contracts.node_link import NODE_PAGE_PORT
from contracts.node_output import Power
from nodeapi.stored import BusAway
from uplink.origin import Origin

HOST = b"\r\nHost: 192.0.2.7\r\n\r\n"
GET = b"GET / HTTP/1.1" + HOST


async def _no_press(_power):
    raise AssertionError("nobody pressed")


def visit(drive, *, page=b"<!doctype html>page", idle=.3, takes=.02, press=_no_press, **limits):
    """`drive(ask)` against a server; `ask(raw)` sends bytes and returns the whole answer. Returns what
    drive returned and how many times the page was drawn, once the server has ended by itself."""
    drawn = []

    async def draw() -> bytes:
        drawn.append(1)
        await asyncio.sleep(takes)
        if isinstance(page, Exception):
            raise page
        return page

    async def main():
        listener = socket.create_server(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        serving = asyncio.create_task(PageServer(draw, press, idle=idle, **limits).serve(listener))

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
                  b"Cache-Control: no-store", b"Referrer-Policy: same-origin", b"Connection: close"):
        assert fence in head, fence
    assert b"unsafe" not in head and b"Server:" not in head


@pytest.mark.parametrize(("request_", "status"), [
    (b"POST / HTTP/1.1\r\nContent-Length: 2\r\n\r\nhi", b"405"), (b"DELETE / HTTP/1.1" + HOST, b"405"),
    (b"GET /etc/passwd HTTP/1.1" + HOST, b"404"), (b"GET /../ HTTP/1.1" + HOST, b"404"),
    (b"GET http://elsewhere/ HTTP/1.1" + HOST, b"404"), (b"nonsense\r\n\r\n", b"400"),
    (b"GET / HTTP/1.1\r\nA: " + b"a" * 9000 + b"\r\n\r\n", b"400"), (b"GET /?again HTTP/1.1" + HOST, b"200")])
def test_everything_else_is_refused(request_, status):
    assert once(request_).split(b" ")[1] == status


def test_head_has_no_body_and_a_page_that_cannot_be_drawn_is_one_500():
    head = once(b"HEAD / HTTP/1.1" + HOST)
    assert head.startswith(b"HTTP/1.1 200") and head.endswith(b"\r\n\r\n") and b"Content-Length: 19" in head
    assert once(GET, page=RuntimeError("x")).startswith(b"HTTP/1.1 500")


def test_visitors_at_once_share_one_drawing():
    async def together(ask):
        return await asyncio.gather(*(ask(GET) for _ in range(10)))
    answers, drawn = visit(together)
    assert len(answers) == 10 and all(b"200 OK" in each for each in answers) and drawn == 1


@pytest.mark.parametrize(("host", "status"), [
    (b"192.0.2.7", b"200"), (b"192.0.2.7:80", b"200"), (b"localhost:8080", b"200"), (b"node-28d0c1", b"200"),
    (b"Node-28d0c1.local", b"200"), (b"pi.lan", b"200"), (b"pi.home.arpa", b"200"), (b"pi.wall.internal", b"200"),
    (b"evil.example", b"421"), (b"local.evil.example", b"421"), (b"192.0.2.7.evil.example", b"421"), (b"", b"421"),
    (b"evil.example/.local", b"421"), (b"evil.example#.local", b"421"), (b"pi.lan\r\nHost: evil.example", b"421"), (None, b"421")])
def test_a_web_site_elsewhere_cannot_give_the_pi_its_own_name(host, status):
    named = b"" if host is None else b"\r\nHost: " + host
    answer = once(b"GET / HTTP/1.1" + named + b"\r\n\r\n")
    assert answer.split(b" ")[1] == status and (b"<!doctype" in answer) == (status == b"200")


async def _read(reader) -> bytes:
    try:
        return await asyncio.wait_for(reader.read(), 3)
    except ConnectionError:
        return b""


def test_one_who_says_nothing_makes_room_for_one_who_asks_and_is_dropped(monkeypatch):
    monkeypatch.setattr(server, "HEAD_SECONDS", .4)

    async def silent(ask):
        held = [await asyncio.open_connection("127.0.0.1", ask.port) for _ in range(MAX_OPEN)]
        held[1][1].write(b"GET / HT")                      # half a request is still nothing said
        await asyncio.sleep(.05)
        answered = await ask(GET)
        first = asyncio.create_task(_read(held[0][0]))
        await asyncio.sleep(.05)
        made_room = [first.done(), not held[2][0].at_eof()]
        dropped = [await first, *[await _read(reader) for reader, _writer in held[1:]]]
        for _reader, writer in held:
            writer.close()
        return answered, made_room, dropped
    (answered, made_room, dropped), _ = visit(silent, idle=1)
    assert b"200 OK" in answered and made_room == [True, True] and dropped == [b""] * MAX_OPEN


def test_with_every_place_taken_by_a_question_one_more_is_turned_away():
    async def crowd(ask):
        first = [asyncio.create_task(ask(GET)) for _ in range(MAX_OPEN)]
        await asyncio.sleep(.1)
        late = [await ask(GET) for _ in range(3)]
        return [b"200 OK" in await each for each in first], late
    (first, late), drawn = visit(crowd, takes=.5, idle=1)
    assert first == [True] * MAX_OPEN and late == [b""] * 3 and drawn == 1


def test_one_who_never_reads_the_answer_is_dropped():
    async def deaf(ask):
        with socket.create_connection(("127.0.0.1", ask.port)) as held:
            held.sendall(GET)
            await asyncio.sleep(.8)
            held.settimeout(2)
            got = 0
            with suppress(ConnectionError):
                while piece := held.recv(1 << 20):
                    got += len(piece)
        return got
    size = 40_000_000                                      # far more than the kernel's own buffers take
    assert visit(deaf, page=b"x" * size, exchange=.4)[0] < size


def test_it_ends_a_while_after_the_last_visit_and_never_while_it_answers():
    async def twice(ask):
        answers = []
        for _ in range(3):                                 # .35 s is within the idle time, twice that is not
            answers.append(b"200 OK" in await ask(GET))
            await asyncio.sleep(.35)
        return answers
    assert visit(twice, idle=.5)[0] == [True] * 3

    async def slow(ask):
        return await ask(GET)
    assert b"200 OK" in visit(slow, idle=.1, takes=.6)[0]


def test_what_one_visitor_may_cost_is_what_the_decision_says():
    assert (server.IDLE_SECONDS, server.FRESH_SECONDS, server.HEAD_SECONDS, server.EXCHANGE_SECONDS, MAX_OPEN,
            server.MAX_HEAD) == (60, 2, 3, 10, 16, 8192)
    assert (runner.READ_SECONDS, ASK_EVERY, PATIENCE) == (3, 15, 5)
    decision = (REPO / "docs/decisions/0055-a-page-on-each-pi.md").read_text()
    for said in ("| Ends after | 60 s", "for 2 seconds", "At most 16 connections", "at most every 15 s", "3 seconds to ask", "10 seconds"):
        assert said in decision, said


def test_a_drawing_reads_the_bus_no_longer_than_its_limit(monkeypatch):
    asked = []

    async def read(_latest, _history, *, url, timeout):
        asked.append(timeout)
        raise BusAway
    monkeypatch.setattr(runner, "read_stored", read)
    page = asyncio.run(runner.draw(CentralCheck(lambda: None, lambda _origin: True)))
    assert asked == [runner.READ_SECONDS] and b"could not be read just now" in page


@pytest.mark.parametrize(("word", "is_set"), [("synchronised", True), ("unsynchronised", False), (None, False)])
def test_the_kernel_says_whether_the_clock_is_set(monkeypatch, word, is_set):
    monkeypatch.setattr(runner, "wall_clock_state", lambda: word)
    clock = runner.node_clock()
    assert clock.is_set is is_set and clock.started < clock.now


def test_the_socket_is_the_one_systemd_passed_or_nothing():
    for environment in ({}, {"LISTEN_PID": "7", "LISTEN_FDS": "2"}, {"LISTEN_PID": "8", "LISTEN_FDS": "1"}):
        with pytest.raises(RuntimeError, match="no_given_socket"):
            systemd_listener(environment, 7)


def test_the_units_hold_the_port_the_user_and_the_order_of_the_wall():
    page_socket, service = ((REPO / "appliance/systemd" / name).read_text() for name in PAGE_UNITS)
    assert _parse_unit(page_socket)["Socket"]["ListenStream"] == [f"0.0.0.0:{NODE_PAGE_PORT}"]
    unit = _parse_unit(service)
    assert unit["Service"]["User"] == ["pw-page"] and unit["Service"]["CapabilityBoundingSet"] == [""]
    assert unit["Unit"]["StartLimitIntervalSec"] == ["0"]
    assert _parse_unit(page_socket)["Socket"]["TriggerLimitIntervalSec"] == ["0"]
    for key, value in {"Restart": "on-failure", "RestartSec": "2", "RestartMaxDelaySec": "60", "MemoryMax": "96M",
                       "MemorySwapMax": "0", "CPUQuota": "50%", "OOMScoreAdjust": "500", "ProtectSystem": "strict",
                       "ProtectHome": "yes", "PrivateDevices": "yes", "NoNewPrivileges": "yes", "Slice": "photowallbase.slice",
                       "ProtectProc": "invisible", "UMask": "0077", "SystemCallArchitectures": "native"}.items():
        assert unit["Service"][key] == [value], key
    # The kernel's word on the clock is an adjtimex call, which @system-service and ProtectClock= both refuse.
    assert unit["Service"]["SystemCallFilter"] == ["@system-service adjtimex clock_adjtime"]
    assert "ProtectClock" not in unit["Service"]
    wants = next(line for line in (REPO / "appliance/systemd/photo-wall-node.target").read_text().splitlines()
                 if line.startswith("Wants=")).split("=", 1)[1].split()
    assert "photo-wall-page.socket" in wants and "photo-wall-page.service" not in wants
    assert NODE_PAGE_PORT == 80          # the console links `http://<address>/` (domain/node-layer.tsx)


# --- a press (decision 0061) --------------------------------------------------------------------------

def form(body: bytes = b"power=off", *, host: bytes = b"192.0.2.7", origin: bytes | None = b"http://192.0.2.7",
         length: bytes | None = None, more: bytes = b"") -> bytes:
    said = b"" if origin is None else b"\r\nOrigin: " + origin
    return (b"POST /holds HTTP/1.1\r\nHost: " + host + said + more + b"\r\nContent-Length: "
            + (str(len(body)).encode() if length is None else length) + b"\r\n\r\n" + body)


def pressing(raw: bytes, taken: bool = True) -> tuple[bytes, list]:
    """The answer to `raw`, and what was pressed."""
    pressed = []

    async def press(power):
        pressed.append(power)
        return taken
    return once(raw, press=press), pressed


@pytest.mark.parametrize(("body", "power"), [(b"power=off", Power.OFF), (b"power=on", Power.ON), (b"power=resume", None)])
def test_a_press_goes_to_the_pi_and_back_to_the_page(body, power):
    answer, pressed = pressing(form(body))
    assert answer.startswith(b"HTTP/1.1 303 ") and b"\r\nLocation: /\r\n" in answer and pressed == [power]


@pytest.mark.parametrize(("raw", "status"), [
    # No other web site can press for a visitor: the browser says whose page the form was on.
    (form(origin=None), b"403"), (form(origin=b"null"), b"403"), (form(origin=b"http://evil.example"), b"403"),
    (form(origin=b"https://192.0.2.7"), b"403"), (form(origin=b"http://192.0.2.7:8080"), b"403"),
    (form(origin=b"http://192.0.2.7", more=b"\r\nOrigin: http://evil.example"), b"403"),
    (form(host=b"evil.example", origin=b"http://evil.example"), b"421"),
    (form(b"power=dim"), b"400"), (form(b""), b"400"), (form(b"power=off&power=on"), b"400"), (form(length=b"-1"), b"400"),
    (form(length=b"99999999"), b"400"), (form(length=b"9" * 5000), b"400"), (form(length=b"9", more=b"\r\nContent-Length: 9"), b"400"),
    (b"GET /holds HTTP/1.1" + HOST, b"405"), (b"POST /holds/x HTTP/1.1" + HOST, b"405")])
def test_any_other_press_is_refused_and_presses_nothing(raw, status):
    answer, pressed = pressing(raw)
    assert answer.split(b" ")[1] == status and pressed == []


def test_one_who_sends_no_form_makes_room_for_one_who_asks():
    """Mutation probe: count a press's head as said -> sixteen of them turn everyone away."""
    async def heads(ask):
        held = [await asyncio.open_connection("127.0.0.1", ask.port) for _ in range(MAX_OPEN)]
        for _reader, writer in held:
            writer.write(form(length=b"20"))
        await asyncio.sleep(.1)
        answered = await ask(GET)
        for _reader, writer in held:
            writer.close()
        return answered
    assert b"200 OK" in visit(heads, idle=1)[0]


@pytest.mark.parametrize("name", [b"Host", b"Origin", b"Content-Length"])
def test_a_header_of_blanks_costs_no_time(name):
    """Mutation probe: trim the blanks in the pattern -> minutes, in which nobody is answered."""
    raw = b"POST /holds HTTP/1.1\r\n" + name + b":" + b" " * 8000 + b"\n\r\n\r\n"
    started = time.monotonic()
    assert once(raw).split(b" ")[1] in (b"421", b"403") and time.monotonic() - started < 2


def test_a_form_that_never_comes_whole_is_dropped(monkeypatch):
    monkeypatch.setattr(server, "HEAD_SECONDS", .2)
    assert pressing(form(length=b"20")) == (b"", [])


def test_a_press_that_came_to_nothing_says_so():
    answer, _ = pressing(form(), taken=False)
    assert answer.startswith(b"HTTP/1.1 503 ") and b"could not do that just now" in answer


def test_the_page_after_a_press_is_drawn_anew():
    """Mutation probe: keep the shared drawing -> the button seems to have done nothing for 2 seconds."""
    async def press(_power):
        return True

    async def look_press_look(ask):
        return [await ask(raw) for raw in (GET, GET, form(), GET)]
    answers, drawn = visit(look_press_look, press=press)
    assert [answer.split(b" ")[1] for answer in answers] == [b"200", b"200", b"303", b"200"] and drawn == 2


def test_a_press_the_bus_does_not_answer_is_not_taken():
    with socket.create_server(("127.0.0.1", 0)) as closed:
        port = closed.getsockname()[1]
    assert asyncio.run(runner.press(Power.OFF, url=f"nats://127.0.0.1:{port}")) is False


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


class _Central(BaseHTTPRequestHandler):
    body = b""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *_args):
        pass


@pytest.mark.parametrize(("body", "answers"), [(identity_body(), True), (b"<html>a proxy's page</html>", False), (None, False)])
def test_only_central_itself_is_an_answer_and_its_address_is_never_logged(caplog, body, answers):
    caplog.set_level("DEBUG")
    with HTTPServer(("127.0.0.1", 0), type("Central", (_Central,), {"body": body or b""})) as http:
        port = http.server_address[1]
        if body is None:
            http.server_close()                            # nobody listens there
        else:
            threading.Thread(target=http.handle_request, daemon=True).start()
        assert central_answers(Origin.parse_root(f"http://127.0.0.1:{port}")) is answers
    assert "127.0.0.1" not in caplog.text and str(port) not in caplog.text
