"""`MediaMaker`: the `PrepareMedia` handler (follow-up to 5a, slice T). It makes, or re-makes, one
media variant from its name alone (`<asset_id>.<recipe_id>`): the photo revision and the recipe
and need that name stands for (`MediaRepository.variant_inputs`), the smallest of the library's
copies that holds the need (`fetch_plan`), encoded by the recipe (`Preparer`), and placed at
`media/blobs/<sha256>` without ever overwriting a path (`CacheStore.install_by_digest`). It
returns the facts; the job runtime writes them onto the variant's record with the outcome, so a
re-make's facts replace the record's (`AssetKind.MEDIA_VARIANT.keyed_by_content` is False).

A variant whose file is on disk and whole is not made again. One whose only reference is the
legacy owner (migration 087) has no recipe to make it from: it is served while its file lasts and
otherwise answers `legacy_variant`. Nothing is upscaled (`Preparer._size`).

A video that must be converted (`ConversionNeeded`) takes its turn in the conversion lane
(`RunAlone`, then `handle_alone`), so one is converted at a time while photos and videos that fit
the Pi are made beside it. Its original is fetched again there: nothing is held while it waits.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Final, Protocol

from central.assets.frame_media import LEGACY_OWNER
from central.assets.store import CacheStore
from central.kernel.assets import Asset, MediaReady
from central.kernel.handling import RunAlone, TerminalFailure, TransientFailure
from central.kernel.job_types import PrepareMedia
from central.kernel.jobs import asset_key
from central.kernel.ports import AssetRecords
from central.kernel.publishing import ASSET_NOT_RECORDED
from central.kernel.transactions import Transactions
from central.kernel.types import split_media_variant_key
from central.media_repository import VariantInputs
from central.photo_library.model import ConnectionSecret, LibraryAsset
from central.photo_library.ports import LibraryWorkerStore
from media.library_client import FetchedRendition, LibraryClient, LibraryUnavailable, fetch_plan
from media.models import MediaError
from media.prepare import ConversionNeeded, PreparationRecipe, PreparedMedia

logger = logging.getLogger(__name__)

LEGACY_VARIANT: Final = "legacy_variant"
VARIANT_INPUTS_UNKNOWN: Final = "variant_inputs_unknown"
# Failures no retry can mend: the photo itself (its type, its colour, its size) or what Photo
# Wall made of it. Any other failure is retried by the job's delivery.
PERMANENT: Final = frozenset({
    "asset_integrity", "asset_oversize", "unsupported_media", "unsupported_color",
    "metadata_invalid", "item_over_limits", "metadata_mismatch", "preparation_limit",
    "preparation_invalid",
})


class PreparationClient(Protocol):
    async def prepare_rendition(self, asset: LibraryAsset, rendition: FetchedRendition,
                                destination: Path, *,
                                recipe: PreparationRecipe | None = None,
                                may_convert: bool = True) -> PreparedMedia: ...


async def _blocking(function, *args):
    return await asyncio.to_thread(function, *args)


class MediaMaker:
    """Implements `LaneHandler[PrepareMedia, MediaReady]`."""

    def __init__(self, *, store: CacheStore, records: AssetRecords, transactions: Transactions,
                 inputs: Callable[[str], VariantInputs | None], library: LibraryWorkerStore,
                 client: Callable[[ConnectionSecret], Awaitable[LibraryClient]],
                 preparer: PreparationClient, job_seconds: float = 330) -> None:
        self._store = store
        self._records = records
        self._transactions = transactions
        self._inputs = inputs  # blocking
        self._library = library
        self._client = client
        self._preparer = preparer
        self._job_seconds = job_seconds

    async def handle(self, job: PrepareMedia) -> MediaReady:
        """The copy, unless its video must be converted: then RunAlone."""
        return await self._handle(job, alone=False)

    async def handle_alone(self, job: PrepareMedia) -> MediaReady:
        """The copy, converting its video if need be: for as long as that makes progress."""
        return await self._handle(job, alone=True)

    async def _handle(self, job: PrepareMedia, *, alone: bool) -> MediaReady:
        key = asset_key(job)
        asset = await _blocking(self._get, job)
        if asset is None:
            # Transient: the record is catalog state a later plan re-creates (PB7).
            raise TransientFailure(ASSET_NOT_RECORDED)
        produced = asset.produced
        if (isinstance(produced, MediaReady)
                and await _blocking(self._store.verified, key, produced)):
            return produced
        if all(reference.owner == LEGACY_OWNER for reference in asset.references):
            raise TerminalFailure(LEGACY_VARIANT)
        inputs = await _blocking(self._inputs, job.key)
        if inputs is None:
            raise TerminalFailure(VARIANT_INPUTS_UNKNOWN)
        try:
            # Alone, each step bounds itself: the fetch by its own limit, the rest by `Preparer`.
            async with asyncio.timeout(None if alone else self._job_seconds):
                return await self._make(job, inputs, may_convert=alone)
        except ConversionNeeded as needed:
            logger.info("%s must be converted: %s", job.key, needed)
            raise RunAlone from None
        except TimeoutError:
            raise TransientFailure("worker_timeout") from None
        except LibraryUnavailable as error:
            raise TransientFailure(error.problem.kind) from None
        except MediaError as error:
            if error.code in PERMANENT or error.status == "incompatible":
                raise TerminalFailure(error.code) from None
            raise TransientFailure(error.code) from None

    async def _make(self, job: PrepareMedia, inputs: VariantInputs, *,
                    may_convert: bool) -> MediaReady:
        key = asset_key(job)
        photo = inputs.asset
        asset_id, _ = split_media_variant_key(job.key)
        secret = await _blocking(self._library.connection_secret, photo.connection_ref)
        if secret is None:
            raise MediaError("connection_unknown")
        client = await self._client(secret)
        needs = (inputs.need,)
        known = await _blocking(self._library.copy_sizes, asset_id)
        plan = fetch_plan(photo, needs, known, inputs.full_size_copies)
        variant = await _blocking(self._store.temp_path, key)
        original = variant.with_name(variant.name + ".original")
        try:
            fetched = await client.fetch_rendition(photo, plan=plan, needs=needs,
                                                   destination=original)
            await _blocking(self._library.record_copies, asset_id,
                            fetched.measured)
            if fetched.path.absolute() != original.absolute():
                raise MediaError("asset_integrity")
            prepared = await self._preparer.prepare_rendition(photo, fetched, variant,
                                                              recipe=inputs.recipe,
                                                              may_convert=may_convert)
            if prepared.original_sha256 != fetched.sha256:
                raise MediaError("asset_integrity")
            facts = await _blocking(self._store.measure, variant)
            ready = prepared.ready
            if (facts.sha256, facts.size) != (ready.sha256, ready.size):
                raise MediaError("asset_integrity")
            await _blocking(self._store.install_by_digest, variant, key, ready)
            if ready.converted_because is not None:
                logger.info("%s %s", job.key, "converted: " + ",".join(ready.converted_because)
                            if ready.converted_because else "repackaged")
            return ready
        finally:
            self._store.discard(variant)
            self._store.discard(original)

    def _get(self, job: PrepareMedia) -> Asset | None:
        with self._transactions.begin() as tx:
            return self._records.get(tx, asset_key(job))
