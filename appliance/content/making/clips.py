"""The clips this Node waits for (decision 0069), one at a time, apart from its photos. A media service makes each and
keeps its file: a Pi has no room for a conversion, nor to hold what its Player holds already, so a clip's bytes only
pass through, when the Player fetches them."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Final, Protocol

from central.photo_library.media_service import MediaService
from central.photo_library.model import LibraryAsset
from contracts.models import Variant
from media.work.clip import Clip, Clips, ClipWanted
from media.work.model import NotDone

log = logging.getLogger(__name__)

AGAIN: Final[tuple[float, ...]] = (60, 300, 900)
"""Seconds before a service that did not answer, or had no library, is asked again: after once, twice, and so on."""

ClipsOf = Callable[[MediaService], Clips]


class Wanting(Protocol):
    """Whoever waits for clips."""

    def next_clip(self) -> tuple[MediaService, LibraryAsset] | None:
        """What is wanted now, first of all."""
        ...

    def still_wants(self, video: LibraryAsset) -> bool: ...
    def clip_made(self, video: LibraryAsset, clip: Variant) -> None: ...

    def clip_refused(self, video: LibraryAsset, *, gone: bool) -> None:
        """Nothing will be made of this video: it is `gone`, or nobody can read it."""
        ...


class ClipLine:
    """`changed`: to be called after anything that `Wanting` answers by changed."""

    def __init__(self, of: ClipsOf) -> None:
        self._of, self._news = of, asyncio.Event()

    def changed(self) -> None:
        self._news.set()

    async def run(self, wanting: Wanting) -> None:
        """For as long as the program runs."""
        failures: dict[MediaService, int] = {}
        while True:
            self._news.clear()
            wanted = wanting.next_clip()
            if wanted is None:
                await self._news.wait()
                continue
            service, video = wanted
            making = asyncio.ensure_future(self._of(service).clip(ClipWanted(video=video)))
            try:
                while not making.done() and wanting.still_wants(video):
                    news = asyncio.ensure_future(self._news.wait())
                    await asyncio.wait((making, news), return_when=asyncio.FIRST_COMPLETED)
                    news.cancel()
                    self._news.clear()
                if not making.done():
                    continue
                clip = making.result()
            except NotDone as no:
                log.info("content: the media service did not make a clip: %s", no.reason)
                if no.reason in ("gone", "unreadable"):
                    wanting.clip_refused(video, gone=no.reason == "gone")
                else:
                    failures[service] = failures.get(service, 0) + 1
                    await self._rest(wanting, service, AGAIN[min(failures[service], len(AGAIN)) - 1])
                continue
            finally:
                making.cancel()
            failures.pop(service, None)
            wanting.clip_made(video, variant_of(video, clip))

    async def _rest(self, wanting: Wanting, service: MediaService, seconds: float) -> None:
        """Another service is asked at once."""
        try:
            async with asyncio.timeout(seconds):
                while (wanted := wanting.next_clip()) is None or wanted[0] == service:
                    self._news.clear()
                    await self._news.wait()
        except TimeoutError:
            pass


def variant_of(video: LibraryAsset, clip: Clip) -> Variant:
    """Named by its bytes: a clip made again may hold others."""
    return Variant(asset_id=video.asset_id, recipe_id=clip.sha256, sha256=clip.sha256, size=clip.size,
                   media_type="video/mp4", width=clip.width, height=clip.height, duration=clip.duration)


__all__ = ["AGAIN", "ClipLine", "ClipsOf", "Wanting", "variant_of"]
