"""The one way the rest of Content has a file made (decision 0067): `Maker`. `Workshops` has it made as sharp as the
Frame, by media work (decision 0069): a service when the Node was given one, else this Pi's own. What neither makes is
made here `from_the_preview`, smaller: a photo that is less sharp is better than none."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, Protocol

from central.photo_library.media_service import MediaService
from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed
from contracts.models import Variant
from contracts.node_queue import Why
from media.library_client import FetchedRendition, FetchStep
from media.models import MediaError
from media.work.model import (
    PICTURE_RECIPE,
    MediaWork,
    NotDone,
    Picture,
    PictureWanted,
    reason_of,
)
from media.work.picture import picture_of

log = logging.getLogger(__name__)

SERVICE_SECONDS: Final = 20.0
"""How long a service has for one photo."""
REST_SECONDS: Final = 60.0
"""How long a service that gave no answer is left alone: every photo waits for it in turn."""
PREVIEW_PIXELS: Final = 2_500_000
"""The most pixels this program decodes: its memory is small, and Immich's default preview is 1.4 million."""


class Copies(Protocol):
    """Where the library's copy of a photo comes from (media/immich.py `ImmichClient`)."""

    async def fetch_rendition(self, asset: LibraryAsset, plan: Sequence[FetchStep], needs: Sequence[FrameNeed],
                              destination: Path) -> FetchedRendition: ...


class CannotMake(Exception):
    """This photo's problem alone."""

    def __init__(self, why: Why) -> None:
        super().__init__(why)
        self.why: Why = why


class Maker(Protocol):
    async def __call__(self, copies: Copies, asset: LibraryAsset, need: FrameNeed, service: MediaService | None
                       ) -> tuple[Variant, bytes]:
        """The file the Player shows on a Frame of this `need`. CannotMake; MediaError when the library does not
        answer or refuses."""
        ...


class Workshops:
    """`Maker`. `here`: this Pi's own media work; `of`: the one a service does."""

    def __init__(self, here: MediaWork, of: Callable[[MediaService], MediaWork],
                 *, time: Callable[[], float] = time.monotonic) -> None:
        self._here, self._of, self._time = here, of, time
        self._resting: tuple[MediaService, float] | None = None

    async def __call__(self, copies: Copies, asset: LibraryAsset, need: FrameNeed, service: MediaService | None
                       ) -> tuple[Variant, bytes]:
        wanted = PictureWanted(photo=asset, need=need)
        if service is not None and not self._rests(service):
            try:
                async with asyncio.timeout(SERVICE_SECONDS):
                    return _variant(asset, await self._of(service).picture(wanted))
            except (NotDone, TimeoutError) as no:
                reason = no.reason if isinstance(no, NotDone) else "lost"
                log.info("content: the media service did not make a picture: %s", reason)
                if reason == "lost":
                    self._resting = service, self._time() + REST_SECONDS
        try:
            return _variant(asset, await self._here.picture(wanted))
        except NotDone as no:
            log.info("content: this Pi did not make a picture: %s", no.reason)
        return await from_the_preview(copies, asset, need, service)

    def _rests(self, service: MediaService) -> bool:
        return self._resting is not None and self._resting[0] == service and self._time() < self._resting[1]


def _variant(asset: LibraryAsset, made: Picture) -> tuple[Variant, bytes]:
    recipe = f"{PICTURE_RECIPE}, {made.width}x{made.height}"
    return Variant(asset_id=asset.asset_id, recipe_id=hashlib.sha256(recipe.encode()).hexdigest(),
                   sha256=hashlib.sha256(made.jpeg).hexdigest(), size=len(made.jpeg), media_type="image/jpeg",
                   width=made.width, height=made.height), made.jpeg


async def from_the_preview(copies: Copies, asset: LibraryAsset, need: FrameNeed, service: MediaService | None
                           ) -> tuple[Variant, bytes]:
    """`Maker`, from the library's preview copy, which this program can always afford."""
    try:
        with tempfile.TemporaryDirectory(prefix="own-") as folder:
            copy = Path(folder) / "copy"
            await copies.fetch_rendition(asset, plan=("preview",), needs=(), destination=copy)
            return _variant(asset, await asyncio.to_thread(picture_of, copy, need, PREVIEW_PIXELS))
    except MediaError as error:
        if (reason := reason_of(error)) == "library-away":
            raise
        raise CannotMake("gone" if reason == "gone" else "unreadable") from None
    except NotDone:
        raise CannotMake("unreadable") from None


__all__ = ["CannotMake", "Copies", "Maker", "Workshops", "from_the_preview"]
