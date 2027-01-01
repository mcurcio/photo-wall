"""The MVP job catalog. `JobRuntime` requires exactly one handler for each type in `CATALOG`.

Test-only job types are defined at test-module scope with a `test.` name prefix; they never enter
`CATALOG`.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final, TypeAlias

from central.actor import Actor
from central.kernel.assets import AssetKind, AssetReady, MediaReady
from central.kernel.jobs import Delivery, Job, QueueName
from central.kernel.types import LibraryAssetId, MediaVariantKey, Sha256

_FETCH_RETRY = (timedelta(seconds=5), timedelta(minutes=1), timedelta(minutes=5))
# A preview tile is picked after every queued boot or environment fetch on the shared FETCH queue
# (procrastinate picks `priority DESC, id ASC`). Pick order only: a tile already running still
# holds a FETCH slot for up to the client's `metadata_seconds`.
_THUMBNAIL_PRIORITY = -50


class FetchOsImage(Job[AssetReady], name="os_image.fetch", asset=AssetKind.OS_IMAGE,
                   delivery=Delivery(queue=QueueName.FETCH, retry=_FETCH_RETRY)):
    tarball_sha256: Sha256  # the base tarball's sha256: the image is a pure function of it


class FetchSealedEnvironment(Job[AssetReady], name="sealed_environment.fetch",
                             asset=AssetKind.SEALED_ENVIRONMENT,
                             delivery=Delivery(queue=QueueName.FETCH, retry=_FETCH_RETRY)):
    sha256: Sha256


class FetchLibraryThumbnail(Job[AssetReady], name="library_thumbnail.fetch",
                            asset=AssetKind.LIBRARY_THUMBNAIL,
                            delivery=Delivery(queue=QueueName.FETCH, retry=_FETCH_RETRY,
                                              priority=_THUMBNAIL_PRIORITY)):
    """One preview tile; its handler's library half is injected by the media worker (R22).

    Below every other FETCH job's priority: a queued OS image or environment fetch is
    always picked first. A running tile still holds a FETCH slot for its attempt (at most
    the client's metadata budget, `ImmichClient.thumbnail`).
    """

    asset_id: LibraryAssetId


class PrepareMedia(Job[MediaReady], name="media_variant.prepare", asset=AssetKind.MEDIA_VARIANT,
                   delivery=Delivery(queue=QueueName.TRANSCODE, retry=_FETCH_RETRY,
                                     lane="conversion")):
    """Make (or re-make) one media variant: its photo revision's copy that holds the recipe's
    need, prepared by the recipe (`media/media_maker.py`, injected by the media worker). Published
    by coordination for a planned photo, and by the Frame media read path on a miss. A video that
    must be converted waits its turn in the conversion lane; everything else runs beside it."""

    key: MediaVariantKey  # `<asset_id>.<recipe_id>` (kernel/types.py `media_variant_key`)


class SyncReleases(Job[None], name="releases.sync",
                   delivery=Delivery(queue=QueueName.FETCH, every=timedelta(minutes=15))):
    pass


class SyncSetupFile(Job[None], name="setup_file.sync",
                    delivery=Delivery(queue=QueueName.FETCH, every=timedelta(minutes=15))):
    """Look for a newer setup file (`central/frame_setup/sync.py`, decision 0066 §6)."""


class Prefetch(Job[None], name="assets.prefetch",
               delivery=Delivery(queue=QueueName.UPKEEP, every=timedelta(minutes=5))):
    pass


class MaintainCache(Job[None], name="assets.maintain_cache",
                    delivery=Delivery(queue=QueueName.UPKEEP, every=timedelta(hours=1))):
    """Remove cached release files nothing wants (`central/assets/maintenance.py`)."""


# The one rescue's cadence (central/infra/queue_ops.py `QueueRescue`, both apps' tasks; it also
# runs when a worker starts): a dead worker's jobs wait at most about this long.
RESCUE_EVERY: Final = timedelta(minutes=5)


class RescueStalledJobs(Job[None], name="queue.rescue_stalled",
                        delivery=Delivery(queue=QueueName.UPKEEP, every=RESCUE_EVERY)):
    pass


class PurgeFinishedJobs(Job[None], name="queue.purge_finished",
                        delivery=Delivery(queue=QueueName.UPKEEP, every=timedelta(hours=1))):
    pass


class RebootPi(Job[None], name="node.reboot", delivery=Delivery(queue=QueueName.UPKEEP),
               queued_by=("device_id",)):
    """Ask one Node to reboot, over its fleet-pipe link (central/fleet/pi_reboot.py `RebootPiHandler`;
    decision 0038), and record the outcome in `events`. `request_id` names the ask (Install: a new
    uuid4; a person's: the console's command id), `by` who asked, `boot` the Node's boot when it was
    asked and `version` the one an Install's new boot must state (each "" for none: a job's field is
    never null). Queued once per Node: a second ask while one is queued is not queued. Never retried:
    a Node with no link now takes its version at its next boot."""

    request_id: str
    device_id: str
    reason: str
    by: Actor
    boot: str
    version: str


class RestartPlayer(Job[None], name="node.player_restart", delivery=Delivery(queue=QueueName.UPKEEP),
                    queued_by=("device_id",)):
    """Ask one Node to restart its Player, over its fleet-pipe link (central/fleet/player_restart.py
    `RestartPlayerHandler`; decision 0038), and record the ask in `events`. `request_id` names the
    request (the console's), `by` who asked, `boot` and `run` what the Player stated when they did (`run` is ""
    for a stopped Player: a job's field is never null). Queued once per Node. Never retried: a person's request is never repeated; a Node
    with no link now is not asked again."""

    request_id: str
    device_id: str
    by: Actor
    boot: str
    run: str


AssetJob: TypeAlias = (FetchOsImage | FetchSealedEnvironment | FetchLibraryThumbnail
                       | PrepareMedia)
CATALOG: Final[tuple[type[Job[Any]], ...]] = (
    FetchOsImage, FetchSealedEnvironment, FetchLibraryThumbnail, PrepareMedia,
    SyncReleases, SyncSetupFile, Prefetch, MaintainCache, RescueStalledJobs, PurgeFinishedJobs, RebootPi,
    RestartPlayer)
