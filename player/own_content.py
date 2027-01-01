"""What this Pi's Content states and holds for the Player (decisions 0063 and 0067): the queues followed on the
Node's bus, and their photos and clips read from Content on this machine alone.

No Central and no Immich here: the address is the one constant `OWN_MEDIA_URL` (contracts/own_show.py),
never one a message names. A photo's bytes are checked against the digest and size its queue states.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Final, Protocol

import httpx

from contracts.models import Variant
from contracts.node_link import NODE_BUS_URL
from contracts.node_queue import NODE_QUEUES_KEY, NodeQueues, decode_node_queues
from contracts.own_show import CONTENT_LINE, OWN_MEDIA_URL
from nodeapi.node import StateReader

log = logging.getLogger(__name__)

READER_COMPONENT: Final = "player"
OWN_FILE_BYTES: Final = 40 * 1024 * 1024
"""The largest file read from Content: a clip (media/work/clip.py `CLIP_BYTES`)."""


class OwnContent(Protocol):
    """The Player's side of Content."""

    def follow(self, changed: Callable[[NodeQueues | None], None]) -> None:
        """Call `changed`, on a thread of its own, with each statement of the queues."""

    async def photo(self, variant: Variant) -> bytes | None:
        """The photo's bytes, or None when Content does not serve them now."""

    def stop(self) -> None: ...


class NodeContent:
    """`OwnContent` on this Node. Built on any thread; `follow` starts it."""

    def __init__(self, url: str = NODE_BUS_URL, media_url: str = OWN_MEDIA_URL) -> None:
        self._url, self._media_url = url, media_url
        self._reader: StateReader | None = None

    def follow(self, changed: Callable[[NodeQueues | None], None]) -> None:
        def offered(key: str, value: bytes) -> None:
            try:
                queues = decode_node_queues(value)
            except ValueError:
                log.warning("player: queues the codec refuses are dropped; the last stays")
                return
            changed(queues)

        self._reader = StateReader(READER_COMPONENT, CONTENT_LINE, frozenset({NODE_QUEUES_KEY}), url=self._url)
        self._reader.state.on_change(offered)
        self._reader.start()

    async def photo(self, variant: Variant) -> bytes | None:
        body = bytearray()
        try:
            async with (httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=10) as client,
                        client.stream("GET", self._media_url + variant.path) as response):
                if response.status_code != 200 or variant.size > OWN_FILE_BYTES:
                    return None
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > variant.size:
                        return None
        except (httpx.HTTPError, OSError):
            return None
        return bytes(body) if len(body) == variant.size else None

    def stop(self) -> None:
        if self._reader is not None:
            self._reader.stop(0)
            self._reader = None


__all__ = ["OWN_FILE_BYTES", "NodeContent", "OwnContent"]
