"""Media work asked of a door (decision 0068): this machine's own, by its socket, or a service's, by its address."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import httpx

from contracts.models import MAX_VARIANT_BYTES
from media.work.alone import SECONDS
from media.work.door import PICTURE_PATH, SIZE_HEADER
from media.work.model import REASONS, NotDone, Picture, PictureWanted, Reason

_SIZE: Final = re.compile(r"([1-9][0-9]{0,4})x([1-9][0-9]{0,4})")
_TIMES: Final = httpx.Timeout(10, connect=2, read=2 * SECONDS)
"""A service that is not there is known soon; the work, and the library's answer before it, take as long as they do."""


class AskedOf:
    """`MediaWork`. `NotDone("lost")` also for an answer that is none."""

    def __init__(self, address: str | Path, key: str | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        local = isinstance(address, Path)
        self._base = "http://media-work" if local else str(address).rstrip("/")
        self._socket, self._transport = str(address) if local else None, transport
        self._headers = {} if key is None else {"Authorization": f"Bearer {key}"}

    async def picture(self, wanted: PictureWanted) -> Picture:
        transport = self._transport or httpx.AsyncHTTPTransport(uds=self._socket, trust_env=False)
        try:
            async with (httpx.AsyncClient(transport=transport, timeout=_TIMES, trust_env=False) as client,
                        client.stream("POST", self._base + PICTURE_PATH, content=wanted.model_dump_json().encode(),
                                      headers=self._headers) as answer):
                body = bytearray()
                async for part in answer.aiter_bytes():
                    body += part
                    if len(body) > MAX_VARIANT_BYTES:
                        raise NotDone("lost")
        except httpx.HTTPError:
            raise NotDone("lost") from None
        size = _SIZE.fullmatch(answer.headers.get(SIZE_HEADER, ""))
        if answer.status_code != 200:
            raise NotDone(_reason(answer, bytes(body)))
        if size is None or not body:
            raise NotDone("lost")
        return Picture(bytes(body), int(size[1]), int(size[2]))


def _reason(answer: httpx.Response, body: bytes) -> Reason:
    for reason in REASONS:
        if answer.status_code >= 400 and body == b'{"reason": "%s"}' % reason.encode():
            return reason
    return "lost"


__all__ = ["AskedOf"]
