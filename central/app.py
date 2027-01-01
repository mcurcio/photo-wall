"""Central operator and enrollment HTTP adapter. Domain authority lives in Registry."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import mimetypes
import os
from collections.abc import Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Final

from fastapi import Depends, FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import Field, model_validator

from central import cache_layout
from central.actor import Actor
from central.assets.frame_media import FrameMediaRefused
from central.assets.reader import Unavailable
from central.calibration_target_routes import mount_calibration_target_routes
from central.central_errors_routes import mount_central_error_routes
from central.content_routes import (
    error_response,
    mount_content_routes,
    stream_frame_media,
    until_disconnect,
)
from central.content_wiring import ContentServices, build_content_services
from central.coordination import CoordinationLimits, Coordinator
from central.db import Database, DatabaseTransactionClock, ProcessTransactionClock, TransactionClock
from central.display_routes import mount_display_routes, mount_picture_routes
from central.display_setup_routes import mount_display_setup_routes
from central.fleet.leaf_bridge import mount_bus_bridges
from central.fleet.node_boot import NodeBootConfig
from central.fleet.node_names import node_names_now
from central.fleet.node_routes import mount_node_routes
from central.fleet.node_watches import NodeWatches
from central.frame_lighting.paper_profiles import LUT_RECIPE_ID
from central.frame_setup.setup_file import built_in
from central.frame_setup_routes import mount_frame_setup_routes
from central.home_assistant_routes import mount_home_assistant_routes
from central.home_routes import mount_home_routes
from central.house_routes import mount_house_routes
from central.infra.central_errors_store import PgCentralErrors
from central.infra.commit_wakes import CommitWakes
from central.infra.daylight_model import DAYLIGHT_SOURCE, DaylightModel, is_frame_address
from central.infra.display_setup_ports import DisplaySetupRunner
from central.infra.display_setup_store import PgDisplaySetup
from central.infra.display_store import (
    PgDisplayCommands,
    PgDisplayQueries,
    PgPictureSessions,
    frame_outputs_in,
)
from central.infra.equipment_wakes import EQUIPMENT_CHANNEL
from central.infra.fit_analysis_store import PgFitAnalysisReader
from central.infra.fit_settings_store import PgFitSettings
from central.infra.frame_lighting_store import PgFrameLighting, PgHouseLock
from central.infra.frame_setup_store import PgFrameSetup
from central.infra.frame_status_store import PgFrameStatus
from central.infra.home_assistant import references as home_assistant_references
from central.infra.home_assistant.advice import HomeAssistantAdvice
from central.infra.home_assistant.settings import PgHomeAssistantSettings
from central.infra.home_wakes import HOME_CHANNEL, PresentingWakes
from central.infra.house_store import PgHouse, seed_house
from central.infra.light_sensor_judge import PI_SOURCE, PiMeterAdvice, is_node
from central.infra.message_sender import HttpMessageSender
from central.infra.metrics import METRICS_PORT_ENV, CentralCollector, metrics_port, serve_metrics
from central.infra.node_link_latest import read_from as read_node_states_from
from central.infra.node_queue_store import PgQueueFacts
from central.infra.node_reach_store import PgPictureReach, PgPowerReach
from central.infra.node_record_retention import NodeRecordRetention
from central.infra.node_state_mirror import NodeStateMirror
from central.infra.node_statement_wakes import NODE_STATEMENTS_CHANNEL, StatementWakes
from central.infra.oidc_provider import OidcProvider
from central.infra.operator_session_store import PgOperators, PgOperatorSessions, SessionRetention
from central.infra.own_show_store import PgOwnShows
from central.infra.paper_profile_store import PgPaperProfiles
from central.infra.photo_library_store import PgPhotoLibrary
from central.infra.planning_wakes import PLANNING_INPUTS_CHANNEL
from central.infra.player_contact_store import (
    closed_in,
    disconnected_all_in,
    opened_in,
    player_reports_in,
)
from central.infra.player_identities import PLAYER_IDENTITY_CHANNEL, PlayerIdentities
from central.infra.player_state_wakes import BY_THE_TICK, PLAYER_STATE_CHANNEL
from central.infra.power_store import PgPower
from central.infra.problem_store import PgProblems, ProblemRetention
from central.infra.problem_watch import ProblemWatch
from central.infra.room_light_store import PgRoomLights
from central.infra.show_now_store import PgShowNow
from central.infra.transaction_seal import AesGcmTransactionSeal
from central.infra.tuning_history_store import PgTuningHistory
from central.infra.version_watch import VersionWatch
from central.infra.wall_action_store import PgWallActions, WallActionRetention
from central.infra.why_store import PgWhy
from central.installation_models import (
    FrameName,
    InstallationInventory,
    NodeNaming,
    WallInventory,
    WallNaming,
)
from central.library_routes import mount_library_routes
from central.lock_waits import mount_lock_refusal
from central.media_ports import MediaApplication
from central.media_queue import MediaTaskQueue, ProcrastinateMediaQueue
from central.media_repository import MediaRepository
from central.node_queue_routes import mount_node_queue_routes
from central.node_queues.ports import NodeCalls
from central.node_queues.service import FrameQueueService
from central.notification_routes import mount_notification_routes
from central.operator_access.ports import IdentityProvider
from central.operator_access.service import ProviderAccess
from central.operator_access.settings import OidcSettings, oidc_settings_in, open_addresses_in
from central.operator_auth import OperatorAuth
from central.operator_snapshot import OperatorSnapshot, OperatorSnapshotReader, runtime_document
from central.own_show_routes import mount_own_show_routes
from central.paper_profile_routes import mount_paper_profile_routes
from central.photo_fit_routes import mount_photo_fit_routes
from central.photo_library.provisioning import apply_setting, read_setting
from central.photo_library_routes import mount_photo_library_routes, mount_photo_source_routes
from central.photo_sources import PhotoSources
from central.player_control_protocol import project_state, state_digest
from central.power_routes import mount_power_routes
from central.problems.ports import MessageSender
from central.program_routes import mount_program_routes
from central.registry import (
    Enrollment,
    FrameCreate,
    FramePlacement,
    FrameTurnChange,
    FrameVideoChange,
    Registry,
    RegistryError,
)
from central.room_light.model import RoomLightRefusal
from central.room_light_routes import mount_room_light_routes
from central.runtime import RuntimeConflict, Scene, SceneInUse, SceneOnWall, SceneWriteRefused
from central.runtime_store import RuntimeStore
from central.scheduler import SCHEDULER_MAX_AGE as SCHEDULER_MAX_AGE
from central.scheduler import (
    JobName,
    LoopFacts,
    Scheduler,
    SchedulerFacts,
    SchedulerStatus,
    scheduler_status,
)
from central.scheduler import run_scheduler as run_scheduler_until_cancelled
from central.show_now_routes import mount_show_now_routes
from central.source_names import SourceInUse, SourceNameService
from central.tuning_history_routes import mount_tuning_history_routes
from central.version import central_version as installed_central_version
from central.wall_action_routes import mount_wall_action_routes
from central.wall_plan.fit import fit_target
from central.wall_plan.fit_analysis import analyse
from central.wall_plan.fit_settings import FIT_SETTING_RANGES
from central.why_routes import mount_why_routes
from contracts.central_identity import LOCATE_PATH, identity_body
from contracts.models import (
    Identifier,
    Model,
    Observation,
    PlayerTime,
    Readiness,
)
from contracts.player_control import ControlAck, ControlHello
from contracts.time import Clock, SystemClock

LOG = logging.getLogger("central.app")


class Challenge(Model):
    public_key: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class BindingRequest(Model):
    device_id: Identifier
    output_id: Identifier
    expected_generation: int = Field(ge=0)


class UnbindRequest(Model):
    expected_generation: int = Field(ge=0)


class AuthoredCandidatesRequest(Model):
    source_ref: Identifier
    asset_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def unique_assets(self):
        if len(self.asset_ids) != len(set(self.asset_ids)):
            raise ValueError("asset_ids must be unique")
        return self


class AuthoredSceneRequest(AuthoredCandidatesRequest):
    scene: Scene




class ReportSourceForms:
    """room_light.ports.ReportSources over each source Central runs and its adapter's own check of an
    address's form; `colour` names the sources that report colour temperatures."""

    def __init__(self, forms: Mapping[str, Callable[[str], bool]], *, colour: frozenset[str]) -> None:
        self._forms = dict(forms)
        self._colour = colour

    def address_refusal(self, source: str, address: str) -> RoomLightRefusal | None:
        form = self._forms.get(source)
        return None if form is not None and form(address) else RoomLightRefusal.UNKNOWN_ADDRESS

    def colour_address_refusal(self, source: str, address: str) -> RoomLightRefusal | None:
        return self.address_refusal(source, address) if source in self._colour else RoomLightRefusal.UNKNOWN_ADDRESS


