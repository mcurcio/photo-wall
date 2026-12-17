"""What a Node states, and whether Central reaches it, wakes Central's scheduler in the commit that stored it
(central/infra/node_statement_wakes.py), so the kept row of a Frame's word follows the statement, not the
next idle tick; and nothing that says the same wakes anybody.

Bench finding: the word was kept up to 60 s late, and until then every read of Home composed another since.

Mutation probes: drop the `light_lux` comparison (compare the whole value) -> a light that moved wakes; notify on a
connection of its own, outside the transaction -> a rolled-back commit wakes; the scheduler left on the Player's
channel alone -> the kept row waits for the idle tick; a statement on the Player's channel -> its sockets wake;
`StatementWakes` out of the worker's wiring -> no statement wakes.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping
from contextlib import contextmanager

import psycopg
import pytest
from fastapi.testclient import TestClient
from support.devices import node_of, seed_device
from support.node_statements import (
    PORT,
    display_state,
    frame_report,
    node_state,
    on_the_hub,
    player_state,
    port_out,
    port_state,
    read_by_central,
    says,
)
from support.position import save_position
from test_registry import ADMIN, enroll, frame, hello

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.db import DatabaseTransactionClock
from central.fleet.node_bus_presence import record_hub_reachable_in, record_presence_in
from central.home_routes import HOME
from central.infra.display_store import DisplayWakes
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.node_link_store import AllJudges, PgLinkStores, RecordJudge
from central.infra.node_statement_wakes import (
    NODE_STATEMENTS_CHANNEL,
    StatementWakes,
)
from central.infra.room_light_store import PgRoomLights
from central.node_bus_wiring import record_judges
from contracts.layers import PlayerReason
from contracts.node_impeded import IMPEDED_KEY, ImpededFrames, encode_impeded
from contracts.node_link import STORE_LINES, Pipe
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, encode_player_state
from contracts.node_ports import (
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from contracts.node_state import (
    FRAMES_KEY,
    HOST_LINE,
    HOST_METRICS_KEY,
    HOST_NODE_KEY,
    PLAYER_LINE,
    FrameReport,
    FrameReports,
    Presenting,
    encode_frame_reports,
    encode_node_state,
)
from nodeapi.buffers import KV_OPERATION_HEADER, state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read

pytestmark = pytest.mark.db

SERIAL = "10000000d4a3e136"
DEVICE = device_id_for_serial(SERIAL)
OPERATOR = {"Authorization": "Bearer " + ADMIN}
FRAMES = (PLAYER_LINE, FRAMES_KEY)


class Heard:
    """One LISTEN on the statements' channel."""

    def __init__(self, dsn: str) -> None:
        self._conn = psycopg.connect(dsn, autocommit=True)
        self._conn.execute(f'LISTEN "{NODE_STATEMENTS_CHANNEL}"')

    def since(self) -> int:
        """How many NOTIFYs came since the last look."""
        return len(list(self._conn.notifies(timeout=.2)))

    def close(self) -> None:
        self._conn.close()


@pytest.fixture
def heard(registry):
    listening = Heard(registry.db.dsn)
    yield listening
    listening.close()


@pytest.fixture
def node(registry):
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)


def _judges(registry) -> Mapping[str, RecordJudge]:
    """Central's judges, as its worker wires them."""
    return record_judges(DisplayWakes(), PgRoomLights(registry.db, PgHouseLock()))


def _frames(*reports: FrameReport) -> bytes:
    return encode_frame_reports(FrameReports(frames=reports))


SHOWS = frame_report("hall")


@pytest.mark.parametrize(("line", "key", "value"), [
    (HOST_LINE, HOST_NODE_KEY, encode_node_state(node_state(SERIAL))),
    (APPS_LINE, PLAYER_STATE_KEY, encode_player_state(player_state())),
    ("display", port_state_key(PORT), encode_port_state(port_state())),
    ("display", display_state_key("HDMI-A-2"), encode_display_state(display_state("HDMI-A-2"))),
    (PLAYER_LINE, FRAMES_KEY, _frames(SHOWS)),
    (PLAYER_LINE, IMPEDED_KEY, encode_impeded(ImpededFrames(frames=()))),
])
def test_each_statement_a_frames_word_is_composed_from_wakes_once(registry, node, heard, line, key, value):
    says(registry, SERIAL, line, key, value, _judges(registry))
    assert heard.since() == 1


def test_a_nodes_measurements_facts_pictures_and_light_meter_wake_nobody(registry, node, heard):
    metrics = encode_host_metrics_state(HostMetricsState((HostMetricV2("soc_temperature", 61, "celsius"),)))
    judges = _judges(registry)
    for line, key in ((HOST_LINE, HOST_METRICS_KEY), (HOST_LINE, "facts"), (HOST_LINE, "light-sensor"), (HOST_LINE, "birth"),
                      ("display", "picture-HDMI-A-1"), ("display", "output-HDMI-A-1"), (PLAYER_LINE, "room-lights-drawn")):
        says(registry, SERIAL, line, key, metrics, judges)
    assert heard.since() == 0


