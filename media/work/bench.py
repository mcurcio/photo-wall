"""Media work done here (decision 0068): the best copy the library has, then the work on it in a program of its own."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, Protocol

from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed, copy_ladder
from media.library_client import FetchedRendition, FetchStep, LibraryUnavailable
from media.models import MediaError
from media.work.alone import alone
from media.work.model import NotDone, Picture, PictureWanted
from media.work.picture import picture_of

log = logging.getLogger(__name__)

ROOM_SECONDS: Final = 5.0
"""How long it waits for room before it says `busy`: what was given up on a moment ago is still ending."""
_AWAY: Final = frozenset({"upstream_unavailable", "upstream_timeout", "upstream_permission"})


class Originals(Protocol):
    """The library, as far as media work asks it (media/immich.py `ImmichClient`)."""

    async def fetch_rendition(self, asset: LibraryAsset, *, plan: Sequence[FetchStep], needs: Sequence[FrameNeed],
                              destination: Path) -> FetchedRendition: ...

    async def close(self) -> None: ...


class Bench:
    """`library`: opens the library; None while this program has none. `reads`: what each program runs first, so that
    it reads the kinds of file this machine can. `at_once`: how many pieces of work have room together."""

    def __init__(self, library: Callable[[], Originals | None], *, reads: Callable[[], None], pixels_max: int,
                 at_once: int = 1) -> None:
        self._library, self._reads, self._pixels_max = library, reads, pixels_max
        self._room = asyncio.Semaphore(at_once)

    async def picture(self, wanted: PictureWanted) -> Picture:
        try:
            async with asyncio.timeout(ROOM_SECONDS):
                await self._room.acquire()
        except TimeoutError:
            raise NotDone("busy") from None
        try:
            return await self._made(wanted)
        finally:
            self._room.release()

    async def _made(self, wanted: PictureWanted) -> Picture:
        library = self._library()
        if library is None:
            raise NotDone("library-away")
        began = time.monotonic()
        try:
            with tempfile.TemporaryDirectory(prefix="media-work-") as folder:
                fetched = await library.fetch_rendition(
                    wanted.photo, plan=copy_ladder(wanted.photo, None), needs=(wanted.need,), destination=Path(folder) / "photo")
                made = await alone(_picture, self._reads, fetched.path, wanted.need, self._pixels_max)
        except MediaError as error:
            raise NotDone("library-away" if error.code in _AWAY else "gone" if error.code == "asset_changed"
                          else "unreadable") from None
        except LibraryUnavailable:
            raise NotDone("library-away") from None
        finally:
            with contextlib.suppress(Exception):
                await library.close()
        log.info("media work: a picture of %d x %d from the %s in %.1f s", made.width, made.height, fetched.rendition,
                 time.monotonic() - began)
        return made


def _picture(reads: Callable[[], None], file: Path, need: FrameNeed, pixels_max: int) -> Picture:
    reads()
    return picture_of(file, need, pixels_max)


__all__ = ["Bench", "Originals"]
