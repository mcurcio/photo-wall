"""The HTTP the Pi's own page speaks (decision 0055): GET and HEAD of `/`, and POST of `/holds`, which presses
All off, All on or Resume schedule (decision 0061). Nothing else. Anyone on the home network may connect, so what one visitor can cost is bounded before anything is read: MAX_OPEN
connections, HEAD_SECONDS to send a request, EXCHANGE_SECONDS for a whole exchange, MAX_HEAD bytes of
request (MAX_FORM of a form), one answer a connection. When all are taken, the one that has been silent
longest makes room, so nobody holds the page by saying nothing. Of a request's headers only Host is looked
at, and of a press its Origin and length: the page answers to an address or to a name nobody can register, so a web site elsewhere cannot point its own name at the Pi
and read the page in a visitor's browser (DNS rebinding). A press is refused unless the browser says it came
from this very page (`Origin`), so no other web site can press for a visitor. A press is asked of the Pi at
once and answered with the page to look at next (303), drawn anew. One drawing serves every visitor for
FRESH_SECONDS, however many ask at once.

The listening socket is systemd's. `serve` ends once nobody has asked for IDLE_SECONDS, and systemd starts
the page again at the next connection, which waits in the socket meanwhile.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Final

from appliance.page.html import CONTENT_SECURITY_POLICY, HOLDS_PATH, not_done_html
from contracts.node_output import Power

log = logging.getLogger(__name__)

IDLE_SECONDS: Final = 60.0
FRESH_SECONDS: Final = 2.0
HEAD_SECONDS: Final = 3.0
EXCHANGE_SECONDS: Final = 10.0
MAX_OPEN: Final = 16
MAX_HEAD: Final = 8192
MAX_FORM: Final = 64
PRESSES: Final = {b"power=off": Power.OFF, b"power=on": Power.ON, b"power=resume": None}

_HEADERS: Final = (
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY), ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
    ("Cross-Origin-Resource-Policy", "same-origin"), ("Cache-Control", "no-store"), ("Connection", "close"))
_REASONS: Final = {200: "OK", 303: "See Other", 400: "Bad Request", 403: "Forbidden", 404: "Not Found",
                   405: "Method Not Allowed", 421: "Misdirected Request", 500: "Internal Server Error",
                   503: "Service Unavailable"}


class PageServer:
    """`draw`: the page now. It is asked for on this server's loop, one at a time. `press`: a person pressed
    All on, All off, or Resume schedule (None); whether the Pi took it."""

    def __init__(self, draw: Callable[[], Awaitable[bytes]], press: Callable[[Power | None], Awaitable[bool]], *, idle: float = IDLE_SECONDS,
                 fresh: float = FRESH_SECONDS, exchange: float = EXCHANGE_SECONDS) -> None:
        self._press = press
        self._draw, self._idle, self._fresh, self._exchange = draw, idle, fresh, exchange
        self._drawing = asyncio.Lock()
        self._page: tuple[float, bytes] | None = None
        self._open = 0
        self._silent: dict[asyncio.StreamWriter, None] = {}       # who has not sent a request yet, oldest first
        self._last = time.monotonic()

    async def serve(self, listener: socket.socket) -> None:
        """Answer on `listener` until nobody has asked for the idle time."""
        listener.setblocking(False)
        self._last = time.monotonic()
        server = await asyncio.start_server(self._answer, sock=listener, limit=MAX_HEAD)
        async with server:
            while (left := self._last + self._idle - time.monotonic()) > 0 or self._open:
                await asyncio.sleep(max(left, .05))

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._open >= MAX_OPEN:
            if not self._silent:
                writer.transport.abort()
                return
            oldest = next(iter(self._silent))
            del self._silent[oldest]
            oldest.transport.abort()
        self._open += 1
        self._silent[writer] = None
        self._last = time.monotonic()
        try:
            async with asyncio.timeout(self._exchange):
                writer.write(await self._reply(reader, writer))
                await writer.drain()
                writer.close()
                await writer.wait_closed()
        except (OSError, TimeoutError):
            writer.transport.abort()
        finally:
            self._silent.pop(writer, None)
            self._open -= 1

    async def _reply(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bytes:
        try:
            async with asyncio.timeout(HEAD_SECONDS):
                head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return _response(400)
        request = head.partition(b"\r\n")[0].split(b" ")
        if len(request) != 3 or not request[2].startswith(b"HTTP/1."):
            return _response(400)
        method, target, _version = request
        if method != b"POST":                  # a press has said nothing until its form is here
            self._silent.pop(writer, None)
        allowed = (b"POST",) if target == HOLDS_PATH.encode() else (b"GET", b"HEAD")
        if method not in allowed:
            return _response(405, extra=(("Allow", b", ".join(allowed).decode()),))
        if not _is_home_host(head):
            return _response(421, bodiless=method == b"HEAD")
        if method == b"POST":
            return await self._pressed(head, reader, writer)
        if target.partition(b"?")[0] != b"/":
            return _response(404, bodiless=method == b"HEAD")
        try:
            page = await self._current()
        except Exception:                      # one visitor's 500, never the end of the program
            log.exception("drawing the page")
            return _response(500, bodiless=method == b"HEAD")
        return _response(200, page, bodiless=method == b"HEAD")

    async def _pressed(self, head: bytes, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bytes:
        if not _is_from_this_page(head):
            return _response(403)
        length = _one(_LENGTH, head)
        if length is None or not length.isdigit() or len(length) > 4 or int(length) > MAX_FORM:
            return _response(400)
        try:
            async with asyncio.timeout(HEAD_SECONDS):
                form = await reader.readexactly(int(length))
        except asyncio.IncompleteReadError:
            return _response(400)
        self._silent.pop(writer, None)
        if form not in PRESSES:
            return _response(400)
        taken = await self._press(PRESSES[form])
        async with self._drawing:              # a drawing under way may have read what was there before
            self._page = None
        return _response(303, extra=(("Location", "/"),)) if taken else _response(503, not_done_html())

    async def _current(self) -> bytes:
        async with self._drawing:
            if self._page is None or time.monotonic() - self._page[0] >= self._fresh:
                self._page = None
                page = await self._draw()
                self._page = (time.monotonic(), page)
            return self._page[1]


def _header(name: bytes) -> re.Pattern[bytes]:
    return re.compile(rb"\r\n" + name + rb":([^\r\n]*)(?=\r\n)", re.IGNORECASE)


_HOST: Final = _header(b"host")
_ORIGIN: Final = _header(b"origin")
_LENGTH: Final = _header(b"content-length")
_HOME_NAME: Final = re.compile(r"[a-z0-9-]+|(?:[a-z0-9-]+\.)+(?:local|lan|home|internal|localdomain|home\.arpa)")


def _one(header: re.Pattern[bytes], head: bytes) -> bytes | None:
    """The header's value when the request has it exactly once."""
    named = header.findall(head)
    return named[0].strip(b" \t") if len(named) == 1 else None


