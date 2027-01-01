"""Media work asked of a door (decisions 0068 and 0069): this machine's own, by its socket, or a service's, by its address."""
from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Final

import httpx

from media.work.bench import PICTURE_SECONDS
from media.work.clip import Clip, ClipWanted
from media.work.door import BEAT_SECONDS, CLIP_PATH, CLIPS_PATH, PICTURE_PATH, SIZE_HEADER
from media.work.model import PICTURE_BYTES, REASONS, NotDone, Picture, PictureWanted, Reason

_SIZE: Final = re.compile(r"([1-9][0-9]{0,4})x([1-9][0-9]{0,4})")
log = logging.getLogger(__name__)

EDGE_MAX: Final = 16384                  # contracts/models.py Variant
_TIMES: Final = httpx.Timeout(10, connect=2, read=2 * PICTURE_SECONDS)
"""A service that is not there is known soon; the work, and the library's answer before it, take as long as they do."""


_CLIP_TIMES: Final = httpx.Timeout(10, connect=2, read=4 * BEAT_SECONDS)
"""A clip takes as long as it does; whoever makes it says every BEAT_SECONDS that it still does."""
LINE_BYTES: Final = 4096


class AskedOf:
    """`MediaWork` and `Clips`. `NotDone("lost")` also for an answer that is none."""

    def __init__(self, address: str | Path, key: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        local = isinstance(address, Path)
        self._base = "http://media-work" if local else str(address).rstrip("/")
        self._socket, self._transport = str(address) if local else None, transport
        self._headers = {} if key is None else {"Authorization": f"Bearer {key}"}

    async def picture(self, wanted: PictureWanted) -> Picture:
        async with self._asked("POST", PICTURE_PATH, wanted.model_dump_json().encode(), _TIMES) as answer:
            body = await _read(answer, PICTURE_BYTES)
        size = _SIZE.fullmatch(answer.headers.get(SIZE_HEADER, ""))
        if answer.status_code != 200:
            raise NotDone(_reason(answer, body))
        if size is None or not body or max(int(size[1]), int(size[2])) > EDGE_MAX:
            raise NotDone("lost")
        return Picture(body, int(size[1]), int(size[2]))

    async def clip(self, wanted: ClipWanted) -> Clip:
        async with self._asked("POST", CLIP_PATH, wanted.model_dump_json().encode(), _CLIP_TIMES) as answer:
            if answer.status_code != 200:
                raise NotDone(_reason(answer, await _read(answer, LINE_BYTES)))
            last = b""
            async for part in answer.aiter_bytes():
                last = (last + part).lstrip(b"\n")
                if len(last) > LINE_BYTES:
                    raise NotDone("lost")
        try:
            said = json.loads(last)
            if "clip" in said:
                return Clip.model_validate(said["clip"])
            raise NotDone(said["reason"] if said["reason"] in REASONS else "lost")
        except (ValueError, TypeError, KeyError):              # cut off, or none of its answers
            raise NotDone("lost") from None

    async def file(self, sha256: str) -> AsyncGenerator[bytes, None]:
        async with self._asked("GET", CLIPS_PATH + sha256, b"", _CLIP_TIMES) as answer:
            if answer.status_code != 200:
                raise NotDone(_reason(answer, await _read(answer, LINE_BYTES)))
            async for part in answer.aiter_bytes():
                yield part

    @asynccontextmanager
    async def _asked(self, method: str, path: str, ask: bytes, times: httpx.Timeout) -> AsyncGenerator[httpx.Response, None]:
        transport = self._transport or httpx.AsyncHTTPTransport(uds=self._socket, trust_env=False)
        try:
            async with (httpx.AsyncClient(transport=transport, timeout=times, trust_env=False) as client,
                        client.stream(method, self._base + path, content=ask, headers=self._headers) as answer):
                yield answer
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as error:          # an address nobody can be asked at, too
            log.warning("media work: no answer (%s)", type(error).__name__)
            raise NotDone("lost") from None


async def _read(answer: httpx.Response, most: int) -> bytes:
    body = bytearray()
    async for part in answer.aiter_bytes():
        body += part
        if len(body) > most:
            raise NotDone("lost")
    return bytes(body)


def _reason(answer: httpx.Response, body: bytes) -> Reason:
    for reason in REASONS:
        if answer.status_code >= 400 and body == b'{"reason": "%s"}' % reason.encode():
            return reason
    log.warning("media work: answered %d, which is none of its own answers", answer.status_code)
    return "lost"


__all__ = ["AskedOf"]