REPORT_SOURCES: Final = ReportSourceForms({home_assistant_references.SOURCE: home_assistant_references.is_entity,
                                           PI_SOURCE: is_node, DAYLIGHT_SOURCE: is_frame_address},
                                          colour=frozenset({home_assistant_references.SOURCE}))


class _NodeStatesFrom:
    """ASGI middleware: every request and socket of this app reads what Nodes state from the web
    process's own mirror (central/infra/node_link_latest.py `read_from`, decision 0042)."""

    def __init__(self, app, mirror: NodeStateMirror) -> None:
        self._app, self._mirror = app, mirror

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return
        undo = read_node_states_from(self._mirror)
        try:
            await self._app(scope, receive, send)
        finally:
            undo()


class _NoNode:
    """NodeCalls without a hub: no Node is reached."""

    async def call(self, device_id: str, component: str, method: str, payload: bytes, *, timeout: float) -> bytes | None:
        return None


def create_app(
    db: Database | None = None,
    clock: Clock | None = None,
    admin_token: str | None = None,
    *,
    run_scheduler: bool | None = None,
    cache_root: Path | None = None,
    media_queue: MediaTaskQueue | None = None,
    content: ContentServices | None = None,
    node_boot: NodeBootConfig = NodeBootConfig(),
    media_times: TransactionClock | None = None,
    hub_leaf_url: str | None = None,
    hub_url: str | None = None,
    central_version: str | None = None,
    oidc: OidcSettings | None = None,
    identity_provider: IdentityProvider | None = None,
    message_sender: MessageSender | None = None,
    node_calls: NodeCalls | None = None,
    open_addresses: frozenset[str] | None = None,
) -> FastAPI:
    """`central_version`: Central's own version (central/version.py); None reads the installed
    distribution's, as uvicorn's factory call does. A harness running from source passes its own.

    `oidc`: the identity provider operators sign in through (decision 0035); None reads the
    environment's `PHOTO_WALL_OIDC_*` (central/operator_access/settings.py), where none set is
    token mode and a partial setting stops Central here. `identity_provider`: the provider's
    client; None is the OpenID Connect client for `oidc` (a test passes its fake). With a
    provider, `admin_token` (`PHOTO_WALL_ADMIN_TOKEN`) is the optional break-glass token;
    without one it is required.

    `hub_url`: the hub's client URL (`PHOTO_WALL_HUB_URL`, the worker's own setting). With one, this
    process watches every enrolled Node itself and reads what each states from memory (decision 0042,
    central/fleet/node_watches.py); without one it has heard no Node.

    `message_sender`: how a message reaches a channel (decision 0050); None is HTTP (a test passes its fake).

    `node_calls`: how a Node is asked something while the console waits (decision 0067); None is over its watch's
    connection, and nobody is reached without a hub (a test passes its fake).

    `open_addresses`: the http origins whose console asks nobody who they are (decision 0068); None
    reads `PHOTO_WALL_OPEN_ADDRESSES`."""
    run_scheduler = clock is None if run_scheduler is None else run_scheduler
    clock_injected = clock
    owns_db = db is None
    db = db or Database(os.environ["PHOTO_WALL_DATABASE_URL"], application_name="photo-wall-web")
    clock = clock or SystemClock()
    oidc = oidc or oidc_settings_in(os.environ)
    admin_token = admin_token or (os.environ["PHOTO_WALL_ADMIN_TOKEN"] if oidc is None
                                  else os.environ.get("PHOTO_WALL_ADMIN_TOKEN") or None)
    if admin_token is not None and len(admin_token) < 32:
        raise ValueError("PHOTO_WALL_ADMIN_TOKEN must contain at least 32 characters")
    house_lock = PgHouseLock()   # the house's lock and "which Frames name it"
    registry = Registry(db, clock, lighting=PgFrameLighting(LUT_RECIPE_ID))
    media_queue = media_queue or (
        ProcrastinateMediaQueue(db.dsn) if isinstance(db, Database) else None
    )
    # G11: media times are the database's in production. A test that injects its own
    # clock (as run_scheduler above) keeps them on it unless it passes media_times.
    media_times = media_times or (
        DatabaseTransactionClock() if clock_injected is None else ProcessTransactionClock(clock_injected))
    media_repository = MediaRepository(db, clock, times=media_times, queue=media_queue)
    media_application: MediaApplication = media_repository
    # Follow-ups B1: the photo fit settings' one store (the Planner, the authoring check, the
    # candidates read, the settings routes and the fit analysis all read it).
    fit_settings = PgFitSettings(db, times=media_times)
    # Follow-ups B2: the one fit analysis read (every console moment asks it).
    fit_analysis_reader = PgFitAnalysisReader(db, times=media_times)
    coordinator = Coordinator(
        db,
        clock,
        CoordinationLimits(
            horizon_seconds=float(os.environ.get("PHOTO_WALL_HORIZON_SECONDS", "300")),
            renewal_seconds=float(os.environ.get("PHOTO_WALL_RENEWAL_SECONDS", "30")),
        ),
        media=media_repository,
        fit=fit_settings,
    )
    runtime_store = RuntimeStore(db, clock)
    operator_snapshot = OperatorSnapshotReader(
        db, clock, registry, runtime_store, media_repository, coordinator
    )
    # Roadmap 4: the photo library store (connections, lists, drafts, pools); its times are
    # always the database's, and it queues connection checks and pool steps on its own queue.
    photo_library = PgPhotoLibrary(
        db, times=DatabaseTransactionClock(),
        queue=ProcrastinateMediaQueue(db.dsn) if isinstance(db, Database) else None)
    source_names = SourceNameService(db, media_repository, runtime_store, photo_library)
    photo_sources = PhotoSources(photo_library, source_names)
    # 0013: the app owns the layout. Every domain root is derived from the ONE
    # optional cache root (PHOTO_WALL_CACHE_ROOT, baked default) as internal
    # constants -- there are no per-domain path envs. A caller may still inject an
    # explicit cache root (tests).
    cache_root = cache_root or cache_layout.cache_root()
    # OS images and Player `.deb`s (design §10.5): the catalog, the read-through
    # reader, the pod probe and this process's one OutcomeFeed. create_app binds
    # no job handlers; the worker runs them. Built only against a real Database;
    # tests inject fakes.
    content = content or (
        build_content_services(
            db, clock, cache_root=cache_root,
            servable_thumbnail=lambda asset_id: (
                photo_library.pool_thumbnail(asset_id) is not None))
        if isinstance(db, Database)
        else None
    )
    feed = content.feed if content is not None else None
    # Whether the scheduler loop runs, and when its last tick completed. Each step's own health
    # is the Scheduler's (central/scheduler.py), built once the routes are mounted (below).
    scheduler_loop = {"enabled": run_scheduler, "running": False, "stopped": False,
                      "last_tick": None}
    # When a Player's state may have changed: its session socket pushes it then
    # (central/infra/player_state_wakes.py), heard on one LISTEN against a real database.
    player_state_wakes = CommitWakes((PLAYER_STATE_CHANNEL,), "photo-wall-player-state")
    # Which Player a token names, kept until an enrolment or a retirement commits
    # (central/infra/player_identities.py): the Player's once-a-second time ask reads no database.
    identities = PlayerIdentities(registry.authenticate,
                                  CommitWakes((PLAYER_IDENTITY_CHANNEL,), "photo-wall-player-identity"))
    # When the scheduler has something to look at before its own time: the same commits but its own
    # tick's, what a
    # Node states of itself (central/infra/node_statement_wakes.py), which wakes no Player's socket,
    # and a made copy or a measured photo a pass may now place (central/infra/planning_wakes.py).
    scheduler_wakes = CommitWakes((PLAYER_STATE_CHANNEL, NODE_STATEMENTS_CHANNEL, PLANNING_INPUTS_CHANNEL),
                                  "photo-wall-scheduler", ignored=BY_THE_TICK)
    # When Home's document may have changed (decision 0039, central/infra/home_wakes.py): a Frame's presented
    # layer stored by the worker's link, or a Frame's word kept by the scheduler, in whichever process.
    home_wakes = CommitWakes((HOME_CHANNEL,), "photo-wall-home")
    # What each Node states, watched by this process itself when it has a hub (decision 0042).
    # A value it hears wakes the scheduler and Home by the worker's own rules, so neither waits for
    # the worker's NOTIFY to reach this copy first.
    hub_url = hub_url or os.environ.get("PHOTO_WALL_HUB_URL")
    node_states: tuple[NodeStateMirror, NodeWatches] | None = None
    # When the enrolled set may have changed (central/infra/equipment_wakes.py): an enrolment, a
    # retirement or a Node's first boot offer.
    node_watch_wakes = CommitWakes((EQUIPMENT_CHANNEL,), "photo-wall-node-watches")
    if hub_url and isinstance(db, Database):
        statements, presenting = StatementWakes(), PresentingWakes()

        def heard(device_id: str, _stream: str, reads) -> None:
            # A stream dropped (no reads) may change any word composed from it.
            if not reads or statements.changed(device_id, reads):
                scheduler_wakes.wake()
            if not reads or presenting.changed(device_id, reads):
                home_wakes.wake()
        mirror = NodeStateMirror(heard=(heard,))
        node_states = (mirror, NodeWatches(db, hub_url, mirror))

    def scheduler_facts() -> SchedulerFacts:
        """How the scheduler stands now (central/scheduler.py `scheduler_status`)."""
        health = app.state.scheduler.health()
        try:
            monotonic = clock.monotonic()
        except Exception:
            monotonic = None
        loop = LoopFacts(enabled=scheduler_loop["enabled"], running=scheduler_loop["running"],
                         stopped=scheduler_loop["stopped"])
        return SchedulerFacts(scheduler_status(loop, health, monotonic), health.steps, clock.utc())

    async def run_scheduler_loop():
        scheduler_loop.update(running=True, stopped=False)
        try:
            # Every step runs and reports on its own; a tick itself never fails. It ticks at the
            # tick's own answer or at a commit's wake (central/scheduler.py `run_scheduler`).
            await run_scheduler_until_cancelled(
                app.state.scheduler, scheduler_wakes,
                ticked=lambda: scheduler_loop.update(last_tick=clock.utc()))
        finally:
            scheduler_loop.update(running=False, stopped=True)

    display_setup = PgDisplaySetup(db)
    # What stays wrong and who is told (decision 0050): a loop beside the scheduler, since a scheduler or a
    # worker that stopped is among what it reports. It runs where the scheduler does.
    problems = PgProblems(db, scheduler_facts, console_url=os.environ.get("PHOTO_WALL_CONSOLE_URL"))
    message_sender = message_sender or HttpMessageSender()
    problem_watch = ProblemWatch(problems, message_sender)
    metrics_at = metrics_port(os.environ.get(METRICS_PORT_ENV))    # decision 0052: off unless the deployment names one

    @asynccontextmanager
    async def lifespan(app):
        db.migrate()
        if isinstance(db, Database):    # a setup run lives in the process that started it (decision 0041)
            display_setup.fail_orphans()
        if isinstance(db, Database):
            # This process holds every Player socket (decision 0034): none is open before it
            # accepts one, whatever a Central that stopped without closing its sockets left.
            with db.transaction() as conn:
                disconnected_all_in(conn)
        if isinstance(db, Database):    # Settings › House starts from Central's own zone (a stand-in has none)
            seed_house(db, DatabaseTransactionClock())
        if isinstance(media_queue, ProcrastinateMediaQueue) or (
            content is not None and isinstance(db, Database)
        ):
            # The content publisher defers into procrastinate's tables too.
            ProcrastinateMediaQueue.apply_schema(db.dsn)
        if isinstance(db, Database):
            # The Immich connection the deployment sets, kept in step at every start.
            apply_setting(photo_library, read_setting(
                os.environ, lambda path: Path(path).read_text(encoding="utf-8")))
        if feed is not None:
            await feed.start()
        undo_node_states = None
        watching = None
        if node_states is not None:
            undo_node_states = read_node_states_from(node_states[0])
            watching = asyncio.create_task(node_states[1].run_always(node_watch_wakes))
        stop_metrics = None
        if metrics_at is not None and isinstance(db, Database):
            _, stop_metrics = serve_metrics(
                CentralCollector(db, scheduler_facts, problem_watch.health, version), metrics_at)
        task = asyncio.create_task(run_scheduler_loop()) if run_scheduler else None
        told = asyncio.create_task(problem_watch.run()) if run_scheduler and isinstance(db, Database) else None
        listening = [] if not isinstance(db, Database) else [
            asyncio.create_task(wakes.listen(db.dsn))
            for wakes in (player_state_wakes, identities.wakes, home_wakes,
                          *((scheduler_wakes,) if run_scheduler else ()),
                          *((node_watch_wakes,) if node_states is not None else ()))]
        try:
            yield
        finally:
            if stop_metrics is not None:
                await asyncio.to_thread(stop_metrics)
            if watching is not None:
                watching.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watching
            if undo_node_states is not None:
                undo_node_states()
            if feed is not None:
                await feed.stop()
            for running in (told, task, *listening):
                if running:
                    running.cancel()
                    try:
                        await running
                    except asyncio.CancelledError:
                        pass
            if owns_db:
                db.close()

    app = FastAPI(
        title="Photo Wall",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    if node_states is not None:
        app.add_middleware(_NodeStatesFrom, mirror=node_states[0])
    app.state.registry = registry
    # What this process heard each Node state (None: no hub, so no Node heard), for a fixture's look.
    app.state.node_state_mirror = None if node_states is None else node_states[0]
    app.state.player_state_wakes = player_state_wakes
    app.state.scheduler_wakes = scheduler_wakes
    app.state.home_wakes = home_wakes
    app.state.coordinator = coordinator
    app.state.operator_snapshot = operator_snapshot
    app.state.media_repository = media_repository
    app.state.photo_library = photo_library
    app.state.content = content
    bearer = HTTPBearer(auto_error=False)
    # The operator principal: token mode (pass A: bearer or signed session cookie) or, when the
    # deployment configures an identity provider, provider mode (decision 0035). The key derives
    # from the token here, once, so a wrong-length or unencodable token fails at construction.
    retentions = {JobName.NODE_RETENTION: NodeRecordRetention(db.transaction).prune,
                  JobName.PROBLEM_RETENTION: ProblemRetention(db.transaction).prune,
                  JobName.WALL_ACTION_RETENTION: WallActionRetention(db.transaction, clock).prune}
    provider_access = None
    if oidc is not None:
        provider_access = (
            ProviderAccess(
                oidc,
                identity_provider or OidcProvider(issuer=oidc.issuer, client_id=oidc.client_id,
                                                  client_secret=oidc.client_secret, clock=clock),
                PgOperatorSessions(db, clock), PgOperators(db, clock), clock),
            AesGcmTransactionSeal(oidc.client_secret))
        # Sessions past their hard end, off the tick like every retention.
        retentions[JobName.OPERATOR_SESSION_RETENTION] = SessionRetention(db.transaction, clock).prune
    operator_auth = OperatorAuth(admin_token, clock, provider=provider_access,
                                 open_addresses=open_addresses_in(os.environ) if open_addresses is None
                                 else open_addresses)
    app.state.operator_auth = operator_auth
    admin = operator_auth.admin

    def player(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not credentials:
            raise RegistryError("unauthorized", 401)
        return identities.authenticate(credentials.credentials)

    def control_state(identity: dict) -> dict:
        # Projection and challenge issuance share one Coordination transaction.
        def finalize(conn, delivery: dict) -> dict:
            payload = project_state(delivery, registry.control_reads_in(conn, identity["id"]))
            digest = state_digest(payload)
            payload.update(registry.issue_control_delivery_record_in(
                conn, identity["id"], identity["authority_epoch"], digest
            ))
            return payload

        return coordinator.delivery(
            identity["id"], identity["authority_epoch"], finalize=finalize
        )

    def timed_state(identity: dict) -> dict:
        """control_state plus Central's clock, read after the state is built and outside the
        delivery digest (`finalize`), so it never makes a new delivery record: the Player's show
        clock samples every state answer (decision 0032)."""
        return {**control_state(identity), "server_time": clock.utc()}

    @app.exception_handler(RegistryError)
    async def registry_error(request, exc):
        detail = {"error": exc.code}
        if isinstance(exc, SourceInUse):
            detail["scene_ids"] = exc.scene_ids
        detail.update(exc.details)
        return JSONResponse(detail, status_code=exc.status)

    @app.exception_handler(RuntimeConflict)
    async def runtime_conflict(request, exc):
        return JSONResponse({"error": exc.code}, status_code=409)

    @app.exception_handler(SceneWriteRefused)
    async def scene_write_refused(request, exc):
        if exc.reason == "changed":
            return JSONResponse({"error": "changed", "current": exc.current.model_dump(mode="json")},
                                status_code=409)
        return JSONResponse({"error": exc.reason, "max_seconds": exc.max_seconds}, status_code=422)

    @app.exception_handler(SceneInUse)
    async def scene_in_use(request, exc):
        return JSONResponse({
            "error": exc.code,
            "program_ids": exc.program_ids,
            "run_ids": exc.run_ids,
            "queued_activation_ids": exc.queued_activation_ids,
            "scene_ids": exc.scene_ids,
            "default_scene": exc.default_scene,
        }, status_code=409)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Do not reflect request bodies, private keys, token strings, or upstream fields.
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.exception_handler(ValueError)
    async def invalid_command(request, exc):
        return JSONResponse({"error": "invalid_command"}, status_code=422)

    # Issue #127: a lock wait that timed out is a retryable 503 on every route, operator and node.
    mount_lock_refusal(app, db)
    # The session routes, `no-store` on every operator response, and the unhandled-500 handler.
    operator_auth.mount(app)

    @app.get("/healthz")
    def health():
        """503 only when Central cannot serve: the database is down, or the scheduler loop has
        not completed a tick yet ("starting"), has not completed one within SCHEDULER_MAX_AGE of
        when it was due ("stale") or has stopped. A completed tick with a failing step is 200 "degraded", each
        step's facet beside it (its reason sanitized: type and where, never a message). `problems`: the watch
        that tells a person (decision 0050); it failing never makes Central unavailable."""
        try:
            database = db.healthy()
        except Exception:
            database = False
        scheduler: dict = {"enabled": scheduler_loop["enabled"],
                           "running": scheduler_loop["running"],
                           "last_tick": scheduler_loop["last_tick"]}
        facts = scheduler_facts()
        degraded = any(step.status == "failing" for step in facts.steps.values())
        if scheduler_loop["enabled"]:
            scheduler["steps"] = {
                name: {"status": step.status, "since": step.since, "reason": step.reason}
                for name, step in sorted(facts.steps.items())}
        scheduler["status"] = facts.status
        serving = database and facts.status in (
            SchedulerStatus.OK, SchedulerStatus.DEGRADED, SchedulerStatus.DISABLED)
        return JSONResponse(
            {
                "status": ("degraded" if degraded else "ok") if serving else "unavailable",
                "database": database,
                "protocol": 1,
                "scheduler": scheduler,
                "problems": problem_watch.health() if run_scheduler else {"status": "disabled"},
            },
            status_code=200 if serving else 503,
        )

    @app.get(LOCATE_PATH)
    def central_identity():
        # Where a device's locate chain ends (decision 0014): no database, catalog or clock,
        # so it answers even when /healthz says unavailable; never a redirect; `no-store` so
        # no proxy can pin an identity.
        return Response(identity_body(), media_type="application/json",
                        headers={"Cache-Control": "no-store"})

    # The redesigned React console (delivery plan Bead 17 cutover) is now the
    # operator surface at `/`. The bundle is BUILT (Vite) into
    # central/console/dist/ locally and in CI, and is git-ignored — never
    # committed. Serving must never require dist/ to exist when create_app() is
    # constructed (the fast Python gate builds no bundle): the shell FileResponse
    # is built per-request and only reads dist/ when the route is hit, and the
    # asset mount uses check_dir=False so an absent dist/ 404s at request time
    # instead of raising at construction.
    console_dist = Path(__file__).with_name("console") / "dist"

    def console_shell() -> FileResponse:
        # Same hardening the legacy flat page carried (former app.py:344-352):
        # `no-store` + the strict same-origin CSP. `script-src 'self'` admits the
        # same-origin bundle the shell loads, so the CSP is unchanged at cutover.
        return FileResponse(
            console_dist / "index.html",
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
            },
        )

    @app.get("/", include_in_schema=False)
    def index():
        return console_shell()

    @app.get("/console", include_in_schema=False)
    def console():
        # Cutover alias: the console has always been reachable at `/console` (Bead
        # 0), and existing `/console` browser tests + operator bookmarks keep
        # working now that `/` serves the same shell.
        return console_shell()

    # Python 3.12's built-in table has no .woff2, and the image's /etc/mime.types is not
    # relied on: the console font must be served as font/woff2 (pass C §5).
    mimetypes.add_type("font/woff2", ".woff2")
    app.mount(
        "/console/assets",
        StaticFiles(directory=console_dist / "assets", check_dir=False),
        name="console_assets",
    )

    @app.post("/v1/enrollment/challenge")
    def challenge(request: Challenge):
        return registry.challenge(request.public_key)

    @app.post("/v1/enrollment/register")
    def register(request: Enrollment):
        return registry.enroll(request)

    @app.post("/v1/player/hello")
    def player_hello(request: ControlHello, identity: dict = Depends(player)):
        if request.authority_epoch != identity["authority_epoch"]:
            raise RegistryError("stale_authority", 403)
        return registry.control_hello(identity["id"], request)

    @app.get("/v1/player/config")
    def player_config(identity: dict = Depends(player)):
        config = coordinator.configuration(identity["id"], identity["authority_epoch"])
        return {**config.model_dump(mode="json"), "server_time": clock.utc()}

    @app.post("/v1/player/control-acks")
    def control_ack(request: ControlAck, identity: dict = Depends(player)):
        if request.authority_epoch != identity["authority_epoch"]:
            raise RegistryError("stale_authority", 403)
        return registry.control_ack_response(identity["id"], request).model_dump(
            mode="json", by_alias=True, exclude_none=True)

    @app.get("/v1/player/time", response_model=PlayerTime)
    def player_time(identity: dict = Depends(player)):
        return PlayerTime(
            player_id=identity["id"],
            authority_epoch=identity["authority_epoch"],
            server_time=clock.utc(),
        )

    @app.get("/v1/media/{asset_id}/{recipe_id}")
    async def frame_media_file(
        asset_id: str,
        recipe_id: str,
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ):
        """One media variant, by its name, through the one read path: the grant
        (`FrameMedia`, which stamps the variant served so the cache spares it mid-transfer), then
        the AssetReader (a hit serves, a miss re-makes it and waits)."""
        if credentials is None:
            raise RegistryError("unauthorized", 401)
        if "range" in request.headers:
            raise RegistryError("media_range_unsupported", 416)
        if content is None or content.frame_media is None or content.frame_media_reader is None:
            raise RegistryError("media_unavailable", 503)
        frame_media, reader = content.frame_media, content.frame_media_reader
        try:
            grant = await asyncio.to_thread(frame_media.resolve, credentials.credentials,
                                            f"{asset_id}.{recipe_id}")
        except FrameMediaRefused as refused:
            return error_response(refused.code, refused.status)
        opened = await until_disconnect(request, reader.read(grant.candidates))
        if isinstance(opened, Unavailable):
            return error_response("media_unavailable", 503,
                                  retry_after=opened.retry_after_seconds)
        return stream_frame_media(opened)

    @app.post("/v1/player/readiness")
    def readiness(request: Readiness, identity: dict = Depends(player)):
        if request.authority_epoch != identity["authority_epoch"]:
            raise RegistryError("stale_authority", 403)
        return {"accepted": coordinator.readiness(identity["id"], request)}

    @app.post("/v1/player/observations")
    def observation(request: Observation, identity: dict = Depends(player)):
        if request.authority_epoch != identity["authority_epoch"]:
            raise RegistryError("stale_authority", 403)
        coordinator.observe(identity["id"], request)
        return {"accepted": True}

    @app.websocket("/v1/player/session")
    async def session(websocket: WebSocket):
        authorization = websocket.headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            await websocket.close(code=1008)
            return
        token = authorization.removeprefix("Bearer ")
        try:
            identity = await asyncio.to_thread(identities.authenticate, token)
        except RegistryError:
            await websocket.close(code=1008)
            return
        await websocket.accept()

        def contact(write) -> None:
            # Liveness (central/infra/player_contact_store.py): the socket's open and close only.
            with db.transaction() as conn:
                write(conn, identity["id"], identity["authority_epoch"], clock.utc())

        async def handle(raw: str) -> None:
            if len(raw.encode()) > 1024**2:
                raise ValueError("session message limit")
            message = json.loads(raw)
            if not isinstance(message, dict) or set(message) != {"type", "payload"}:
                raise ValueError("invalid session message")
            if message["type"] == "readiness":
                report = Readiness.model_validate(message["payload"])
                if report.authority_epoch != identity["authority_epoch"]:
                    raise RegistryError("stale_authority", 403)
                await asyncio.to_thread(coordinator.readiness, identity["id"], report)
            elif message["type"] == "observation":
                observed = Observation.model_validate(message["payload"])
                if observed.authority_epoch != identity["authority_epoch"]:
                    raise RegistryError("stale_authority", 403)
                await asyncio.to_thread(coordinator.observe, identity["id"], observed)
            else:
                raise ValueError("invalid session message")

        # The state is pushed when it may have changed, never on a timer (2026-11-16: an unchanged
        # state re-read under the Coordination lock and re-sent every half second): at the start,
        # at each wake (a write under the Coordination lock committed, in any process:
        # central/infra/player_state_wakes.py), and after each message the Player sends; and sent
        # only when its delivery differs from the last one sent. The Player never asks for it.
        sent: tuple | None = None
        seen = player_state_wakes.count()
        # The kept identities' drops wake the socket too: an enrolment or a retirement is heard on its
        # own LISTEN, which may come after the state's, so the reauthentication runs again on it.
        identity_seen = identities.wakes.count()
        receiving = asyncio.ensure_future(websocket.receive_text())
        waking: asyncio.Future | None = None
        dropping: asyncio.Future | None = None
        opened = False
        try:
            await asyncio.to_thread(contact, opened_in)
            opened = True
            while True:
                # Reauthenticate existing sessions too, including token rotation/retirement.
                current = await asyncio.to_thread(identities.authenticate, token)
                if current != identity:
                    raise RegistryError("stale_authority", 403)
                state = await asyncio.to_thread(timed_state, identity)
                # A re-enrollment during projection must not keep this old session alive.
                if await asyncio.to_thread(identities.authenticate, token) != identity:
                    raise RegistryError("stale_authority", 403)
                delivery = (state["delivery_id"], state["delivery_sequence"])
                if delivery != sent:
                    await websocket.send_json({"type": "state", **state})
                    sent = delivery
                waking = asyncio.ensure_future(player_state_wakes.after(seen))
                dropping = asyncio.ensure_future(identities.wakes.after(identity_seen))
                done, _ = await asyncio.wait((receiving, waking, dropping),
                                             return_when=asyncio.FIRST_COMPLETED)
                if waking in done:
                    seen = waking.result()
                else:
                    waking.cancel()
                if dropping in done:
                    identity_seen = dropping.result()
                else:
                    dropping.cancel()
                if receiving in done:
                    raw = receiving.result()
                    receiving = asyncio.ensure_future(websocket.receive_text())
                    await handle(raw)
        except WebSocketDisconnect:
            pass
        except (RegistryError, ValueError):
            await websocket.close(code=1008)
        finally:
            for pending in (receiving, waking, dropping):
                if pending is not None and not pending.done():
                    pending.cancel()
            if opened:
                try:
                    await asyncio.shield(asyncio.to_thread(contact, closed_in))
                except Exception:   # it reads connected until the next start clears it
                    LOG.warning("player %s: the session's close was not written", identity["id"],
                                exc_info=True)

    @app.get(
        "/v1/operator/inventory",
        dependencies=[Depends(admin)],
        response_model=InstallationInventory,
    )
    def inventory():
        # The reports are read after the inventory, so read_at bounds every timestamp in it; in a
        # plain transaction of their own, taking no lock.
        inventory = registry.inventory()
        with db.transaction() as conn:
            reports = player_reports_in(conn, clock.utc())
        return inventory.with_liveness(reports)

    @app.get(
        "/v1/operator/snapshot",
        dependencies=[Depends(admin)],
        response_model=OperatorSnapshot,
    )
    def operator_state_snapshot():
        return operator_snapshot.read()

    def _content() -> ContentServices:
        if content is None:
            raise RegistryError("content_unavailable", 503)
        return content

    @app.post("/v1/operator/app/releases/refresh", dependencies=[Depends(admin)])
    async def refresh_releases():
        # Publishes SyncReleases now (merged with a pending tick) so a newly-cut
        # release appears without waiting for the next cadence.
        await _content().catalog.refresh()
        return JSONResponse({"status": "polling"}, status_code=202)

    @app.post("/v1/operator/frames", status_code=201)
    def create_frame(frame: FrameCreate, by: Actor = Depends(admin)):
        return registry.create_frame(frame, by=by)

    @app.patch("/v1/operator/frames/{frame_id}")
    def reposition(frame_id: Identifier, placement: FramePlacement, by: Actor = Depends(admin)) -> dict:
        return registry.place_frame(frame_id, placement, by=by)

    @app.put("/v1/operator/frames/{frame_id}/name")
    def rename_frame(frame_id: Identifier, request: FrameName, by: Actor = Depends(admin)) -> dict:
        return registry.rename_frame(frame_id, request.name, by=by)

    @app.put("/v1/operator/walls/{surface_id}", response_model=WallInventory)
    def name_wall(surface_id: Identifier, naming: WallNaming, by: Actor = Depends(admin)) -> WallInventory:
        return registry.name_wall(surface_id, naming, by=by)

    def _refuse_frame_in_use(frame_id: str) -> None:
        # Runs refer to Frame ids by string, so keep destructive/reconfiguring
        # operator actions away from a target while its projected Run is live.
        view = coordinator.runtime.read().project(clock.utc())
        target = f"frame:{frame_id}"
        if any(run.phase in ("body", "outro") and target in run.participants for run in view.runs):
            raise RegistryError("frame_in_use", 409)

    @app.put("/v1/operator/frames/{frame_id}/turn")
    def turn_frame(frame_id: Identifier, request: FrameTurnChange, by: Actor = Depends(admin)) -> dict:
        # How the Frame's screen hangs (render redesign S2): the Frame's own setting, sent in its
        # Output's document; Registry owns the write, the generation and the Node's wake.
        return registry.turn_frame(frame_id, request.turn, expected_generation=request.expected_generation, by=by)

    @app.put("/v1/operator/frames/{frame_id}/video")
    def set_frame_video(frame_id: Identifier, request: FrameVideoChange, by: Actor = Depends(admin)) -> dict:
        # Shows videos (frame box run, fb-5): the Frame's own setting, last write wins; it changes
        # what the Planner may put on the Frame, never its picture, so no generation is asked.
        return registry.set_frame_video(frame_id, request.video, by=by)

    @app.delete("/v1/operator/frames/{frame_id}")
    def remove_frame(frame_id: Identifier, by: Actor = Depends(admin)) -> dict:
        # Serialize with all Runtime/Scene mutations, then take the Frame row lock,
        # matching authored configuration's COORDINATION -> RUNTIME -> Frame order.
        # Registry checks existence and binding before applying reference data so those
        # established errors retain precedence over reference conflicts.
        with coordinator.serialized_runtime_read() as (conn, runtime):
            references = runtime.frame_references(frame_id, clock.utc())
            if references["run_ids"]:
                raise RegistryError("frame_in_use", 409, details={
                    "run_ids": list(references["run_ids"]),
                })

            return registry.delete_frame(frame_id, conn=conn, references=references, by=by)

    @app.put("/v1/operator/frames/{frame_id}/binding")
    def bind(frame_id: Identifier, binding: BindingRequest, by: Actor = Depends(admin)):
        return registry.bind(
            frame_id,
            binding.device_id,
            binding.output_id,
            expected_generation=binding.expected_generation,
            by=by,
        )

    @app.delete("/v1/operator/frames/{frame_id}/binding")
    def unbind(frame_id: Identifier, request: UnbindRequest, by: Actor = Depends(admin)):
        return registry.unbind(frame_id, expected_generation=request.expected_generation, by=by)

    @app.put("/v1/operator/node/devices/{device_id}/name")
    def name_node(device_id: Identifier, naming: NodeNaming, by: Actor = Depends(admin)) -> dict:
        return registry.name_node(device_id, naming.name, by=by)

    @app.post("/v1/operator/node/devices/{device_id}/retire")
    def retire(device_id: Identifier, by: Actor = Depends(admin)):
        registry.retire(device_id, by=by)
        return {"status": "retired"}

    @app.get("/v1/operator/runtime", dependencies=[Depends(admin)])
    def runtime_state():
        read_at = clock.utc()
        return runtime_document(coordinator.runtime.read(), read_at)

    @app.get("/v1/operator/media", dependencies=[Depends(admin)])
    def media_state():
        return media_application.media_read()

    @app.delete("/v1/operator/source-names/{name}")
    def delete_source_name(name: str, expected_revision: int = Query(ge=1),
                           by: Actor = Depends(admin)):
        return source_names.delete(name, expected_revision, by=by)

    @app.get("/v1/operator/sources/{source_ref}/candidates", dependencies=[Depends(admin)])
    def source_candidates(
        source_ref: Identifier, frame_id: Identifier | None = None,
        crop_limit: float | None = Query(default=None, ge=FIT_SETTING_RANGES["crop_limit"][0],
                                         le=FIT_SETTING_RANGES["crop_limit"][1]),
    ):
        # Follow-ups B1: the Frame as the fit rule sees it (its Frame output's `fit_target`),
        # judged with the saved photo fit settings; no crop limit given is the house's. A Frame
        # with no known screen has no shape, so nothing is judged for it (frame box run fb-8).
        target = None
        if frame_id is not None:
            with db.transaction() as conn:
                output = next((output for output in frame_outputs_in(conn)
                               if output.frame_id == frame_id), None)
            if output is None:
                raise RegistryError("unknown_frame", 404)
            target = fit_target(output)
            if target is None:
                raise RegistryError("frame_size_unknown", 409)
        return media_application.source_candidates(source_ref, target=target,
                                                   crop_limit=crop_limit,
                                                   settings=fit_settings.fit_settings())

    @app.post("/v1/operator/authored-candidates", dependencies=[Depends(admin)])
    def author_candidates(request: AuthoredCandidatesRequest):
        return media_application.author_authored_candidates(request.source_ref, request.asset_ids)

    @app.put("/v1/operator/scenes/{scene_id}/authored")
    def configure_authored_scene(scene_id: Identifier, request: AuthoredSceneRequest,
                                 by: Actor = Depends(admin)):
        if request.scene.scene_id != scene_id:
            raise ValueError("Scene identity mismatch")
        return coordinator.configure_authored_scene(
            request.scene, request.source_ref, request.asset_ids, by=by
        )

    # A Scene's two writes, one Runtime command each, both answering a `SceneOnWall` (what on the
    # wall still plays an earlier version): Save stores it (R4: edits default to the next Run);
    # Save and apply now also replaces at once what plays an earlier version.
    @app.put("/v1/operator/scenes/{scene_id}", response_model=SceneOnWall)
    def configure_scene(scene_id: Identifier, scene: Scene, by: Actor = Depends(admin)):
        if scene.scene_id != scene_id:
            raise ValueError("Scene identity mismatch")
        return coordinator.runtime.command_current("save_scene", scene, by=by)

    @app.post("/v1/operator/scenes/{scene_id}/apply-now", response_model=SceneOnWall)
    def apply_scene_now(scene_id: Identifier, scene: Scene, by: Actor = Depends(admin)):
        if scene.scene_id != scene_id:
            raise ValueError("Scene identity mismatch")
        return coordinator.runtime.command_current("save_scene_and_apply_now", scene, by=by)

    @app.post("/v1/operator/scenes/{scene_id}/authored/apply-now")
    def apply_authored_scene_now(scene_id: Identifier, request: AuthoredSceneRequest,
                                 by: Actor = Depends(admin)):
        if request.scene.scene_id != scene_id:
            raise ValueError("Scene identity mismatch")
        return coordinator.configure_authored_scene_and_apply_now(
            request.scene, request.source_ref, request.asset_ids, by=by
        )

    @app.delete("/v1/operator/scenes/{scene_id}")
    def delete_scene(scene_id: Identifier, expected_revision: int = Query(ge=1),
                     by: Actor = Depends(admin)):
        coordinator.runtime.command("delete_scene", scene_id, expected_revision, by=by)
        return {"status": "deleted"}

    # Decision 0036, slice 3: Show now on chosen Frames with an end, and Back to normal (the Runtime),
    # and the wall actions on what a Frame shows (Coordination: Skip, Previous, Pause, Never show).
    mount_show_now_routes(app, admin=admin, operate=operator_auth.operate, holds=operator_auth.holds,
                          runtime=runtime_store,
                          show_now=PgShowNow(db, times=media_times))
    mount_wall_action_routes(app, admin=admin, operate=operator_auth.operate,
                             actions=PgWallActions(db, clock))

    mount_photo_library_routes(app, admin=admin, queries=photo_library, commands=photo_library)
    mount_photo_source_routes(app, admin=admin, queries=photo_sources, commands=photo_sources)
    mount_photo_fit_routes(
        app, admin=admin, settings=fit_settings,
        analysis=lambda request: analyse(request, fit_analysis_reader, fit_settings.fit_settings()))
    mount_library_routes(app, admin=admin, library=photo_library, content=content)
    mount_display_routes(app, admin=admin, queries=PgDisplayQueries(db), commands=PgDisplayCommands(db))
    power = PgPower(db, times=media_times)
    mount_power_routes(app, admin=admin, queries=power, commands=power, reach=PgPowerReach(db, times=media_times))
    mount_own_show_routes(app, admin=admin, shows=PgOwnShows(db, times=media_times))
    mount_node_queue_routes(app, admin=admin, operate=operator_auth.operate, queues=FrameQueueService(
        node_calls or (_NoNode() if node_states is None else node_states[1]), PgQueueFacts(db), now=clock.utc))
    mount_program_routes(app, admin=admin, runtime=runtime_store)
    mount_why_routes(app, admin=admin, queries=PgWhy(db, times=media_times))
    room_lights = PgRoomLights(db, house_lock)
    daylight = DaylightModel(db, room_lights)
    retentions[JobName.DAYLIGHT_MODEL] = daylight.record
    house = PgHouse(db, times=media_times, room_lights=room_lights, runtime=runtime_store)
    mount_house_routes(app, admin=admin, queries=house, commands=house)
    mount_notification_routes(app, admin=admin, notifications=problems, sender=message_sender)
    mount_room_light_routes(app, admin=admin, lights=room_lights, sources=REPORT_SOURCES)
    version = installed_central_version() if central_version is None else central_version
    mount_home_assistant_routes(app, admin=admin, settings=PgHomeAssistantSettings(db, version))
    mount_central_error_routes(app, admin=admin, errors=PgCentralErrors(db, house_lock, {
        home_assistant_references.SOURCE: HomeAssistantAdvice(room_lights.galleria_birth),
        PI_SOURCE: PiMeterAdvice(lambda: node_names_now(db))}))
    pictures = PgPictureSessions(db)
    mount_picture_routes(app, admin=admin, queries=pictures, commands=pictures,
                         reach=PgPictureReach(db, times=media_times))
    mount_display_setup_routes(app, admin=admin, store=display_setup,
                               runner=DisplaySetupRunner(db, pictures, display_setup,
                                                                  lamps_source=home_assistant_references.SOURCE))
    mount_frame_setup_routes(app, admin=admin, store=PgFrameSetup(
        db, registry, lighting=PgFrameLighting(LUT_RECIPE_ID), lamps_source=home_assistant_references.SOURCE,
        daylight_source=DAYLIGHT_SOURCE, daylight=daylight.record, file=built_in(), version=version))
    mount_tuning_history_routes(app, admin=admin, queries=PgTuningHistory(db))
    mount_calibration_target_routes(app, admin=admin)
    mount_paper_profile_routes(app, admin=admin, player=player,
                               profiles=PgPaperProfiles(db, clock, house_lock))
    if content is not None:
        mount_content_routes(app, content)
    mount_node_routes(app, db=db, clock=clock, admin=admin, operate=operator_auth.operate, config=node_boot,
                      times=media_times, content=content, scheduler=scheduler_facts)
    # A Frame's status (decision 0036): Home's read, and the scheduler's `status` step, which keeps
    # since when each word began. It reads the scheduler's own failing steps, so it is built first.
    frame_status = PgFrameStatus(
        db, clock, times=media_times, inventory=registry.inventory_in,
        plans=lambda conn, now: coordinator.frame_plans_in(conn, now), runtime=RuntimeStore.read_in,
        wake=scheduler_wakes.wake, failing_steps=lambda: tuple(
            health.since for health in app.state.scheduler.health().steps.values() if health.status == "failing"))
    mount_home_routes(app, admin=admin, home=frame_status, wakes=home_wakes)
    player_versions = app.state.player_versions
    app.state.scheduler = Scheduler(
        coordinator, media_application.request_measurements, clock, status=frame_status.record, retentions=retentions,
        versions=None if player_versions is None else VersionWatch(db, clock, player_versions, scheduler_facts).step)
    # A Node's leaf and Home Assistant's door arrive at Central's origin (erratum E-E3D-CUT-4): relayed to the hub.
    hub_leaf_url = hub_leaf_url or os.environ.get("PHOTO_WALL_HUB_LEAF_URL")
    if hub_leaf_url:
        mount_bus_bridges(app, hub_leaf_url)
    # Every route is bound: refuse one that `admin` guards outside the cookie's path.
    operator_auth.require_scoped(app)
    return app
