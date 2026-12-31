"""A house for Home's browser tests (decision 0036): Pis, Frames and the facts a Frame's status is
composed from, each recorded through the store its owner records it with, never a raw status row.

- A Pi (`House.pi`) is a seeded device with a Player enrolled a while ago, its Frames bound and positioned,
  its session socket open, its fleet link held by Central's hub and read, its Player stated running,
  a picture on each bound port, its host line reporting and a Scene shown now on its Frames (`plays`: a
  picture is to play on each). Central clears every open socket when it starts (player_contact_store.py), so a
  house is furnished after the server is up (`home_server`).
- What the Pi says goes through Central's real link store: the Player line's Frame reports
  (`shows`), the Player's and the ports' statements behind a dark Frame (`verdict`), the host line's
  metrics (`host_reports`), the display line's Output report (`display_answers`).
- What Central knows by itself goes through its owner: the hub's reachability and the worker's
  heartbeat (`hub`), a link that went (`unlinked`, `unreached`), a power hold (`all_off`), a library
  connection's contact (`library_unreachable`), a reboot's ask (`reboot_asked`).
- A photo on a Frame (`photo_on`, decision 0036 slice 3): a photo of the fixture library's pool, its made copy, and
  an offer to the Frame's Player whose layer shows it from now, written by Coordination's own offer and recorded
  as selected and presented by shown history, as a planning pass and the Player's report leave them; presented,
  the Player's Frame reports also state the Frame presenting that layer (decision 0039). The harness runs no
  scheduler, so a skip's successor arrives when a test offers the next photo (`photo_on` again).
- What a Frame presents (`presents`, decision 0039, the live map): the Player's Frame reports stating a photo
  presented on it, through the link store with the worker's `PresentingWakes`, so Central's web process hears
  Home's change as it does when deployed.

Central's clock is the registry's manual clock, set to the wall clock when the house is made: the
harness's Central stamps some facts with the database's clock (a recorded line, a link action) and
judges them against its own, so the two must be one timeline, as they are when deployed. A test
therefore never asserts a time of day, only that one is said.
"""
from __future__ import annotations

import asyncio
import itertools
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from uuid import UUID, uuid4

from operator_harness import operator_server
from support.devices import node_of, seed_device
from support.frame_media import seed_variant
from support.frames import frame_create
from support.house_time import UTC_HOUSE, set_house
from support.node_statements import DARK, black_port, link_commits, port_state
from support.output_answers import carried_out, report_judges
from support.photo_pools import fixture_connection, library_of, seed_pool, seed_source
from support.photo_pools import photo as library_photo
from support.pi_reboots import reboot_queue, run_queued
from support.position import save_position
from test_display_identity import NO_SERIAL
from test_registry import enroll, hello

