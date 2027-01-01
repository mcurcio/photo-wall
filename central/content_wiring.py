"""The one composition helper for OS images and Player `.deb`s (design §10.5), shared by both roots.

`create_app` (the Central process) calls `build_content_services`: the catalog, the read-through
reader, the library thumbnails' resolver and their own reader, the pod probe and the process's one
`OutcomeFeed`. It binds no handlers. Worker boot (`media/worker.py`) calls `build_job_runtime`:
every CATALOG handler behind one `JobRuntime`, the one worker kind, with the library thumbnail
origin INJECTED (Central imports no library client); and `build_library_thumbnails` for its
prefetch. The worker's publisher has no feed, because a worker never waits on a handle.

Both build their adapters over the same `Database`, so the two roots cannot drift in how a port is
satisfied. Nothing here opens a connection; the returned objects connect when used.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Final

from central.assets.frame_media import FrameMedia
from central.assets.handlers import (
    FetchLibraryThumbnailHandler,
    FetchOsImageHandler,
    FetchSealedEnvironmentHandler,
    PrefetchHandler,
)
from central.assets.layout import CacheLayout
from central.assets.library import LibraryThumbnails
from central.assets.maintenance import MaintainCacheHandler
from central.assets.production import AssetProduction
from central.assets.reader import AssetReader, WaiterSlots
from central.assets.store import CacheStore
from central.content_catalog.catalog import ReleaseCatalog
from central.content_catalog.sync import SyncReleasesHandler
from central.db import Database
from central.execution_repository import PostgresExecutionRepository
from central.fleet.pi_reboot import PiReboot, RebootPiHandler
from central.fleet.player_restart import PlayerRestarter, RestartPlayerHandler
from central.frame_setup.setup_file import built_in
from central.frame_setup.sync import SyncSetupFileHandler
from central.health.probe import PodProbe
from central.infra.asset_records import PgAssetRecords
from central.infra.catalog_records import PgReleaseRecords
from central.infra.frame_media_grants import PgFrameMediaGrants
from central.infra.node_releases import PgNodeReleaseRecords
from central.infra.outcome_feed import OutcomeFeed
from central.infra.outcomes import JobOutcomes
from central.infra.publisher import ProcrastinatePublisher
from central.infra.queue_ops import (
    FinishedJobs,
    PurgeFinishedJobsHandler,
    QueueRescue,
    RescueStalledJobsHandler,
)
from central.infra.runtime import JobRuntime
from central.infra.setup_file_store import PgSetupFiles
from central.infra.stored_assets import DiskStoredAssets
from central.infra.transactions import PgTransactions
from central.installation_repository import PostgresInstallationRepository
from central.kernel.assets import MediaReady
from central.kernel.handling import Handler
from central.kernel.job_types import PrepareMedia
from central.kernel.ports import AssetReadiness, ThumbnailOrigin
from central.kernel.publishing import Publisher
from central.origins.github import GitHubReleaseOrigin
from contracts.time import Clock

WAITER_SLOTS: Final = 32  # §2: the per-pod waiter cap for OS images and `.deb`s
# Console DDD §40: cold preview tiles hold at most four HTTP waiters for two seconds, in slots of
# their own, so 24 tiles never take the waiter slots of the console's reads or a Player's base
# fetch. These slots bound HTTP waiters, not queue occupancy: on the shared FETCH queue a tile's
# job sits below every boot or package fetch by priority (`FetchLibraryThumbnail`), and a running
# tile holds a FETCH slot for at most its client's metadata budget.
THUMBNAIL_WAITER_SLOTS: Final = 4
THUMBNAIL_WAIT: Final = timedelta(seconds=2)
# Frame media (follow-up to 5a): a Player's miss waits for its re-make in one of 8 slots of its
# own, up to the read-through bound (`contracts.read_through`), as the media gateway bounded its
# transfers to 8.
FRAME_MEDIA_WAITER_SLOTS: Final = 8
# The one Central worker's jobs at once, over every queue (decision 0034, S3a): the sum of the
# two per queue (FETCH, UPKEEP, TRANSCODE) it replaced. A burst on one queue can take every slot.
WORKER_CONCURRENCY: Final = 6


@dataclass(frozen=True, slots=True)
class ContentServices:
    """What the Central process needs to serve and operate content."""

    catalog: ReleaseCatalog
    reader: AssetReader
    probe: PodProbe
    feed: OutcomeFeed | None  # started and stopped by the app's lifespan
    thumbnails: LibraryThumbnails | None = None
    thumbnail_reader: AssetReader | None = None  # its own slots and short wait (§40)
    publisher: Publisher | None = None  # jobs published inside another writer's transaction
    readiness: AssetReadiness | None = None  # the one "is it in the cache now" (release read)
    frame_media: FrameMedia | None = None  # which Player may read which media variant
    frame_media_reader: AssetReader | None = None  # its own slots (`FRAME_MEDIA_WAITER_SLOTS`)


@dataclass(frozen=True, slots=True)
class _Core:
    transactions: PgTransactions
    assets: PgAssetRecords
    outcomes: JobOutcomes
    publisher: ProcrastinatePublisher
    catalog: ReleaseCatalog
    store: CacheStore
    stored: DiskStoredAssets
    feed: OutcomeFeed | None


def _core(db: Database, clock: Clock, *, cache_root: Path, feed_wanted: bool) -> _Core:
    transactions = PgTransactions(db)
    assets = PgAssetRecords(clock)
    outcomes = JobOutcomes()
    feed = (OutcomeFeed(db.dsn, transactions=transactions, outcomes=outcomes)
            if feed_wanted else None)
    publisher = ProcrastinatePublisher(db.dsn, transactions=transactions, outcomes=outcomes,
                                       assets=assets, clock=clock, feed=feed)
    store = CacheStore(CacheLayout(cache_root))
    stored = DiskStoredAssets(records=assets, store=store)
    catalog = ReleaseCatalog(releases=PgReleaseRecords(), transactions=transactions,
                             publisher=publisher, clock=clock)
    return _Core(transactions, assets, outcomes, publisher, catalog, store, stored, feed)


def _thumbnails(core: _Core, servable: Callable[[str], bool]) -> LibraryThumbnails:
    return LibraryThumbnails(servable=servable, records=core.assets,
                             transactions=core.transactions, publisher=core.publisher)


def _nothing_servable(_asset_id: str) -> bool:
    return False


def build_content_services(db: Database, clock: Clock, *, cache_root: Path,
                           servable_thumbnail: Callable[[str], bool] = _nothing_servable,
                           ) -> ContentServices:
    """The Central process's content services; the caller starts and stops `feed`.

    `servable_thumbnail` reads current data (`PgPhotoLibrary.pool_thumbnail`); without it
    no thumbnail is servable, so the route answers 404 and queues nothing.
    """
    core = _core(db, clock, cache_root=cache_root, feed_wanted=True)
    reader = AssetReader(store=core.store, records=core.assets, transactions=core.transactions,
                         publisher=core.publisher, slots=WaiterSlots(WAITER_SLOTS), clock=clock)
    thumbnail_reader = AssetReader(
        store=core.store, records=core.assets, transactions=core.transactions,
        publisher=core.publisher, slots=WaiterSlots(THUMBNAIL_WAITER_SLOTS), clock=clock,
        wait_timeout=THUMBNAIL_WAIT)
    frame_media = FrameMedia(
        transactions=core.transactions, records=core.assets, clock=clock,
        grants=PgFrameMediaGrants(installation=PostgresInstallationRepository(clock),
                                  execution=PostgresExecutionRepository()))
    frame_media_reader = AssetReader(
        store=core.store, records=core.assets, transactions=core.transactions,
        publisher=core.publisher, slots=WaiterSlots(FRAME_MEDIA_WAITER_SLOTS), clock=clock)
    return ContentServices(catalog=core.catalog, reader=reader, probe=PodProbe(db.healthy),
                           feed=core.feed, thumbnails=_thumbnails(core, servable_thumbnail),
                           thumbnail_reader=thumbnail_reader, publisher=core.publisher,
                           readiness=core.stored, frame_media=frame_media,
                           frame_media_reader=frame_media_reader)


def build_library_thumbnails(db: Database, clock: Clock, *, cache_root: Path) -> LibraryThumbnails:
    """The worker's thumbnail prefetch: a publisher with no feed (it never waits), resolving
    nothing (the worker serves no route)."""
    return _thumbnails(_core(db, clock, cache_root=cache_root, feed_wanted=False),
                       _nothing_servable)


def build_release_services(db: Database, clock: Clock, *, cache_root: Path) -> tuple[AssetReadiness, Publisher]:
    """The worker's release readiness and publisher for each Pi's version (central/infra/player_versions.py):
    the one readiness check and a publisher with no feed (it never waits)."""
    core = _core(db, clock, cache_root=cache_root, feed_wanted=False)
    return core.stored, core.publisher


def build_job_runtime(db: Database, clock: Clock, *, cache_root: Path,
                      env: Mapping[str, str], thumbnails: ThumbnailOrigin,
                      media_maker: Handler[PrepareMedia, MediaReady], reboot: PiReboot,
                      player_restart: PlayerRestarter) -> JobRuntime:
    """Every CATALOG handler behind one `JobRuntime`; its boot checks run here.

    `thumbnails` is the media worker's library origin (R22): the thumbnail handler is Central's,
    its library half is injected, so Central imports no library client. `media_maker` is the
    media worker's `PrepareMedia` handler (media/media_maker.py), injected for the same reason.
    `reboot` asks a Node to reboot (`RebootPi`): the worker's Node bus links
    (`NodeBus.pi_reboot()`), or `NoHubReboot` with no hub deployed. `player_restart` asks a Node
    to restart its Player (`RestartPlayer`) over the same links (`NodeBus.player_restart()`, or
    `NoHubPlayerRestart`).

    The runtime owns the queue-ops pool (`QueueRescue`, opened on first use) and closes it when
    `run()` ends, so no caller has a pool to remember; the rescue also runs at its start.
    """
    core = _core(db, clock, cache_root=cache_root, feed_wanted=False)
    origin = GitHubReleaseOrigin.from_env(env)
    production = AssetProduction(store=core.store, records=core.assets,
                                 transactions=core.transactions)
    rescue = QueueRescue(db.dsn)
    handlers = (
        SyncReleasesHandler(origin=origin, releases=PgReleaseRecords(),
                            transactions=core.transactions, publisher=core.publisher,
                            clock=clock, node_releases=PgNodeReleaseRecords(clock)),
        SyncSetupFileHandler(files=origin, found=PgSetupFiles(built_in()), transactions=core.transactions, clock=clock),
        FetchOsImageHandler(production=production, origin=origin, store=core.store),
        FetchSealedEnvironmentHandler(production=production, origin=origin),
        FetchLibraryThumbnailHandler(production=production, origin=thumbnails),
        media_maker,
        PrefetchHandler(catalog=core.catalog, readiness=core.stored,
                        transactions=core.transactions, publisher=core.publisher),
        MaintainCacheHandler(catalog=core.catalog, records=core.assets, store=core.store,
                             transactions=core.transactions),
        RescueStalledJobsHandler(rescue),
        PurgeFinishedJobsHandler(FinishedJobs(db.transaction), transactions=core.transactions,
                                 outcomes=core.outcomes, clock=clock),
        RebootPiHandler(reboot, core.transactions),
        RestartPlayerHandler(player_restart, core.transactions),
    )
    return JobRuntime(db.dsn, handlers, WORKER_CONCURRENCY, transactions=core.transactions,
                      assets=core.assets, clock=clock, owned=(rescue,),
                      on_start=(rescue.rescue_at_start,))
