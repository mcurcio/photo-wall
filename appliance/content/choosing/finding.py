"""Finding photos for one Frame (decisions 0063 and 0067): a few of the source's at random from Immich, then for each,
whatever leaves it out, asked in order of cost. The library's rules are Central's own (media/pool_check.py,
central/wall_plan/fit.py), not copies.

What it cannot do as Central does: it measures nothing that stands out in a photo besides its faces, so the
fit rule judges the rest as even."""
from __future__ import annotations

import asyncio
import hashlib
import tempfile
from collections.abc import AsyncGenerator, Callable, Collection, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal, Protocol

from central.photo_library.model import (
    InPool,
    LibraryAsset,
    SourceQuery,
    UnexpectedAnswer,
    canonical_uuid,
)
from central.photo_library.own_show import OwnFrame, OwnShowSetup, Scene
from central.wall_plan.fit import judge, shape_fit
from central.wall_plan.key_content import (
    ANALYSIS_VERSION,
    INTEREST_COLUMNS,
    InterestGrid,
    KeyContent,
    interest_rows,
)
from contracts.models import PhotoCrop, Variant
from contracts.photo_crop import CENTRED
from contracts.wire_codec import encode
from media.faces import faces_of
from media.library_client import (
    ExclusionQuery,
    FaceBox,
    FetchedRendition,
    FetchStep,
    FrameNeed,
    LibraryUnavailable,
    SearchItem,
    TakenWindow,
)
from media.models import MediaError
from media.pool_check import entries_of, exclusions_of, window_of

ASKED_AT_ONCE: Final = 24
"""How many photos one ask of Immich answers; most are the wrong shape for a Frame."""
_AWAY: Final = frozenset({"upstream_unavailable", "upstream_timeout", "upstream_permission"})


@dataclass(frozen=True)
class Found:
    """A photo of the library as a Frame can show it: its file, and where it is cropped."""
    show: str
    variant: Variant
    crop: PhotoCrop
    data: bytes


class CannotShow(Exception):
    """A photo that was asked for and cannot be shown: this photo's problem alone."""

    def __init__(self, why: Why) -> None:
        super().__init__(why)
        self.why: Why = why


Why = Literal["gone", "not-a-photo", "unreadable"]
Maker = Callable[[str, Path], tuple[Variant, bytes]]
"""Makes the file a Player shows of an asset id and the library's copy (appliance/content/making); MediaError for a
copy it can make nothing of."""


class PhotoLibrary(Protocol):
    """What a Pi asks of Immich (media/immich.py `ImmichClient`)."""

    async def some_at_random(self, query: SourceQuery, window: TakenWindow, count: int) -> tuple[SearchItem, ...]: ...
    async def excludes(self, exclusion: ExclusionQuery, upstream_id: str) -> bool: ...
    async def revision_now(self, upstream_id: str) -> tuple[SearchItem, str]: ...
    async def faces(self, upstream_id: str) -> tuple[FaceBox, ...]: ...
    async def fetch_rendition(self, asset: LibraryAsset, *, plan: Sequence[FetchStep], needs: Sequence[FrameNeed],
                              destination: Path) -> FetchedRendition: ...
    async def close(self) -> None: ...


def shape_of(setup: OwnShowSetup, frame: OwnFrame) -> str:
    """The digest of everything a photo is cropped by on this Frame."""
    asked = {"fit": setup.fit.model_dump(mode="json"), "crop_limit": setup.crop_limit,
             "target": frame.target.model_dump(mode="json")}
    return hashlib.sha256(encode(asked, 1 << 20, "shape")).hexdigest()


def choice_of(setup: OwnShowSetup, scene: Scene, frame: OwnFrame) -> str:
    """The digest of everything a photo is picked by for this Scene on this Frame, but the Never show list, which
    applies at once."""
    asked = {"query": scene.query.canonical(), "bound_user": setup.library.bound_user, "shape": shape_of(setup, frame)}
    return hashlib.sha256(encode(asked, 1 << 20, "choice")).hexdigest()


def _stills(query: SourceQuery) -> SourceQuery | None:
    """The source's still photos; None when it asks for videos alone."""
    kinds = tuple(kind for kind in query.media_types if kind != "video")
    return query.model_copy(update={"media_types": kinds}) if kinds else None