@pytest.mark.parametrize("changed", [
    {"showing": False}, {"generation": 2}, {"output_id": "HDMI-A-2"}, {"continuing_since": 900.0},
    {"showing": False, "not_drawn": PlayerReason.NO_PLAN}])
def test_a_frame_report_wakes_by_what_it_says_never_by_the_light_on_the_wall(registry, node, heard, changed):
    judges = _judges(registry)
    says(registry, SERIAL, *FRAMES, _frames(frame_report("hall", light_lux=40.0)), judges)
    assert heard.since() == 1                       # nothing kept of it yet
    for lux in (41.0, 180.5, None):
        says(registry, SERIAL, *FRAMES, _frames(frame_report("hall", light_lux=lux)), judges)
    assert heard.since() == 0
    moved = frame_report("hall", **changed)
    says(registry, SERIAL, *FRAMES, _frames(moved), judges)
    assert heard.since() == 1
    if moved.continuing_since is not None:          # since when it continues moves no word by itself
        says(registry, SERIAL, *FRAMES, _frames(frame_report("hall", continuing_since=960.0)), judges)
        assert heard.since() == 0
    says(registry, SERIAL, *FRAMES, b"not a report", judges)
    assert heard.since() == 1
    says(registry, SERIAL, *FRAMES, _frames(moved), judges)
    assert heard.since() == 1                       # nothing is kept beside one that could not be read


def test_a_presented_change_alone_wakes_no_scheduler(registry, node, heard):
    """Decision 0039: the photo a Frame presents is Home's to hear (central/infra/home_wakes.py), never the
    scheduler's: no word is composed from it. Mutation probe: add `presenting` to `StatementWakes`' projection."""
    judges = _judges(registry)

    def presents(assignment_id: str) -> bytes:
        return _frames(frame_report("hall", presenting=Presenting(
            assignment_id=assignment_id, asset_id="photo-" + assignment_id, since=900.0, window=(0, 0, 1, 1),
            aspect=16 / 9)))
    says(registry, SERIAL, *FRAMES, presents("a-1"), judges)
    assert heard.since() == 1                       # nothing kept of it yet
    for assignment_id in ("a-2", "a-3"):
        says(registry, SERIAL, *FRAMES, presents(assignment_id), judges)
    assert heard.since() == 0


def test_a_dark_frame_whose_reason_alone_changes_wakes_once(registry, node, heard):
    """The photo has not arrived, then it cannot be drawn: the Frame stays dark, and its cause moves."""
    judges = _judges(registry)
    says(registry, SERIAL, *FRAMES, _frames(frame_report("hall", showing=False, not_drawn=PlayerReason.PHOTO_NOT_ARRIVED)),
         judges)
    assert heard.since() == 1
    says(registry, SERIAL, *FRAMES,
         _frames(frame_report("hall", showing=False, not_drawn=PlayerReason.PHOTO_CANNOT_BE_DRAWN)), judges)
    assert heard.since() == 1


def test_a_commit_that_is_rolled_back_wakes_nobody_and_its_retry_does(registry, node, heard):
    """The memory of the last value only keeps quiet: it never swallows the wake of a commit tried again."""
    class Fails:
        failing = True

        def judge_in(self, conn, device_id, stream, items) -> None:
            if self.failing:
                raise RuntimeError("a later judge")

    fails, stream = Fails(), state_stream(PLAYER_LINE)
    store = PgLinkStores(registry.db, {stream: AllJudges(StatementWakes(), fails)}).store(
        SERIAL, STORE_LINES[PLAYER_LINE].pipe)
    token = Token("epoch", 7)
    batch = Batch((Read(token, state_prefix(PLAYER_LINE) + FRAMES_KEY, {}, _frames(SHOWS)),), token, False)
    with pytest.raises(RuntimeError):
        asyncio.run(store.commit(stream, batch))
    assert heard.since() == 0
    fails.failing = False
    asyncio.run(store.commit(stream, batch))
    assert heard.since() == 1
    asyncio.run(store.commit(stream, batch))        # a repeat is not judged again
    assert heard.since() == 0


def test_a_removed_frames_value_wakes(registry, node, heard):
    stream = state_stream(PLAYER_LINE)
    store = PgLinkStores(registry.db, _judges(registry)).store(SERIAL, STORE_LINES[PLAYER_LINE].pipe)
    subject = state_prefix(PLAYER_LINE) + FRAMES_KEY
    for seq, headers, data in ((1, {}, _frames(SHOWS)), (2, {KV_OPERATION_HEADER: "DEL"}, b"")):
        token = Token("epoch", seq)
        asyncio.run(store.commit(stream, Batch((Read(token, subject, headers, data),), token, False)))
        assert heard.since() == 1


