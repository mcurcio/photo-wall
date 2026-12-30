"""The live map, end to end (decision 0039, roadmap 3b-ii): the Player states the photo it presents on its own
line, Central's worker records it and wakes Home, and Central serves it on Home with its thumbnail from Central's
own origin.

Through each side's own composition: a Node on the shipped configuration; the Player started on that Node (its
line on the bus) drawing on a recording renderer, its Central the Player tests' fake (it is Immich-unaware and
the photo bytes are not the point); the app broker's and the display controller's own sessions stating the Player
Running and the port connected; the worker as `media.worker` composes it, its links recording every line; and
Central's app under uvicorn answering Home, its changes stream and the thumbnail.

The Player draws three photos stacked one over the next (the copies are PNG, never opaque, so each lower one can
still be seen): the one presented is always the topmost.

Mutation probes: make `presented` pick the bottom-most visible layer -> the first test never sees a-2; serve
`presenting.asset_id` as the Immich asset id in Home's document -> the second test's ids and thumbnail fail; drop
`PresentingWakes` from `record_judges` and from the web process's mirror (central/app.py `heard`) -> the third test
hears no event.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
from integration.bus_servers import hub_server, node_server, until
from integration.home_assistant_rig import CentralOrigin
from integration.room_light_rig import Worker
from runtime_fakes import PrepareMediaStub, apply_procrastinate_schema
from support.devices import node_of, seed_device
from support.node_statements import player_state, port_state
from support.photo_pools import library_of
from support.position import save_position
from test_executor import binding, layer, media
from test_library_thumbnails import FakeOrigin
from test_player_service import close, rig
from test_registry import ADMIN, enroll, frame, hello

import central.node_bus_wiring as wiring
from appliance.apps.bus import BusPlayerLine, apps_session
from appliance.apps.restart import RestartAsks
from appliance.display_host.bus import BusLayerSink, display_session
from central.content_catalog.catalog import device_id_for_serial
from central.content_wiring import build_job_runtime
from central.fleet.pi_reboot import NoHubReboot
from central.fleet.player_restart import NoHubPlayerRestart
from central.frame_status.views import FramePlace, HomeView
from central.home_routes import HOME, HOME_CHANGE_EVENT, HOME_CHANGES
from central.infra.home_wakes import PresentingWakes
from central.infra.turn import Turn
from central.kernel.job_types import FetchLibraryThumbnail
from central.library_routes import LIBRARY_THUMBNAIL
from central.node_bus_wiring import HUB_CONFIG_ENV, HUB_URL_ENV
from central.photo_library.model import InPool, LibraryAsset, SourceQuery
from central.photo_library.ports import CheckStep
from central.photo_library.views import ConnectionWrite
from contracts.node_state import (
    FRAMES_KEY,
    PLAYER_LINE,
    FrameReports,
    Presenting,
    decode_frame_reports,
)
from nodeapi.buffers import state_prefix

SERIAL = "serial-presenting"
OUTPUT, FRAME = "HDMI-A-1", "hall"
IMMICH = "http://immich.invalid"
FIRST_SECONDS = 30   # the worker reaches the hub, the Node links and its lines are first read
SECONDS = 10
AUTH = {"Authorization": "Bearer " + ADMIN}
_FRAMES = state_prefix(PLAYER_LINE) + FRAMES_KEY


class CountedWakes(PresentingWakes):
    """The worker's `PresentingWakes`, counting the `frames` values each commit took: the Player line's
    values of that key past the link's cursor (the link store hands a judge only the Reads its commit took,
    never a repeat), and the last one."""
    stored = 0
    last: FrameReports | None = None

    def judge_in(self, conn, device_id, stream, items) -> None:
        for item in items:
            if item.subject == _FRAMES:
                CountedWakes.stored += 1
                CountedWakes.last = decode_frame_reports(item.data)
        super().judge_in(conn, device_id, stream, items)


def _pool_photos(registry, count: int) -> list[str]:
    """`count` photos of a wanted pool of a connection at an Immich address, as the library's check leaves
    them; their asset ids (Photo Wall's own)."""
    library = library_of(registry)
    ref = library.add_connection(ConnectionWrite(name="Home", url=IMMICH, key="PUBLIC-FIXTURE-KEY-1234"),
                                 by="console")
    query = SourceQuery(connection_ref=ref)
    library.create_draft(query, None, by="console")
    photos = [LibraryAsset(connection_ref=ref, upstream_id=str(uuid.UUID(int=number + 1)), revision=f"{number + 1:040x}",
                           kind="image", taken_at=100.0 + number, width=4000, height=3000) for number in range(count)]
    lease = library.begin_check(query.pool_key())
    assert library.record_step(lease, CheckStep(progress={"page": 1}, entries=tuple(InPool(asset=each) for each in photos),
                                                seen_so_far=count))
    return [each.asset_id for each in photos]


@dataclass
class Wall:
    """The running rig: Central's origin, the Player and its turn, the photos it presents by layer."""
    central: CentralOrigin
    service: object
    turn: Callable[[], None]
    assets: dict[str, str]           # layer -> asset id

    def home(self) -> HomeView:
        return HomeView.model_validate(self.central.call("GET", HOME).json())

    def hall(self) -> FramePlace:
        return next(place for wall in self.home().walls for place in wall.frames if place.frame_id == FRAME)

    async def recorded(self) -> None:
        """Central has recorded the Player's report as it stands, its light drawn (the room-lights document
        reached it): from here the light holds still."""
        async def caught_up():
            self.turn()
            reports = self.service.frame_reports()
            return reports.frames[0].light_lux is not None and CountedWakes.last == reports
        await until(caught_up, SECONDS, "Central records the Player's report with its light drawn")

    def stated(self) -> Presenting | None:
        (report,) = self.service.frame_reports().frames
        return report.presenting

    async def presents(self, assignment_id: str) -> FramePlace:
        """The Player draws on until Home serves it presenting `assignment_id`."""
        last = []

        async def served():
            self.turn()
            hall = await asyncio.to_thread(self.hall)
            last[:] = [hall, self.stated()]
            return hall if hall.presenting is not None and hall.presenting.assignment_id == assignment_id else None
        try:
            return await until(served, FIRST_SECONDS, f"Home serves {assignment_id} presented")
        except AssertionError as error:
            raise AssertionError(f"Home served {last[0]!r}; the Player states {last[1]!r}") from error


@asynccontextmanager
async def _wall(registry, tmp_path, monkeypatch) -> AsyncIterator[Wall]:
    root = tmp_path / "cache"
    root.mkdir()
    monkeypatch.setenv("PHOTO_WALL_CACHE_ROOT", str(root))
    monkeypatch.setattr(wiring, "PresentingWakes", CountedWakes)
    database = registry.db
    apply_procrastinate_schema(database.dsn)
    device = device_id_for_serial(SERIAL)
    with database.transaction() as conn:   # the Node's device, as its boot offer records it
        seed_device(conn, device, SERIAL)
        # The worker's job runtime beats as the deployed one does (the rig's runtime only waits).
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    player = enroll(registry, device_id=device)[0]
    hello(registry, player)
    frame(registry, FRAME)
    registry.bind(FRAME, node_of(registry, player["player_id"]), OUTPUT, expected_generation=0, by="console")
    save_position(registry, FRAME)
    assets = dict(zip(("a-1", "a-2", "a-3"), _pool_photos(registry, 3), strict=True))

    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    env = {HUB_URL_ENV: hub.client_url, HUB_CONFIG_ENV: str(tmp_path / "worker-hub.json")}
    central = CentralOrigin(database, registry.clock, hub, cache_root=root)
    apps = apps_session("sha256:apps-test", RestartAsks(None, boot=player_state().boot), url=node.client_url)
    display = display_session("sha256:display-test", url=node.client_url)
    stoppers: list[Callable] = []
    try:
        await asyncio.to_thread(hub.start)
        await asyncio.to_thread(node.start)
        await asyncio.to_thread(central.start)
        stoppers.append(lambda: asyncio.to_thread(central.stop))
        worker = Worker(database.dsn, env)
        worker.start()
        stoppers.append(worker.stop)
        for session in (apps, display):              # the broker and the controller state the Player and the port
            session.start()
            stoppers.append(lambda session=session: asyncio.to_thread(session.stop))
        BusPlayerLine(apps).state(player_state())
        BusLayerSink(display).put_port(port_state(OUTPUT))

        (tmp_path / "player").mkdir()
        service, server = await rig(tmp_path / "player", node_bus_url=node.client_url)
        stoppers.append(lambda: close(service))
        stoppers.append(lambda: asyncio.to_thread(service.stop))
        # Three photos, each stacked over the one before: the one presented is always the topmost.
        layers = tuple(layer(key, output=OUTPUT, frame=FRAME, data=server.data, start=start, end=290, priority=index,
                             awaits_grant=False,
                             variant=media(server.data).model_copy(update={"asset_id": assets[key]}))
                       for index, (key, start) in enumerate((("a-1", 100), ("a-2", 150), ("a-3", 200))))
        server.offer(bindings=(binding(OUTPUT, FRAME),), configuration_revision=2, revision=2, layers=layers)
        await server.push(service)
        service._feedback()
        for job in tuple(service._jobs):
            assert await service.download(job)
        service._feedback()
        service.start_node_bus()
        yield Wall(central, service, service.tick_main, assets)
    finally:
        while stoppers:
            await stoppers.pop()()
        node.stop()
        hub.stop()


def test_the_player_states_the_photo_it_presents_and_central_serves_it(registry, tmp_path, monkeypatch):
    """Home serves the Player's statement verbatim, and follows it photo by photo; each change is one
    `frames` value the worker's link takes (the light held still), and none while the photo stays."""
    async def scenario() -> None:
        async with _wall(registry, tmp_path, monkeypatch) as wall:
            hall = await wall.presents("a-1")
            stated = wall.stated()
            assert hall.presenting == stated and stated.asset_id == wall.assets["a-1"]
            assert hall.status.word == "showing"
            await wall.recorded()
            stored = CountedWakes.stored
            for _ in range(10):                      # the same photo drawn on many turns: nothing written
                wall.service.clock.advance(1)
                wall.turn()
            await asyncio.sleep(1)
            assert CountedWakes.stored == stored
            for assignment_id, at in (("a-2", 151), ("a-3", 201)):
                wall.service.clock.advance(at - wall.service.clock.utc())
                hall = await wall.presents(assignment_id)
                assert hall.presenting == wall.stated() and hall.presenting.asset_id == wall.assets[assignment_id]
            assert CountedWakes.stored == stored + 2
    asyncio.run(scenario())


def test_home_names_only_centrals_thumbnail_of_the_presented_photo(registry, tmp_path, monkeypatch):
    """The browser gets Photo Wall's own id and Central's picture of it: Home's document carries no address at
    all, and the thumbnail is served from Central's origin with no redirect."""
    async def scenario() -> None:
        async with _wall(registry, tmp_path, monkeypatch) as wall:
            hall = await wall.presents("a-1")
            document = wall.central.call("GET", HOME).text
            assert "http" not in document and "immich" not in document.lower()
            asset_id = hall.presenting.asset_id
            assert asset_id == wall.assets["a-1"]
            path = LIBRARY_THUMBNAIL.format(asset_id=asset_id)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{wall.central.port}", trust_env=False,
                                         timeout=10, follow_redirects=False) as client:
                cold = await client.get(path, headers={**AUTH, "Sec-Fetch-Site": "same-origin"})
                assert cold.status_code == 503 and "location" not in cold.headers   # Central fetches it first
                runtime = build_job_runtime(registry.db, registry.clock, cache_root=tmp_path / "cache", env={},
                                            thumbnails=FakeOrigin(), media_maker=PrepareMediaStub(),
                                            reboot=NoHubReboot(), player_restart=NoHubPlayerRestart())
                assert await runtime._executor.execute(FetchLibraryThumbnail(asset_id=asset_id), Turn()) == "ok"
                served = await client.get(path, headers={**AUTH, "Sec-Fetch-Site": "same-origin"})
            assert served.status_code == 200 and served.headers["content-type"] == "image/jpeg"
            assert "location" not in served.headers
            assert not any("immich" in value.lower() or "http" in value.lower() for value in served.headers.values())
    asyncio.run(scenario())


