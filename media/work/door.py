"""Media work over HTTP (decision 0068): `POST /v1/picture`, one answer a connection. The connection is the work:
whoever hangs up stops it, and nothing is kept for them. With a `key`, only who sends it is heard;
`GET /healthz` says to anyone that the program runs."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import socket
import time
from typing import Final

from contracts.wire_model import decoded
from media.work.model import MediaWork, NotDone, Picture, PictureWanted, Reason

PICTURE_PATH: Final = "/v1/picture"
SIZE_HEADER: Final = "Photo-Wall-Size"
ASK_BYTES: Final = 16 * 1024
ASK_SECONDS: Final = 10.0
ANSWER_SECONDS: Final = 30.0              # whoever has not read it by then is not waited for
MAX_HEAD: Final = 8192
STATUSES: Final[dict[Reason, str]] = {
    "gone": "410 Gone", "unreadable": "422 Unprocessable Content", "library-away": "502 Bad Gateway",
    "busy": "503 Service Unavailable", "lost": "500 Internal Server Error"}
_LENGTH: Final = re.compile(rb"\r\ncontent-length:[ \t]*([0-9]{1,7})[ \t]*\r\n", re.IGNORECASE)
_KEY: Final = re.compile(rb"\r\nauthorization:[ \t]*bearer[ \t]+([!-~]{1,256})[ \t]*\r\n", re.IGNORECASE)


class Door:
    def __init__(self, work: MediaWork, *, key: str | None = None) -> None:
        self._work, self._key = work, key
        self._open, self._last = 0, time.monotonic()

    async def serve(self, listener: socket.socket, *, idle: float | None = None) -> None:
        """Until cancelled, or until nobody has asked for `idle` seconds."""
        listener.setblocking(False)
        self._last = time.monotonic()
        async with await asyncio.start_server(self._answer, sock=listener, limit=MAX_HEAD) as server:
            if idle is None:
                await server.serve_forever()
            while idle is not None and ((left := self._last + idle - time.monotonic()) > 0 or self._open):
                await asyncio.sleep(max(left, .05))

    async def _answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._open += 1
        try:
            answer = await self._reply(reader)
            async with asyncio.timeout(ANSWER_SECONDS):
                writer.write(answer)
                await writer.drain()
                writer.close()
                await writer.wait_closed()
        except (OSError, TimeoutError, _HungUp):
            writer.transport.abort()
        finally:
            self._open, self._last = self._open - 1, time.monotonic()

    async def _reply(self, reader: asyncio.StreamReader) -> bytes:
        try:
            async with asyncio.timeout(ASK_SECONDS):
                head = await reader.readuntil(b"\r\n\r\n")
                method, _, rest = head.partition(b" ")
                if method == b"GET" and rest.startswith(b"/healthz "):
                    return _said("200 OK")
                if self._key is not None and not _has(self._key, head):
                    return _said("401 Unauthorized")
                if method != b"POST" or rest.partition(b" ")[0] != PICTURE_PATH.encode():
                    return _said("404 Not Found")
                length = _LENGTH.search(head)
                if length is None or int(length[1]) > ASK_BYTES:
                    return _said("413 Content Too Large")
                wanted = decoded(PictureWanted, await reader.readexactly(int(length[1])), ASK_BYTES, "picture")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            return _said("400 Bad Request")
        try:
            return _pictured(await _unless_hung_up(reader, self._work.picture(wanted)))
        except NotDone as error:
            return _said(STATUSES[error.reason], {"reason": error.reason})


class _HungUp(Exception):
    pass


async def _unless_hung_up(reader: asyncio.StreamReader, work) -> Picture:
    doing, listening = asyncio.ensure_future(work), asyncio.ensure_future(reader.read(1))
    try:
        await asyncio.wait((doing, listening), return_when=asyncio.FIRST_COMPLETED)
        if doing.done():
            return doing.result()
        raise _HungUp
    finally:
        for task in (doing, listening):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, NotDone, OSError):
                await task


def _has(key: str, head: bytes) -> bool:
    sent = _KEY.search(head)
    return sent is not None and hmac.compare_digest(sent[1], key.encode())


def _said(status: str, body: object = None) -> bytes:
    data = b"" if body is None else json.dumps(body).encode()
    return (f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(data)}\r\n"
            "Connection: close\r\n\r\n").encode() + data


def _pictured(made: Picture) -> bytes:
    return (f"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: {len(made.jpeg)}\r\n"
            f"{SIZE_HEADER}: {made.width}x{made.height}\r\nConnection: close\r\n\r\n").encode() + made.jpeg


__all__ = ["ASK_BYTES", "PICTURE_PATH", "SIZE_HEADER", "STATUSES", "Door"]