def test_whether_central_reaches_a_node_wakes_only_when_it_changed(registry, node, heard):
    """The hub's answer, the leaf it holds, and the pipe read whole, each where it is written."""
    def look(*, linked: bool = True, reachable: bool = True) -> int:
        with registry.db.transaction() as conn:
            record_presence_in(conn, {DEVICE: linked}, 900.0)
        presence = heard.since()
        with registry.db.transaction() as conn:
            record_hub_reachable_in(conn, reachable, times=DatabaseTransactionClock())
        return presence + heard.since()
    assert (look(), look(), look(linked=False), look(linked=False)) == (2, 0, 1, 0)
    assert (look(linked=False, reachable=False), look(linked=False, reachable=False)) == (1, 0)
    fleet = PgLinkStores(registry.db).store(SERIAL, Pipe.FLEET)
    epochs = {state_stream(line.name): "epoch" for line in STORE_LINES.values() if line.pipe is Pipe.FLEET}
    asyncio.run(fleet.reached(epochs))
    assert heard.since() == 1
    asyncio.run(fleet.reached(epochs))
    assert heard.since() == 0
    says(registry, SERIAL, APPS_LINE, PLAYER_STATE_KEY, encode_player_state(player_state()))
    asyncio.run(fleet.reached({stream: "another start" for stream in epochs}))
    assert heard.since() == 0     # what an earlier start stated is each copy's to drop and wake for (decision 0042)
    asyncio.run(fleet.unreached())
    asyncio.run(fleet.unreached())
    assert heard.since() == 1


# --- Through the app's own loop ------------------------------------------------------------------

@contextmanager
def _running(registry):
    """The app with its scheduler running (the real LISTEN, real rests) over one Node whose Player shows
    the Frame "hall", settled into its idle rest; yields (client, its app, the ticks' times)."""
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)
    player = enroll(registry, device_id=DEVICE)[0]
    hello(registry, player)
    frame(registry, "hall")
    registry.bind("hall", node_of(registry, player["player_id"]), PORT, expected_generation=0, by="console")
    save_position(registry, "hall")
    on_the_hub(registry, SERIAL)
    read_by_central(registry, SERIAL)
    judges = _judges(registry)
    says(registry, SERIAL, APPS_LINE, PLAYER_STATE_KEY, encode_player_state(player_state()), judges)
    says(registry, SERIAL, "display", port_state_key(PORT), encode_port_state(port_state()), judges)
    says(registry, SERIAL, *FRAMES, _frames(SHOWS), judges)
    registry.clock.advance(100)
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=True)
    ticked: list[float] = []
    tick = app.state.scheduler.tick

    def counted() -> float:
        answer = tick()
        ticked.append(time.monotonic())
        return answer
    app.state.scheduler.tick = counted
    with TestClient(app) as client:
        _until(lambda: ticked and time.monotonic() - ticked[-1] >= 2.5, 20, "the loop settles into its rest")
        yield client, app, ticked, judges


def _until(holds, seconds: float, what: str) -> None:
    deadline = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < deadline, what
        time.sleep(.02)


def _kept(registry) -> tuple:
    with registry.db.transaction() as conn:
        row = conn.execute("SELECT word, problem, since FROM frame_status WHERE frame_id='hall'").fetchone()
    return row["word"], row["problem"], row["since"]


def test_a_statement_is_kept_by_the_tick_it_woke_and_home_serves_one_since(registry):
    """Within a tick of the commit, on an idle wall whose next tick is a minute away. A Player's socket
    hears nothing of it."""
    def served(client) -> tuple:
        hall = client.get(HOME, headers=OPERATOR).json()["walls"][0]["frames"][0]["status"]
        return hall["word"], hall["since"], hall["cause_at"]
    with _running(registry) as (client, app, ticked, judges):
        assert _kept(registry)[0] == "showing"
        sockets, ticks = app.state.player_state_wakes.count(), len(ticked)
        registry.clock.advance(5)
        said_at = registry.clock.utc()
        says(registry, SERIAL, "display", port_state_key(PORT), encode_port_state(port_out()), judges)
        # Nobody read Home yet: a Home read that finds a word not kept wakes the scheduler itself.
        _until(lambda: _kept(registry)[0] == "not-showing", 5, "the woken tick keeps the word")
        before = served(client)
        registry.clock.advance(13)                                 # the old creep: each read gave another since
        place = {"kind": "node", "device_id": DEVICE, "part": PORT}
        assert before == served(client) == ("not-showing", said_at, place)
        assert _kept(registry) == ("not-showing", "display-disconnected", said_at)
        assert len(ticked) > ticks
        assert app.state.player_state_wakes.count() == sockets


def test_an_idle_wall_whose_light_moves_is_not_woken(registry):
    """An idle wall's Node states its measurements and the light on its wall many times a minute: none
    wakes the scheduler, so its wakes per minute are 0."""
    metrics = HostMetricsState((HostMetricV2("soc_temperature", 61, "celsius"),))
    with _running(registry) as (_client, app, ticked, judges):
        wakes, ticks = app.state.scheduler_wakes.count(), len(ticked)
        for turn in range(30):
            says(registry, SERIAL, *FRAMES, _frames(frame_report("hall", light_lux=40.0 + turn)), judges)
            says(registry, SERIAL, HOST_LINE, HOST_METRICS_KEY, encode_host_metrics_state(metrics), judges)
        time.sleep(1.5)
        assert (app.state.scheduler_wakes.count() - wakes, len(ticked) - ticks) == (0, 0)
