"""The clips this Node waits for (decision 0069), one at a time, apart from its photos. A media service makes each and
keeps its file: a Pi has no room for a conversion, nor to hold what its Player holds already, so a clip's bytes only
pass through, when the Player fetches them."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, Protocol

from central.photo_library.media_service import MediaService
from central.photo_library.model import LibraryAsset
from contracts.models import Variant
from media.work.clip import Clip, Clips, ClipWanted
from media.work.model import NotDone

log = logging.getLogger(__name__)

AGAIN: Final[tuple[float, ...]] = (60, 300, 900)
"""Seconds before a video is asked for again that the service did not make for now: after once, twice, and so on."""
REFUSED_IN_A_ROW: Final = 3
"""After so many that nothing can be made of, each next one waits AGAIN's first: the service fetches every one whole to
find out, and a library can be full of them."""

ClipsOf = Callable[[MediaService], Clips]
Resting = Callable[[MediaService, LibraryAsset], bool]


class Wanting(Protocol):
    """Whoever waits for clips."""

    def next_clip(self, resting: Resting) -> tuple[MediaService, LibraryAsset] | None:
        """What is wanted now, first of all but those `resting`."""
        ...

    def still_wants(self, video: LibraryAsset) -> bool: ...
    def clip_made(self, video: LibraryAsset, clip: Variant) -> None: ...

    def clip_refused(self, video: LibraryAsset, *, gone: bool) -> None:
        """Nothing will be made of this video: it is `gone`, or nobody can read it."""
        ...


@dataclass(frozen=True)
class _Rest:
    """A video that is not asked for before `until`, after failing so many `times`."""
    service: MediaService
    video: LibraryAsset
    times: int
    until: float


class ClipLine:
    """`changed`: to be called after anything that `Wanting` answers by changed. A video that fails rests by itself,
    and the next is asked for: one that fails each time holds up no other."""

    def __init__(self, of: ClipsOf) -> None:
        self._of, self._news = of, asyncio.Event()
        self._rests: dict[str, _Rest] = {}                     # by asset

    def changed(self) -> None:
        self._news.set()

    def failed(self, service: MediaService, video: LibraryAsset) -> None:
        """It is asked for again, later."""
        rest = self._rests.get(video.asset_id)
        times = 1 if rest is None or rest.service != service else rest.times + 1
        self._rests[video.asset_id] = _Rest(service, video, times, _now() + AGAIN[min(times, len(AGAIN)) - 1])

    async def run(self, wanting: Wanting) -> None:
        """For as long as the program runs."""
        refused = 0
        while True:
            self._news.clear()
            self._rests = {asset: rest for asset, rest in self._rests.items() if wanting.still_wants(rest.video)}
            wanted = wanting.next_clip(self._is_resting)
            if wanted is None:
                await self._news_or_rested()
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
                if no.reason not in ("gone", "unreadable"):
                    self.failed(service, video)
                    continue
                wanting.clip_refused(video, gone=no.reason == "gone")
                refused += 1
                if refused >= REFUSED_IN_A_ROW:
                    await asyncio.sleep(AGAIN[0])
                continue
            finally:
                making.cancel()
            refused = 0
            self._rests.pop(video.asset_id, None)
            wanting.clip_made(video, variant_of(video, clip))

    def _is_resting(self, service: MediaService, video: LibraryAsset) -> bool:
        rest = self._rests.get(video.asset_id)
        return rest is not None and rest.service == service and _now() < rest.until

    async def _news_or_rested(self) -> None:
        now = _now()
        ends = min((rest.until - now for rest in self._rests.values() if rest.until > now), default=None)
        try:
            async with asyncio.timeout(ends):
                await self._news.wait()
        except TimeoutError:
            pass


def _now() -> float:
    return asyncio.get_running_loop().time()


def variant_of(video: LibraryAsset, clip: Clip) -> Variant:
    """Named by its bytes: a clip made again may hold others."""
    return Variant(asset_id=video.asset_id, recipe_id=clip.sha256, sha256=clip.sha256, size=clip.size,
                   media_type="video/mp4", width=clip.width, height=clip.height, duration=clip.duration)


__all__ = ["AGAIN", "ClipLine", "ClipsOf", "Resting", "Wanting", "variant_of"]