def test_a_new_presented_photo_reaches_the_changes_stream(registry, tmp_path, monkeypatch):
    """A stream opened on Central's app hears `home` once the Player presents the next photo: the worker's
    commit of the Player's statement notified Home, with no read of Home in between."""
    async def scenario() -> None:
        async with _wall(registry, tmp_path, monkeypatch) as wall:
            await wall.presents("a-1")
            lines: asyncio.Queue[str] = asyncio.Queue()

            async def listen() -> None:
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{wall.central.port}", trust_env=False,
                                             timeout=None) as client:
                    async with client.stream("GET", HOME_CHANGES, headers=AUTH) as stream:
                        assert stream.status_code == 200
                        async for line in stream.aiter_lines():
                            await lines.put(line)
            listening = asyncio.create_task(listen())
            try:
                assert (await asyncio.wait_for(lines.get(), SECONDS)).startswith("retry:")
                while not lines.empty():
                    await lines.get()
                wall.service.clock.advance(151 - wall.service.clock.utc())
                wall.turn()
                assert wall.stated().assignment_id == "a-2"

                async def heard() -> bool:
                    while not lines.empty():
                        if await lines.get() == f"event: {HOME_CHANGE_EVENT}":
                            return True
                    return False
                await until(heard, SECONDS, "the changes stream sends `home`")
            finally:
                listening.cancel()
                await asyncio.gather(listening, return_exceptions=True)
            assert json.loads(wall.central.call("GET", HOME).text)["walls"][0]["frames"][0]["presenting"][
                "assignment_id"] == "a-2"
    asyncio.run(scenario())
