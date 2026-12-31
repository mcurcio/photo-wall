"""Finding photos for one Frame (decision 0063): a few of the source's at random from Immich, then for each,
whatever leaves it out, asked in order of cost. The library's rules are Central's own (media/pool_check.py,
central/wall_plan/fit.py), not copies.

What it cannot do as Central does: it measures nothing that stands out in a photo besides its faces, so the
fit rule judges the rest as even."""
from __future__ import annotations

import asyncio
import tempfile
from collections.abc import AsyncGenerator, Collection, Sequence
from pathlib import Path
from typing import Final, Protocol

from appliance.content.picture import own_picture
from appliance.content.queues import HeldPhoto, choice_of
from central.photo_library.model import InPool, LibraryAsset, SourceQuery, UnexpectedAnswer
from central.photo_library.own_show import OwnFrame, OwnShowSetup
from central.wall_plan.fit import judge, shape_fit
from central.wall_plan.key_content import (
    ANALYSIS_VERSION,
    INTEREST_COLUMNS,
    InterestGrid,
    KeyContent,
    interest_rows,
)
from contracts.own_show import OwnPhoto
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


class PhotoLibrary(Protocol):
    """What a Pi asks of Immich (media/immich.py `ImmichClient`)."""

    async def some_at_random(self, query: SourceQuery, window: TakenWindow, count: int) -> tuple[SearchItem, ...]: ...
    async def excludes(self, exclusion: ExclusionQuery, upstream_id: str) -> bool: ...
    async def revision_now(self, upstream_id: str) -> tuple[SearchItem, str]: ...
    async def faces(self, upstream_id: str) -> tuple[FaceBox, ...]: ...
    async def fetch_rendition(self, asset: LibraryAsset, *, plan: Sequence[FetchStep], needs: Sequence[FrameNeed],
                              destination: Path) -> FetchedRendition: ...
    async def close(self) -> None: ...


def _stills(query: SourceQuery) -> SourceQuery | None:
    """The source's still photos; None when it asks for videos alone."""
    kinds = tuple(kind for kind in query.media_types if kind != "video")
    return query.model_copy(update={"media_types": kinds}) if kinds else None


async def find(library: PhotoLibrary, setup: OwnShowSetup, frame: OwnFrame, *, now: float,
               have: Collection[str]) -> AsyncGenerator[tuple[HeldPhoto, bytes], None]:
    """One ask's photos for the Frame, each with its JPEG, as they are fetched; none of `have` (upstream ids),
    which the caller may add to between two. LibraryUnavailable when Immich does not answer or refuses, and
    ChosenItemGone when it has lost what the source names."""
    query = _stills(setup.query)
    if query is None:
        return
    never = set(setup.never)
    for item in await library.some_at_random(query, window_of(query, now, setup.zone), ASKED_AT_ONCE):
        if item.upstream_id in have or item.upstream_id in never or not _right_shape(item, frame, setup):
            continue
        asset = await _playable(library, setup, query, item.upstream_id)
        if asset is None:
            continue
        rows = interest_rows(asset.width, asset.height)
        key = KeyContent(analysis_version=ANALYSIS_VERSION, faces=faces_of(await library.faces(asset.upstream_id)),
                         interest=InterestGrid.uniform(INTEREST_COLUMNS, rows), spread=0)
        verdict = judge("image", asset.width, asset.height, key, frame.target, setup.crop_limit, setup.fit)
        if not verdict.fits:
            continue
        try:
            with tempfile.TemporaryDirectory(prefix="own-") as folder:
                copy = Path(folder) / "copy"
                await library.fetch_rendition(asset, plan=("preview",), needs=(), destination=copy)
                variant, data = await asyncio.to_thread(own_picture, asset.asset_id, copy)
        except MediaError as error:
            if error.code in _AWAY:
                raise
            continue                     # this photo's problem alone
        yield HeldPhoto(upstream_id=asset.upstream_id, choice=choice_of(setup, frame),
                        photo=OwnPhoto(variant=variant, crop=verdict.crop)), data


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
    entries, _ = entries_of((item,), query=query, bound_user=setup.library.bound_user,
                            connection_ref=setup.library.connection_ref, known={},
                            fingerprints={upstream_id: revision.partition("-")[2]})
    if not entries or not isinstance(entries[0], InPool):
        return None
    for exclusion in exclusions_of(query):
        if await library.excludes(exclusion, upstream_id):
            return None
    return entries[0].asset
