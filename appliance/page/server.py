"""The HTTP the Pi's own page speaks (decision 0048): GET and HEAD of `/`, and nothing else. Anyone on the
home network may connect, so what one visitor can cost is bounded before anything is read: MAX_OPEN
connections, EXCHANGE_SECONDS for a whole exchange, MAX_HEAD bytes of request, one answer a connection. A
request's headers and body are never looked at. One drawing serves every visitor for FRESH_SECONDS, however
many ask at once.

The listening socket is systemd's. `serve` ends once nobody has asked for IDLE_SECONDS, and systemd starts
the page again at the next connection, which waits in the socket meanwhile.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Final

from appliance.page.html import CONTENT_SECURITY_POLICY

log = logging.getLogger(__name__)

IDLE_SECONDS: Final = 60.0
FRESH_SECONDS: Final = 2.0
EXCHANGE_SECONDS: Final = 10.0
MAX_OPEN: Final = 16
MAX_HEAD: Final = 8192

_HEADERS: Final = (
    ("Content-Security-Policy", CONTENT_SECURITY_POLICY), ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
    ("Cross-Origin-Resource-Policy", "same-origin"), ("Cache-Control", "no-store"), ("Connection", "close"))
_REASONS: Final = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed",
                   500: "Internal Server Error"}


class PageServer:
    """`draw`: the page now. It is asked for on this server's loop, one at a time."""

    def __init__(self, draw: Callable[[], Awaitable[bytes]], *, idle: float = IDLE_SECONDS,
                 fresh: float = FRESH_SECONDS, exchange: float = EXCHANGE_SECONDS) -> None:
        self._draw, self._idle, self._fresh, self._exchange = draw, idle, fresh, exchange
        self._drawing = asyncio.Lock()
        self._page: tuple[float, bytes] | None = None
        self._open = 0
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
            writer.transport.abort()
            return
        self._open += 1
        self._last = time.monotonic()
        try:
            async with asyncio.timeout(self._exchange):
                writer.write(await self._reply(reader))
                await writer.drain()
                writer.close()
                await writer.wait_closed()
        except (OSError, TimeoutError):
            writer.transport.abort()
        finally:
            self._open -= 1

    async def _reply(self, reader: asyncio.StreamReader) -> bytes:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return _response(400)
        request = head.partition(b"\r\n")[0].split(b" ")
        if len(request) != 3 or not request[2].startswith(b"HTTP/1."):
            return _response(400)
        method, target, _version = request
        if method not in (b"GET", b"HEAD"):
            return _response(405, extra=(("Allow", "GET, HEAD"),))
        if target.partition(b"?")[0] != b"/":
            return _response(404, bodiless=method == b"HEAD")
        try:
            page = await self._current()
        except Exception:                      # one visitor's 500, never the end of the program
            log.exception("drawing the page")
            return _response(500, bodiless=method == b"HEAD")
        return _response(200, page, bodiless=method == b"HEAD")

    async def _current(self) -> bytes:
        async with self._drawing:
            if self._page is None or time.monotonic() - self._page[0] >= self._fresh:
                self._page = None
                page = await self._draw()
                self._page = (time.monotonic(), page)
            return self._page[1]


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


__all__ = ["EXCHANGE_SECONDS", "FRESH_SECONDS", "IDLE_SECONDS", "MAX_HEAD", "MAX_OPEN", "PageServer", "systemd_listener"]