async def find(library: PhotoLibrary, setup: OwnShowSetup, scene: Scene, frame: OwnFrame, make: Maker, *, now: float,
               have: Collection[str]) -> AsyncGenerator[Found, None]:
    """One ask's photos for the Scene on the Frame, as they are fetched; none of `have` (upstream ids), which the
    caller may add to between two. LibraryUnavailable when Immich does not answer or refuses, and
    ChosenItemGone when it has lost what the source names."""
    query = _stills(scene.query)
    if query is None:
        return
    never = set(setup.never)
    for item in await library.some_at_random(query, window_of(query, now, setup.zone), ASKED_AT_ONCE):
        if item.upstream_id in have or item.upstream_id in never or not _right_shape(item, frame, setup):
            continue
        asset = await _playable(library, setup, query, item.upstream_id)
        if asset is None:
            continue
        crop = await _crop(library, setup, asset, frame)
        if crop is None:
            continue
        try:
            yield await _made(library, asset, crop, make)
        except CannotShow:
            continue


async def fetch(library: PhotoLibrary, setup: OwnShowSetup, frame: OwnFrame, show: str, make: Maker) -> Found:
    """The photo someone asked for, whatever the Scene's source and rules say of it: one that does not fit the
    Frame is cropped at its middle. CannotShow; LibraryUnavailable as `find`."""
    anything = SourceQuery(connection_ref=setup.library.connection_ref, partners=True)
    try:
        item, revision = await library.revision_now(canonical_uuid(show))
    except ValueError:
        raise CannotShow("gone") from None
    except LibraryUnavailable as error:
        if isinstance(error.problem, UnexpectedAnswer) and error.problem.detail != "forbidden":
            raise CannotShow("gone") from None
        raise
    if item.kind != "image":
        raise CannotShow("not-a-photo")
    entry = _entry(setup, anything, item.model_copy(update={"stack_primary": None}), revision)
    if entry is None:
        raise CannotShow("unreadable")
    return await _made(library, entry, await _crop(library, setup, entry, frame) or CENTRED, make)


async def _crop(library: PhotoLibrary, setup: OwnShowSetup, asset: LibraryAsset, frame: OwnFrame) -> PhotoCrop | None:
    """Where the wall's own fit rule crops it on the Frame; None when it does not fit."""
    rows = interest_rows(asset.width, asset.height)
    key = KeyContent(analysis_version=ANALYSIS_VERSION, faces=faces_of(await library.faces(asset.upstream_id)),
                     interest=InterestGrid.uniform(INTEREST_COLUMNS, rows), spread=0)
    verdict = judge("image", asset.width, asset.height, key, frame.target, setup.crop_limit, setup.fit)
    return verdict.crop if verdict.fits else None


async def _made(library: PhotoLibrary, asset: LibraryAsset, crop: PhotoCrop, make: Maker) -> Found:
    try:
        with tempfile.TemporaryDirectory(prefix="own-") as folder:
            copy = Path(folder) / "copy"
            await library.fetch_rendition(asset, plan=("preview",), needs=(), destination=copy)
            variant, data = await asyncio.to_thread(make, asset.asset_id, copy)
    except MediaError as error:
        if error.code in _AWAY:
            raise
        raise CannotShow("gone" if error.code == "asset_changed" else "unreadable") from None
    return Found(show=asset.upstream_id, variant=variant, crop=crop, data=data)


def _right_shape(item: SearchItem, frame: OwnFrame, setup: OwnShowSetup) -> bool:
    return (item.width is not None and item.height is not None and item.kind == "image" and shape_fit(
        "image", item.width, item.height, frame.target, setup.crop_limit, setup.fit, size_known=True) is None)


async def _playable(library: PhotoLibrary, setup: OwnShowSetup, query: SourceQuery, upstream_id: str
                    ) -> LibraryAsset | None:
    """The photo as it is now, or None when the source's rules leave it out: a stacked copy, a partner's, one
    not read yet, or one an exclusion names."""
    try:
        item, revision = await library.revision_now(upstream_id)
    except LibraryUnavailable as error:
        if isinstance(error.problem, UnexpectedAnswer) and error.problem.detail != "forbidden":
            return None                  # this photo's answer alone: gone since, or malformed
        raise
    asset = _entry(setup, query, item, revision)
    if asset is None:
        return None
    for exclusion in exclusions_of(query):
        if await library.excludes(exclusion, upstream_id):
            return None
    return asset


def _entry(setup: OwnShowSetup, query: SourceQuery, item: SearchItem, revision: str) -> LibraryAsset | None:
    entries, _ = entries_of((item,), query=query, bound_user=setup.library.bound_user,
                            connection_ref=setup.library.connection_ref, known={},
                            fingerprints={item.upstream_id: revision.partition("-")[2]})
    return entries[0].asset if entries and isinstance(entries[0], InPool) else None
