"""The one way the rest of Content has a file made (decision 0067): `Maker`. `Workshops` has it made as sharp as the
Frame, by media work (decision 0068): a service when the Node was given one, else this Pi's own. What neither makes is
made here `from_the_preview`, smaller: a photo that is less sharp is better than none."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final, Protocol

from appliance.content.making.picture import own_picture
from central.photo_library.model import LibraryAsset
from central.photo_library.own_show import MediaService
from central.photo_library.rendition import FrameNeed
from contracts.models import Variant
from contracts.node_queue import Why
from media.library_client import FetchedRendition, FetchStep
from media.models import MediaError
from media.work.model import MediaWork, NotDone, PictureWanted

log = logging.getLogger(__name__)

_AWAY: Final = frozenset({"upstream_unavailable", "upstream_timeout", "upstream_permission"})
_RECIPE: Final = "photo-wall media work: picture, sRGB JPEG 92, 1, {}x{}"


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

    def __init__(self, here: MediaWork, of: Callable[[MediaService], MediaWork]) -> None:
        self._here, self._of = here, of

    async def __call__(self, copies: Copies, asset: LibraryAsset, need: FrameNeed, service: MediaService | None
                       ) -> tuple[Variant, bytes]:
        wanted = PictureWanted(photo=asset, need=need)
        for name, work in ((("the media service", self._of(service)),) if service is not None else ()) + (("this Pi", self._here),):
            try:
                made = await work.picture(wanted)
            except NotDone as reason:
                log.info("content: %s did not make a picture: %s", name, reason.reason)
                continue
            return Variant(asset_id=asset.asset_id, recipe_id=hashlib.sha256(_RECIPE.format(made.width, made.height).encode()).hexdigest(),
                           sha256=hashlib.sha256(made.jpeg).hexdigest(),
                           size=len(made.jpeg), media_type="image/jpeg", width=made.width, height=made.height), made.jpeg
        return await from_the_preview(copies, asset, need, service)


async def from_the_preview(copies: Copies, asset: LibraryAsset, need: FrameNeed, service: MediaService | None
                           ) -> tuple[Variant, bytes]:
    """`Maker`, from the library's preview copy, which this program can always afford."""
    try:
        with tempfile.TemporaryDirectory(prefix="own-") as folder:
            copy = Path(folder) / "copy"
            await copies.fetch_rendition(asset, plan=("preview",), needs=(), destination=copy)
            return await asyncio.to_thread(own_picture, asset.asset_id, copy)
    except MediaError as error:
        if error.code in _AWAY:
            raise
        raise CannotMake("gone" if error.code == "asset_changed" else "unreadable") from None


__all__ = ["CannotMake", "Copies", "Maker", "Workshops", "from_the_preview"]