from central.content_catalog.catalog import device_id_for_serial
from central.coordination import Coordinator
from central.db import ProcessTransactionClock
from central.fleet.node_bus_presence import record_hub_reachable_in, record_presence_in
from central.fleet.pi_reboot import REBOOT_ASKED_ACTION
from central.fleet.player_restart import PLAYER_RESTART_KINDS, RestartPlayerHandler
from central.infra.display_store import (
    REPORT_STREAM,
    REPORT_SUBJECT,
)
from central.infra.events import link_action_in
from central.infra.home_wakes import PresentingWakes
from central.infra.job_queue import pending_in
from central.infra.node_link_store import PgLinkStores
from central.infra.planning_outcome_store import PgPlanningOutcome
from central.infra.player_contact_store import closed_in, opened_in
from central.infra.power_store import PgPower
from central.infra.shown_history_store import PgShownHistory
from central.infra.transactions import PgTransactions
from central.kernel.job_types import RestartPlayer
from central.media_repository import MediaRepository
from central.photo_library.model import ContactRefused, SourceQuery, Unreachable, asset_identity
from central.planner import Diagnostic, Projection
from central.runtime import Contribution, Scene
from central.runtime_store import RuntimeStore
from central.wall_plan.order import PhotoShowing
from contracts.layers import (
    NodeFault,
    PlayerNote,
    PlayerRestartOutcome,
    PlayerRestartStep,
    PlayerWord,
    PortReason,
    StartStepName,
)
from contracts.models import Layer, Plan
from contracts.node_host_facts import HostFactsState, encode_host_facts_state
from contracts.node_impeded import IMPEDED_KEY, Impeded, ImpededFrames, encode_impeded
from contracts.node_link import STORE_LINES, Pipe
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_output import (
    Power,
    PowerResult,
    output_report_key,
)
from contracts.node_player import (
    APPS_LINE,
    PLAYER_STATE_KEY,
    PLAYER_STATE_RECORD,
    LastRestart,
    PlayerRestart,
    PlayerState,
    encode_player_state,
)
from contracts.node_ports import (
    DisplayState,
    PortState,
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from contracts.node_state import (
    FRAMES_KEY,
    HOST_FACTS_KEY,
    HOST_LINE,
    HOST_METRICS_KEY,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    PLAYER_LINE,
    FrameReport,
    FrameReports,
    NodeState,
    Presenting,
    StartStep,
    encode_frame_reports,
    encode_node_state,
)
from contracts.photo_crop import CENTRED, crop_window
from contracts.room_light import CentralWords
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

_EPOCH = "0123456789abcdef"
_SEQ = itertools.count(1)
_PLAYER_RECORDS = "RECORD_apps"
_BOOT = "11111111-2222-3333-4444-555555555555"
# The Player's runs in this boot of a Pi: the one it has, and the one a Restart starts.
RUN, NEXT_RUN = f"{_BOOT}.1", f"{_BOOT}.2"
ENROLLED_AGO = 3600.0


def off_thread(call, *args, **kwargs):
    """Run `call` off Playwright's thread, whose event loop is running (a link store's commit runs
    its own loop)."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(call, *args, **kwargs).result(30)


class RecordingRestarter:
    """The Pi's app broker as the worker's `RestartPlayer` job meets it (`PlayerRestarter`): it records
    each ask and answers `accepted`."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    async def restart(self, device_id: str, ask: PlayerRestart) -> PlayerRestartOutcome | None:
        self.asked.append((device_id, ask.request_id))
        return PlayerRestartOutcome.ACCEPTED


@dataclass(frozen=True)
class Pi:
    """One Pi of the house: its box, its Player's identity and its Frames by HDMI port."""
    serial: str
    device_id: str
    player: dict
    frames: dict[str, str]          # output id -> Frame id

    @property
    def handle(self) -> str:
        """The Node as the console names it: "Node <last six of its serial>" (players.js `nodeName`)."""
        return f"Node {self.serial[-6:]}"

    def output_of(self, frame_id: str) -> str:
        return next(output for output, each in self.frames.items() if each == frame_id)


class House:
    """The house over `registry`. Every method records one fact as its owner does."""

    def __init__(self, registry) -> None:
        self.registry, self.db = registry, registry.db
        registry.clock.wall = float(int(time.time()))        # one timeline with the database's clock
        self.times = ProcessTransactionClock(registry.clock)
        set_house(self.db, UTC_HOUSE)
        reboot_queue(self.db)                                # the reboot and restart routes queue a job
        self.broker = RecordingRestarter()
        self._x = 0.0
        self._photos: dict[str, object] = {}         # the fixture library's photos by label, all in one pool
        self._revisions = itertools.count(1)
        self._layers: dict[str, dict[str, Layer]] = {}   # each Player's offered layer per Frame (`photo_on`)
        # What each Pi's Player last stated of its Frames (`shows`) and what each Frame presents (`presents`),
        # so a statement of one Frame keeps what the others said.
        self._showing: dict[str, dict[str, bool]] = {}
        self._presenting: dict[str, Presenting | None] = {}
        self._home = PresentingWakes()                  # the worker's judge of the Player line, one per house

    # --- Equipment -------------------------------------------------------------------------------

    def pi(self, serial: str, *frames: tuple[str, str]) -> Pi:
        """A Pi whose box is `serial`, feeding each of `frames` (id, name) from HDMI-A-1, HDMI-A-2:
        bound, positioned, linked to Central's hub and read, with a picture on each bound port."""
        device_id = device_id_for_serial(serial)
        with self.db.transaction() as conn:
            seed_device(conn, device_id, serial)
        clock = self.registry.clock
        clock.wall -= ENROLLED_AGO                           # a Player that just enrolled may say nothing yet
        player = enroll(self.registry, device_id=device_id, count=2)[0]
        hello(self.registry, player)
        clock.wall += ENROLLED_AGO
        bound = {}
        for index, (frame_id, name) in enumerate(frames):
            output_id = f"HDMI-A-{index + 1}"
            self.frame(frame_id, name)
            self.registry.bind(frame_id, node_of(self.registry, player["player_id"]), output_id, expected_generation=0, by="console")
            save_position(self.registry, frame_id)
            bound[output_id] = frame_id
        with self.db.transaction() as conn:
            opened_in(conn, player["player_id"], player["authority_epoch"], self.registry.clock.utc())
            record_presence_in(conn, {device_id: True}, self.registry.clock.utc())
        pi = Pi(serial, device_id, player, bound)
        self.host_reports(pi)
        self.node_says(pi, _BOOT)
        self.player_says(pi, PlayerWord.RUNNING, RUN)
        for output_id in bound:
            self.port_says(pi, port_state(output_id))
        off_thread(asyncio.run, PgLinkStores(self.db).store(serial, Pipe.FLEET).reached(
            {**{state_stream(line): _EPOCH for line in (HOST_LINE, APPS_LINE)}, REPORT_STREAM: _EPOCH}))
        # The show link has read the Player's line too: only then do its Frame reports count.
        off_thread(asyncio.run, PgLinkStores(self.db).store(serial, Pipe.SHOW).reached(
            {state_stream(line.name): _EPOCH for line in STORE_LINES.values() if line.pipe is Pipe.SHOW}))
        if bound:
            self.plays(f"daily-{serial[-6:]}", *bound.values())
        return pi

    def plays(self, scene_id: str, *frame_ids: str) -> None:
        """A Scene shown now on `frame_ids`: a picture is to play on each (the Runtime's own fact;
        without it a Frame with no picture is dark on purpose, so Resting). Nothing plans it here
        (the harness runs no scheduler), so its Photo source is only a name."""
        runtime = Coordinator(self.db, self.registry.clock).runtime
        runtime.command("set_scene", Scene(scene_id=scene_id, loop=True, cycle_seconds=60, contributions=tuple(
            Contribution(target=f"frame:{frame_id}", kind="media", source_refs=("daily:1",))
            for frame_id in frame_ids)), by="console")
        runtime.command("activate", scene_id, f"now-{scene_id}", self.registry.clock.utc(), by="console")

    def tick(self) -> None:
        """One scheduler tick, as the scheduler would take it now (the harness runs none): the Runtime moves to
        now (a Run asked to finish ends), then the wall is planned."""
        Coordinator(self.db, self.registry.clock).advance()

    # --- A photo on a Frame (decision 0036, slice 3) -------------------------------------------------

    def library_has(self, *labels: str, gone: tuple[str, ...] = (), taken_at: float = 1_740_960_000.0) -> None:
        """The fixture library's one pool holds the photos `labels` (as well as those it held, each taken at
        `taken_at` unless it was already there), but `gone`."""
        for label in labels:
            self._photos.setdefault(label, library_photo(label, taken_at=taken_at))
        for label in gone:
            self._photos.pop(label, None)
        seed_pool(self.registry, "everyday:1", self._photos.values())

    def asset_of(self, label: str) -> str:
        """The photo `label`'s asset id, as the library names it."""
        photo = self._photos[label]
        return asset_identity(photo.connection_ref, photo.upstream_id, photo.revision)

    def hand_placed(self, pi: Pi, frame_id: str, label: str) -> str:
        """The photo `label` placed on `frame_id` by hand: a Scene naming it (its authored photos) shown now on the
        Frame, and the photo on screen in that Scene's Run. The layer's assignment id."""
        self.library_has(label)
        scene_id = f"placed-{frame_id}"
        runtime = Coordinator(self.db, self.registry.clock).runtime
        runtime.command("set_scene", Scene(scene_id=scene_id, loop=True, cycle_seconds=600, contributions=(
            Contribution(target=f"frame:{frame_id}", kind="media", asset_refs=(self.asset_of(label),)),)), by="console")
        runtime.command("activate", scene_id, f"now-{scene_id}", self.registry.clock.utc(), by="console")
        with self.db.read_snapshot() as conn:
            run_id = next(run.run_id for run in RuntimeStore.read_in(conn).project(self.registry.clock.utc()).runs
                          if run.scene_id == scene_id)
        return self.photo_on(pi, frame_id, label, run_id=run_id)

    def _variant(self, label: str):
        """The photo `label` in the fixture library's pool, and its made copy."""
        self.library_has(label)
        return seed_variant(self.registry, self.asset_of(label), "%064x" % abs(hash(label)))

    def photo_on(self, pi: Pi, frame_id: str, label: str, *, presented: bool = True, run_id: str = "run") -> str:
        """The photo `label` on `frame_id` from now, as a planning pass leaves it: its made copy, an offer to the
        Frame's Player (a newer revision, so it supersedes the one before) whose layer shows it for ten minutes,
        recorded as selected, and, `presented`, as the Player reported it on screen and states it presents it
        (`presents`); its other Frames keep the layers offered them. The layer's assignment id."""
        variant = self._variant(label)
        asset_id = variant.asset_id
        player_id, epoch = self.pi_player(pi)
        now, revision = self.registry.clock.utc(), next(self._revisions)
        binding = next(each for each in self.registry.bindings_for(player_id, epoch) if each.frame_id == frame_id)
        assignment = f"a-{frame_id}-{revision}"
        layer = Layer(assignment_id=assignment, run_id=run_id, output_id=binding.output_id, frame_id=frame_id,
                      binding_generation=binding.generation, start=now - 1, end=now + 600, media_origin=now - 1,
                      variant=variant, crop=CENTRED)
        shown = self._layers.setdefault(player_id, {})
        shown[frame_id] = layer                      # the Player's other Frames keep the photos they show
        plan = Plan(plan_id=f"plan-{revision}", revision=revision, player_id=player_id, authority_epoch=epoch,
                    issued_at=now - 1, valid_from=now - 1, valid_until=now + 600,
                    bindings=tuple(self.registry.bindings_for(player_id, epoch)), layers=tuple(shown.values()))
        repository = MediaRepository(self.db, self.registry.clock, times=self.times)
        with repository.transaction() as conn:
            Coordinator(self.db, self.registry.clock, media=repository)._offer(conn, plan, {each.assignment_id: "group" for each in plan.layers})
            history = PgShownHistory()
            history.record_selected_in(conn, (PhotoShowing(
                assignment_id=assignment, asset_id=asset_id, frame_id=frame_id, scene_id="everyday", pass_number=1,
                start=layer.start, end=layer.end, fade_in=0.0, after_end="leave_as_is"),), by="scheduler")
            if presented:
                assert history.record_presented_in(conn, assignment, now, by="node")
        if presented:
            self.presents(pi, frame_id, label, assignment=assignment)
        return assignment

    def presents(self, pi: Pi, frame_id: str, label: str | None, *, assignment: str | None = None) -> str | None:
        """The Player states that `frame_id` shows and presents the photo `label` (None: no photo) under the layer
        `assignment` (by default the one `photo_on` last offered there), since now, drawn centred at a 16:9 Frame's
        shape; its other Frames keep what they stated. The layer's assignment id."""
        if label is None:
            self._presenting[frame_id] = None
            assignment = None
        else:
            variant = self._variant(label)
            if assignment is None:
                assignment = self._layers[self.pi_player(pi)[0]][frame_id].assignment_id
            aspect = 16 / 9
            self._presenting[frame_id] = Presenting(
                assignment_id=assignment, asset_id=variant.asset_id, since=self.registry.clock.utc(),
                window=crop_window(CENTRED, variant.width, variant.height, aspect), aspect=aspect)
        self._showing.setdefault(pi.serial, {})[frame_id] = True
        self._state_frames(pi)
        return assignment

    @staticmethod
    def pi_player(pi: Pi) -> tuple[str, int]:
        """The Pi's Player and its authority epoch."""
        return pi.player["player_id"], pi.player["authority_epoch"]

    def position(self, frame_id: str) -> None:
        """The Frame's Position checked (its last setup step)."""
        save_position(self.registry, frame_id)

    def feeds(self, pi: Pi, frame_id: str, output_id: str = "HDMI-A-1") -> Pi:
        """`pi` as feeding `frame_id` too (bound by the test itself, so no Scene shows on it)."""
        return Pi(pi.serial, pi.device_id, pi.player, {**pi.frames, output_id: frame_id})

    def frame(self, frame_id: str, name: str) -> None:
        """A Frame on the wall, beside the last one; unbound until a Pi feeds it."""
        self.registry.create_frame(frame_create(frame_id, name=name, x_mm=self._x), by="console")
        self._x += 800.0

    # --- Central's own facts -----------------------------------------------------------------------

    def hub(self, reachable: bool = True) -> None:
        """Central's hub as FleetHub's last look found it, with the worker (whose task looks) running."""
        with self.db.transaction() as conn:
            record_hub_reachable_in(conn, reachable, times=self.times)
            conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")

    def silent(self, pi: Pi) -> None:
        """The Player's session socket closed now. It moves no Frame's word: its Node still states it."""
        with self.db.transaction() as conn:
            closed_in(conn, pi.player["player_id"], pi.player["authority_epoch"], self.registry.clock.utc())

    def unlinked(self, pi: Pi) -> None:
        """Central's hub no longer holds the Pi's link."""
        with self.db.transaction() as conn:
            record_presence_in(conn, {pi.device_id: False}, self.registry.clock.utc())

    def unreached(self, pi: Pi) -> None:
        """Central's hub no longer holds the Pi's fleet link, nor reads it."""
        self.unlinked(pi)
        off_thread(asyncio.run, PgLinkStores(self.db).store(pi.serial, Pipe.FLEET).unreached())

    def all_off(self) -> UUID:
        """All off: a power hold on every Frame there is now."""
        hold_id = uuid4()
        PgPower(self.db, times=self.times).all_off(hold_id, by="console")
        return hold_id

    def resume(self, *frame_ids: str) -> None:
        """Resume schedule on `frame_ids`: their holds end."""
        PgPower(self.db, times=self.times).resume_schedule(tuple(frame_ids), by="console")

    def reboot_asked(self, pi: Pi) -> None:
        """A reboot of the Pi asked and not yet run, as central/fleet/pi_reboot.py records the ask."""
        with self.db.transaction() as conn:
            link_action_in(conn, pi.device_id, Pipe.FLEET, REBOOT_ASKED_ACTION,
                           {"request_id": str(uuid4()), "reason": "console/home", "by": "console",
                            "boot": _BOOT, "version": None})

    def scene_reading(self, scene_id: str, source: str, *frame_ids: str) -> str:
        """A Scene of the fixture library connection's Photo source `source`, shown now on
        `frame_ids`. The connection's ref."""
        connection = fixture_connection(self.registry)
        with self.db.transaction() as conn:
            seed_source(conn, source, SourceQuery(connection_ref=connection))
        coordinator = Coordinator(self.db, self.registry.clock)
        coordinator.runtime.command("set_scene", Scene(scene_id=scene_id, loop=True, cycle_seconds=60, contributions=tuple(
            Contribution(target=f"frame:{frame_id}", kind="media", source_refs=(f"{source}:1",))
            for frame_id in frame_ids)), by="console")
        coordinator.runtime.command("activate", scene_id, f"now-{scene_id}", self.registry.clock.utc(), by="console")
        return connection

    def planned(self, *issues: Diagnostic) -> None:
        """What Central's last planning pass could not do (nothing plans here)."""
        now = self.registry.clock.utc()
        with self.db.transaction() as conn:
            PgPlanningOutcome(self.times).record_in(conn, Projection(
                now=now, horizon_end=now, valid_until=now, players=(), acquisitions=(), diagnostics=issues, selections=()))

    def library_unreachable(self, connection: str) -> None:
        """The library connection's newest contact was refused: Immich did not answer."""
        library = library_of(self.registry)
        assert library.record_contact(library.begin_contact(connection), ContactRefused(problem=Unreachable()))

    # --- What a Pi says, through Central's link store ------------------------------------------------

    def _commit(self, pi: Pi, pipe: Pipe, stream: str, subject: str, value: bytes, judges=None) -> None:
        token = Token(_EPOCH, next(_SEQ))
        off_thread(link_commits, self.db, pi.serial, pipe, stream, Batch((Read(token, subject, {}, value),), token, False),
                   judges or {})

    def shows(self, pi: Pi, **showing: bool) -> None:
        """The Player's Frame reports: each of the Pi's Frames showing its picture, but those
        named False (`shows(pi, hall=False)`); one that shows keeps what it presents (`presents`)."""
        self._showing[pi.serial] = {frame_id: showing.get(frame_id, True) for frame_id in pi.frames.values()}
        self._state_frames(pi)

    def _state_frames(self, pi: Pi) -> None:
        """The Player's Frame reports of each of the Pi's Frames it has stated (`shows`, `presents`)."""
        with self.db.transaction() as conn:
            generations = {row["id"]: row["generation"] for row in conn.execute(
                "SELECT id, generation FROM frames WHERE id = ANY(%s)", (list(pi.frames.values()),)).fetchall()}
        stated = self._showing.get(pi.serial, {})
        self.reports(pi, *(
            FrameReport(frame_id=frame_id, generation=generations[frame_id], output_id=output_id,
                        showing=stated[frame_id], light_lux=None,
                        presenting=self._presenting.get(frame_id) if stated[frame_id] else None)
            for output_id, frame_id in pi.frames.items() if frame_id in stated))

    def reports(self, pi: Pi, *reports: FrameReport) -> None:
        """The Player's Frame reports as given, judged as the worker judges them (Home hears what is presented)."""
        stream = state_stream(PLAYER_LINE)
        self._commit(pi, Pipe.SHOW, stream, state_prefix(PLAYER_LINE) + FRAMES_KEY,
                     encode_frame_reports(FrameReports(frames=reports)), {stream: self._home})

    def impeded(self, pi: Pi, frame_id: str, light: str) -> None:
        """The Player says that Central's doubt of the room light `light` blacks the Frame."""
        self._commit(pi, Pipe.SHOW, state_stream(PLAYER_LINE), state_prefix(PLAYER_LINE) + IMPEDED_KEY, encode_impeded(
            ImpededFrames(frames=(Impeded(frame_id=frame_id, output_id=pi.output_of(frame_id), grant_id=str(uuid4()),
                                          lights=(light,), words=CentralWords(line1="In doubt", line2="See Home")),))))

    def verdict(self, pi: Pi, **dark: str) -> None:
        """What the Pi states that makes each named Frame dark with that code of the Player or its port
        (`verdict(pi, hall="app_absent")`, support/node_statements.py `DARK`); with none named, a picture
        on every port, the Player left as it stated itself. A stopped or frozen Player is the fault of
        every Frame of the Pi: the ports not named keep what they stated."""
        players = [DARK[code][0] for code in dark.values() if DARK[code][0].wrong_since is not None]
        for player in players:
            self.player_says(pi, player.state, player.run, notes=player.notes, why_stopped=player.why_stopped,
                             wrong_since=player.wrong_since)
        for output_id, frame_id in pi.frames.items():
            if frame_id in dark:
                reason = DARK[dark[frame_id]][1]
                assert reason is None or isinstance(reason, PortReason), "a Frame's own reason is its report's (`shows`)"
                state = black_port(output_id, why_nothing=reason)
            elif players:
                continue
            else:
                state = port_state(output_id)
            self.port_says(pi, state)

    def port_says(self, pi: Pi, state: PortState) -> None:
        """One HDMI port as its Node states it (support/node_statements.py `port_state`, `port_out`)."""
        self._commit(pi, Pipe.FLEET, REPORT_STREAM, REPORT_SUBJECT + port_state_key(state.output_id), encode_port_state(state))

    def display_says(self, pi: Pi, state: DisplayState) -> None:
        """The Display on one port as its Node states it."""
        self._commit(pi, Pipe.FLEET, REPORT_STREAM, REPORT_SUBJECT + display_state_key(state.output_id),
                     encode_display_state(state))

    def host_reports(self, pi: Pi, *, throttled: bool = False) -> None:
        """The Pi's host metrics on its host line: cool and at full speed, or `throttled` now."""
        state = HostMetricsState((HostMetricV2("throttled_now", int(throttled), "boolean"),
                                  HostMetricV2("soc_temperature", 91 if throttled else 48, "celsius")))
        self._commit(pi, Pipe.FLEET, state_stream(HOST_LINE), state_prefix(HOST_LINE) + HOST_METRICS_KEY,
                     encode_host_metrics_state(state))

    def display_answers(self, pi: Pi, frame_id: str, result: PowerResult, power: Power) -> None:
        """The Pi's Output report for the Frame's standing Output document: what it carries out
        (`power`, by the timetable the document holds) and how the display answered (`result`)."""
        output_id = pi.output_of(frame_id)
        report = off_thread(asyncio.run, carried_out(self.db, pi.serial, output_id, NO_SERIAL, result, power))
        self._commit(pi, Pipe.FLEET, REPORT_STREAM, REPORT_SUBJECT + output_report_key(output_id), report, report_judges())

    # --- Reboot the Pi against the fake Pi --------------------------------------------------------------

    def run_reboot(self, pi: Pi, *, delivered: bool = True) -> str:
        """The worker runs the Pi's one queued `RebootPi` with the real handler (the Pi's host
        answers `delivered`), then finishes the job. The request's id."""
        return run_queued(self.db, pi.device_id, delivered=delivered).request_id

    def host_starts(self, pi: Pi) -> None:
        """The Node started (again): it states another boot."""
        self.node_says(pi, str(uuid4()))

    def node_says(self, pi: Pi, boot: str = _BOOT, *, start: StartStep = StartStep(step=StartStepName.DONE, failed=None),
                  wrong: tuple[NodeFault, ...] = ()) -> None:
        """The Node's statement of itself (nothing wrong unless given) as its line carries it: a record,
        and the key."""
        value = encode_node_state(NodeState(serial=pi.serial, version="v1.4.2", boot=boot, kind="Raspberry Pi 5",
                                            start=start, wrong=wrong))
        self._commit(pi, Pipe.FLEET, "RECORD_host", f"{HOST_LINE}.{HOST_NODE_RECORD}", value)
        self._commit(pi, Pipe.FLEET, state_stream(HOST_LINE), state_prefix(HOST_LINE) + HOST_NODE_KEY, value)

    def host_facts(self, pi: Pi, address: str) -> None:
        """The Node's network address, as its host line states it."""
        self._commit(pi, Pipe.FLEET, state_stream(HOST_LINE), state_prefix(HOST_LINE) + HOST_FACTS_KEY,
                     encode_host_facts_state(HostFactsState(
                         kernel_release=None, interface=None, link_state=None, address=address, base_tag=None,
                         reset_cause=None, wall_clock=None, boot=None)))

    # --- The Player, and its Restart against the fake Pi -----------------------------------------------

    def player_says(self, pi: Pi, word: PlayerWord, run: str | None, restart: LastRestart | None = None,
                    notes: tuple[PlayerNote, ...] = (), **more) -> None:
        """The Player's statement as its line carries it: a record of the change, and the key."""
        value = encode_player_state(PlayerState(state=word, boot=_BOOT, run=run, version="1.4.2", notes=notes,
                                                last_restart=restart, **more))
        self._commit(pi, Pipe.FLEET, _PLAYER_RECORDS, f"{APPS_LINE}.{PLAYER_STATE_RECORD}", value)
        self._commit(pi, Pipe.FLEET, state_stream(APPS_LINE), state_prefix(APPS_LINE) + PLAYER_STATE_KEY, value)

    def run_restart(self, pi: Pi) -> str:
        """The worker runs the Pi's one queued `RestartPlayer` with the real handler (the broker
        answers `accepted`), then finishes the job. The request's id."""
        with self.db.transaction() as conn:
            [(job, status)] = pending_in(conn, RestartPlayer(request_id="x", device_id=pi.device_id, by="central",
                                                             boot=_BOOT, run=""))
        assert status == "todo"
        off_thread(asyncio.run, RestartPlayerHandler(self.broker, PgTransactions(self.db)).handle(job))
        with self.db.transaction() as conn:
            conn.execute("UPDATE procrastinate_jobs SET status='succeeded' WHERE status='todo' "
                         "AND args->>'request_id'=%s", (job.request_id,))
        return job.request_id

    def restart_reaches(self, pi: Pi, request_id: str, step: PlayerRestartStep) -> None:
        """The Restart `request_id` got to `step`: the old run stopped, the new one starting up, or it
        ended there (`could_not_stop`: the old run runs on)."""
        started, unstopped = step is PlayerRestartStep.STARTED, step is PlayerRestartStep.COULD_NOT_STOP
        word = (PlayerWord.RUNNING if unstopped else PlayerWord.STOPPED if step is PlayerRestartStep.COULD_NOT_START
                else PlayerWord.STARTING_UP)
        self.player_says(pi, word, RUN if unstopped else NEXT_RUN if started else None,
                         LastRestart(request_id=request_id, step=step, new_run=NEXT_RUN if started else None))

    def age_restart(self, pi: Pi, request_id: str, seconds: float) -> None:
        """The Restart `request_id` was asked `seconds` earlier than it was."""
        with self.db.transaction() as conn:
            assert conn.execute("UPDATE events SET recorded_at=recorded_at-%s WHERE kind='link-action' AND device_id=%s "
                                "AND body->>'kind'=%s AND body->'body'->>'request_id'=%s",
                                (seconds, pi.device_id, PLAYER_RESTART_KINDS.asked, request_id)).rowcount == 1

    def restart_done(self, pi: Pi, request_id: str) -> None:
        """The run the Restart started answers."""
        self.player_says(pi, PlayerWord.RUNNING, NEXT_RUN, LastRestart(
            request_id=request_id, step=PlayerRestartStep.STARTED, new_run=NEXT_RUN))


@contextmanager
def home_server(registry):
    """Central on the browser harness with a `House` to furnish: yields `(origin, house)`. The
    server is up first, so a Pi made in the block keeps the open socket Central hears it by."""
    house = House(registry)
    with operator_server(registry.db, registry.clock) as origin:
        yield origin, house
