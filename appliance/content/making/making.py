"""The one way the rest of Content has a file made (decision 0067): `Maker`. `on_this_node` makes it here, from the
library's preview copy; another maker may hand the work to a service."""
from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final, Protocol

from appliance.content.making.picture import own_picture
from central.photo_library.model import LibraryAsset
from contracts.models import Variant
from contracts.node_queue import Why
from media.library_client import FetchedRendition, FetchStep, FrameNeed
from media.models import MediaError

_AWAY: Final = frozenset({"upstream_unavailable", "upstream_timeout", "upstream_permission"})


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
    async def __call__(self, copies: Copies, asset: LibraryAsset) -> tuple[Variant, bytes]:
        """The file the Player shows. CannotMake; MediaError when the library does not answer or refuses."""
        ...


async def on_this_node(copies: Copies, asset: LibraryAsset) -> tuple[Variant, bytes]:
    """`Maker`, from the library's preview copy."""
    try:
        with tempfile.TemporaryDirectory(prefix="own-") as folder:
            copy = Path(folder) / "copy"
            await copies.fetch_rendition(asset, plan=("preview",), needs=(), destination=copy)
            return await asyncio.to_thread(own_picture, asset.asset_id, copy)
    except MediaError as error:
        if error.code in _AWAY:
            raise
        raise CannotMake("gone" if error.code == "asset_changed" else "unreadable") from None


__all__ = ["CannotMake", "Copies", "Maker", "on_this_node"]
