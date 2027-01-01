"""Finding photos and videos for one Frame (decisions 0063, 0067 and 0070): a few of the source's at random from Immich, then for each,
whatever leaves it out, asked in order of cost. The library's rules are Central's own (media/pool_check.py,
central/wall_plan/fit.py), not copies.

What it cannot do as Central does: it measures nothing that stands out in a photo besides its faces, so the
fit rule judges the rest as even."""
from __future__ import annotations

import hashlib
from collections.abc import AsyncGenerator, Collection
from dataclasses import dataclass
from typing import Final, Protocol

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
from contracts.models import PhotoCrop
from contracts.node_queue import Why
from contracts.photo_crop import CENTRED
from contracts.wire_codec import encode
from media.faces import faces_of
from media.library_client import (
    ExclusionQuery,
    FaceBox,
    LibraryUnavailable,
    SearchItem,
    TakenWindow,
)
from media.pool_check import entries_of, exclusions_of, window_of

ASKED_AT_ONCE: Final = 24
"""How many photos one ask of Immich answers; most are the wrong shape for a Frame."""


@dataclass(frozen=True)
class Chosen:
    """A photo of the library for a Frame, and where it is cropped there."""
    asset: LibraryAsset
    crop: PhotoCrop

    @property
    def show(self) -> str:
        return self.asset.upstream_id


class CannotShow(Exception):
    """A photo that was asked for and cannot be shown: this photo's problem alone."""

    def __init__(self, why: Why) -> None:
        super().__init__(why)
        self.why: Why = why


class PhotoLibrary(Protocol):
    """What a Pi asks of Immich (media/immich.py `ImmichClient`)."""

    async def some_at_random(self, query: SourceQuery, window: TakenWindow, count: int) -> tuple[SearchItem, ...]: ...
    async def excludes(self, exclusion: ExclusionQuery, upstream_id: str) -> bool: ...
    async def revision_now(self, upstream_id: str) -> tuple[SearchItem, str]: ...
    async def faces(self, upstream_id: str) -> tuple[FaceBox, ...]: ...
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


def _without_videos(query: SourceQuery) -> SourceQuery | None:
    """The source's still photos; None when it asks for videos alone."""
    kinds = tuple(kind for kind in query.media_types if kind != "video")
    return query.model_copy(update={"media_types": kinds}) if kinds else None


def videos_alone(query: SourceQuery) -> bool:
    return _without_videos(query) is None


async def find(library: PhotoLibrary, setup: OwnShowSetup, scene: Scene, frame: OwnFrame, *, now: float,
               have: Collection[str], videos: bool = False) -> AsyncGenerator[Chosen, None]:
    """One ask's photos for the Scene on the Frame, and its `videos` where they can be had, as they are judged; none of `have` (upstream ids), which the
    caller may add to between two. LibraryUnavailable when Immich does not answer or refuses, and
    ChosenItemGone when it has lost what the source names."""
    query = scene.query if videos else _without_videos(scene.query)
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
        yield Chosen(asset=asset, crop=crop)


async def choose_asked(library: PhotoLibrary, setup: OwnShowSetup, frame: OwnFrame, show: str, *,
                       videos: bool = False) -> Chosen:
    """The photo someone asked for, whatever the Scene's source and rules say of it: one that does not fit the
    Frame is cropped at its middle. `videos` as `find`. CannotShow; LibraryUnavailable as `find`."""
    anything = SourceQuery(connection_ref=setup.library.connection_ref, partners=True)
    try:
        item, revision = await library.revision_now(canonical_uuid(show))
    except ValueError:
        raise CannotShow("gone") from None
    except LibraryUnavailable as error:
        if isinstance(error.problem, UnexpectedAnswer) and error.problem.detail != "forbidden":
            raise CannotShow("gone") from None
        raise
    if item.kind == "video" and not videos:
        raise CannotShow("needs-a-media-service")
    if item.kind is None:
        raise CannotShow("not-a-photo")
    entry = _entry(setup, anything, item.model_copy(update={"stack_primary": None}), revision)
    if entry is None:
        raise CannotShow("unreadable")
    return Chosen(asset=entry, crop=await _crop(library, setup, entry, frame) or CENTRED)


async def _crop(library: PhotoLibrary, setup: OwnShowSetup, asset: LibraryAsset, frame: OwnFrame) -> PhotoCrop | None:
    """Where the wall's own fit rule crops it on the Frame; None when it does not fit."""
    if asset.kind == "video":
        whole = judge("video", asset.width, asset.height, None, frame.target, setup.crop_limit, setup.fit)
        return whole.crop if whole.fits else None
    rows = interest_rows(asset.width, asset.height)
    key = KeyContent(analysis_version=ANALYSIS_VERSION, faces=faces_of(await library.faces(asset.upstream_id)),
                     interest=InterestGrid.uniform(INTEREST_COLUMNS, rows), spread=0)
    verdict = judge("image", asset.width, asset.height, key, frame.target, setup.crop_limit, setup.fit)
    return verdict.crop if verdict.fits else None


def _right_shape(item: SearchItem, frame: OwnFrame, setup: OwnShowSetup) -> bool:
    return (item.width is not None and item.height is not None and item.kind is not None and shape_fit(
        item.kind, item.width, item.height, frame.target, setup.crop_limit, setup.fit, size_known=True) is None)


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
