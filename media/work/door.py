"""Media work over HTTP (decisions 0068 and 0069): `POST /v1/picture`, one answer a connection. The connection is the
work: whoever hangs up stops it. Where clips are made too, `POST /v1/clip` answers at once that it was heard, then an
empty line every few seconds while it is made, and last a line with what came of it; `GET /v1/clips/<sha256>` is its
file. With a `key`, only who sends it is heard; `GET /healthz` says to anyone that the program runs."""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import socket
import time
from collections.abc import Awaitable, Callable
from typing import Final

from contracts.wire_model import decoded
from media.work.clip import Clips, ClipWanted
from media.work.model import MediaWork, NotDone, Picture, PictureWanted, Reason

PICTURE_PATH: Final = "/v1/picture"
CLIP_PATH: Final = "/v1/clip"
CLIPS_PATH: Final = "/v1/clips/"
SIZE_HEADER: Final = "Photo-Wall-Size"
ASK_BYTES: Final = 16 * 1024
ASK_SECONDS: Final = 10.0
ANSWER_SECONDS: Final = 30.0              # whoever has not read it by then is not waited for
BEAT_SECONDS: Final = 5.0                 # so an asker knows within seconds that nobody is there any more
MAX_HEAD: Final = 8192
STATUSES: Final[dict[Reason, str]] = {
    "gone": "410 Gone", "unreadable": "422 Unprocessable Content", "library-away": "502 Bad Gateway",
    "busy": "503 Service Unavailable", "lost": "500 Internal Server Error"}
_LENGTH: Final = re.compile(rb"\r\ncontent-length:[ \t]*([0-9]{1,7})[ \t]*\r\n", re.IGNORECASE)
_SHA256: Final = re.compile(rb"[a-f0-9]{64}")
_KEY: Final = re.compile(rb"\r\nauthorization:[ \t]*bearer[ \t]+([!-~]{1,256})[ \t]*\r\n", re.IGNORECASE)


class Door:
    def __init__(self, work: MediaWork, *, clips: Clips | None = None, key: str | None = None) -> None:
        self._work, self._clips, self._key = work, clips, key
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
            await self._reply(reader, writer)
            async with asyncio.timeout(ANSWER_SECONDS):
                writer.close()
                await writer.wait_closed()
        except (OSError, TimeoutError, _HungUp):
            writer.transport.abort()
        finally:
            self._open, self._last = self._open - 1, time.monotonic()

    async def _reply(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        match ask := await self._asked(reader):
            case PictureWanted():
                try:
                    answer = _pictured(await _unless_hung_up(reader, self._work.picture(ask)))
                except NotDone as error:
                    answer = _said(STATUSES[error.reason], {"reason": error.reason})
                await _send(writer, answer)
            case ClipWanted() if self._clips is not None:
                await self._make_clip(self._clips, ask, reader, writer)
            case str() if self._clips is not None:
                await _hand_over(self._clips, ask, writer)
            case bytes():
                await _send(writer, ask)

    async def _asked(self, reader: asyncio.StreamReader) -> PictureWanted | ClipWanted | str | bytes:
        """What is wanted: a picture, a clip, or a clip's file by its digest; or the answer that refuses it."""
        try:
            async with asyncio.timeout(ASK_SECONDS):
                head = await reader.readuntil(b"\r\n\r\n")
                method, _, rest = head.partition(b" ")
                if method == b"GET" and rest.startswith(b"/healthz "):
                    return _said("200 OK")
                if self._key is not None and not _has(self._key, head):
                    return _said("401 Unauthorized")
                path = rest.partition(b" ")[0]
                if method == b"GET" and self._clips is not None and path.startswith(CLIPS_PATH.encode()) and _SHA256.fullmatch(
                        sha256 := path.removeprefix(CLIPS_PATH.encode())):
                    return sha256.decode()
                kind = {PICTURE_PATH.encode(): PictureWanted,
                        **({} if self._clips is None else {CLIP_PATH.encode(): ClipWanted})}.get(path)
                if method != b"POST" or kind is None:
                    return _said("404 Not Found")
                length = _LENGTH.search(head)
                if length is None or int(length[1]) > ASK_BYTES:
                    return _said("413 Content Too Large")
                return decoded(kind, await reader.readexactly(int(length[1])), ASK_BYTES, "media_work")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError):
            return _said("400 Bad Request")

    async def _make_clip(self, clips: Clips, wanted: ClipWanted, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        async def beat() -> None:
            await _send(writer, b"\n")

        await _send(writer, b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\nConnection: close\r\n\r\n")
        try:
            clip = await _unless_hung_up(reader, clips.clip(wanted), beat)
            last: object = {"clip": clip.model_dump(mode="json")}
        except NotDone as error:
            last = {"reason": error.reason}
        await _send(writer, json.dumps(last).encode() + b"\n")


class _HungUp(Exception):
    pass


async def _send(writer: asyncio.StreamWriter, data: bytes) -> None:
    async with asyncio.timeout(ANSWER_SECONDS):
        writer.write(data)
        await writer.drain()


async def _hand_over(clips: Clips, sha256: str, writer: asyncio.StreamWriter) -> None:
    """Its length is not said: whoever fetches it was told it with the clip, and checks."""
    async with contextlib.aclosing(clips.file(sha256)) as parts:
        begun = False
        try:
            async for part in parts:
                if not begun:
                    await _send(writer, b"HTTP/1.1 200 OK\r\nContent-Type: video/mp4\r\nConnection: close\r\n\r\n")
                    begun = True
                await _send(writer, part)
        except NotDone as error:
            await _send(writer, _said(STATUSES[error.reason], {"reason": error.reason}))


async def _unless_hung_up[T](reader: asyncio.StreamReader, work: Awaitable[T], beat: Callable[[], Awaitable[None]] | None = None) -> T:
    doing, listening = asyncio.ensure_future(work), asyncio.ensure_future(reader.read(1))
    try:
        while not (await asyncio.wait((doing, listening), return_when=asyncio.FIRST_COMPLETED,
                                      timeout=None if beat is None else BEAT_SECONDS))[0]:
            if beat is not None:
                await beat()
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


__all__ = ["ASK_BYTES", "CLIPS_PATH", "CLIP_PATH", "PICTURE_PATH", "SIZE_HEADER", "STATUSES", "Door"]