def _is_from_this_page(head: bytes) -> bool:
    """Whether the browser says the form was on a page of the very address it is sent to."""
    origin, host = _one(_ORIGIN, head), _one(_HOST, head)
    return origin is not None and host is not None and origin.lower() == b"http://" + host.lower()


def _is_home_host(head: bytes) -> bool:
    """Whether the request names the Pi by its address, or by a name that only a home network gives."""
    named = _one(_HOST, head)
    if named is None:
        return False
    host = named.decode("latin-1").lower().partition(":")[0]
    try:
        return bool(ipaddress.IPv4Address(host))
    except ValueError:
        return _HOME_NAME.fullmatch(host) is not None


def _response(status: int, page: bytes | None = None, *, bodiless: bool = False,
              extra: tuple[tuple[str, str], ...] = ()) -> bytes:
    kind = "text/plain" if page is None else "text/html"
    body = f"{_REASONS[status]}\n".encode() if page is None else page
    headers = (("Content-Type", f"{kind}; charset=utf-8"), ("Content-Length", str(len(body))), *_HEADERS, *extra)
    head = f"HTTP/1.1 {status} {_REASONS[status]}\r\n" + "".join(f"{name}: {value}\r\n" for name, value in headers) + "\r\n"
    return head.encode("ascii") + (b"" if bodiless else body)


def systemd_listener(environment: dict[str, str], pid: int) -> socket.socket:
    """The one socket systemd passed (sd_listen_fds): file descriptor 3. RuntimeError("page_socket") when
    this program was not started with exactly one."""
    if environment.get("LISTEN_PID") != str(pid) or environment.get("LISTEN_FDS") != "1":
        raise RuntimeError("page_socket")
    listener = socket.socket(fileno=3)
    with contextlib.suppress(OSError):
        listener.set_inheritable(False)
    return listener


__all__ = ["EXCHANGE_SECONDS", "FRESH_SECONDS", "HEAD_SECONDS", "IDLE_SECONDS", "MAX_HEAD", "MAX_OPEN", "PageServer", "systemd_listener"]
