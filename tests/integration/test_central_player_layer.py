"""The Player and the Node as Central reads them, and Restart Player, over the whole path (decision
0038, steps 1 and 2).

Real composition: Central's app under uvicorn, the worker as `media.worker` runs it with its Node bus
from `build_node_bus` and its job runtime, a real hub and a real Node bus on the shipped
configurations, HostCore's bus session, and the app broker's real loop, judge, slot and session
(test_node_bus_apps.py `Broker`: only the app process is scripted). The Node feeds no Frame and has
no screen.

1. The Node page's read says the Node Online and its Player Running. Restart Player, asked at
   Central's route, stops the run once and starts one, and ends at Running, every step dated.
2. The broker's unit stops: the Player reads Can't tell and the Node Online.
3. The Node restarts: Offline and Can't tell while it is away; back, its host states itself before its
   Player does, and Central never says the ended run's Running again, nor keeps a row of that bus.
   Then the new boot's own words.

Mutation probes: skip the drop in `PgLinkStore.reached`, or mark the pipe reached before the drop -> 3
reads the old Running; read `linked` alone as reached -> 3's first read after the bus is back is Online
with the old words, fails.
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

from integration.bus_servers import hub_server, node_server, until
from integration.home_assistant_rig import CentralOrigin, worker
from integration.test_node_bus_apps import Broker
from node.apps.test_app_restart import starts, stops
from node.test_node_probe_broker import BOOT
from support.devices import seed_device

from appliance.apps.last_word import write_last_word
from appliance.apps.player_state import Answered
from appliance.host.bus import host_session
from appliance.host.reboot import RebootAsks
from central.content_catalog.catalog import device_id_for_serial
from central.fleet.player_restart import (
    PLAYER_RESTART_KINDS,
    PLAYER_RESTARTS_PATH,
    RestartPlayerHandler,
)
from central.infra.asset_records import PgAssetRecords
from central.infra.runtime import JobRuntime
from central.infra.transactions import PgTransactions
from central.kernel.job_types import RestartPlayer
from contracts.node_state import NodeState
from contracts.time import SystemClock

SERIAL = "serial-player-layer"
DEVICE = device_id_for_serial(SERIAL)
NEXT_BOOT = str(uuid4())
FIRST_SECONDS = 30   # the worker reaches the hub and its links read the bus
SECONDS = 15


def _runtime(database):
    """The worker's job runtime for this test: RestartPlayer over the bus's links, its handler as
    build_job_runtime wires it."""
    def build(bus):
        transactions = PgTransactions(database)
        return JobRuntime(database.dsn, (RestartPlayerHandler(bus.player_restart(), transactions),), 1,
                          transactions=transactions, assets=PgAssetRecords(SystemClock()), clock=SystemClock(),
                          catalog=(RestartPlayer,))
    return build


def test_a_nodes_player_is_read_and_restarted_and_never_read_from_an_ended_bus(registry, tmp_path, monkeypatch):
    database = registry.db
    with database.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    central = CentralOrigin(database, registry.clock, hub, cache_root=tmp_path)
    (tmp_path / "boot-1").mkdir()
    (tmp_path / "boot-2").mkdir()
    broker = Broker(tmp_path / "boot-1", monkeypatch, node.client_url)
    stoppers: list = [lambda: asyncio.to_thread(broker.stop)]

    async def layers() -> dict:
        read = await asyncio.to_thread(central.call, "GET", "/v1/operator/node/hosts")
        [device] = [each for each in read.json()["devices"] if each["device_id"] == DEVICE]
        return device["layers"]

    async def reads(reach: str, word: str, what: str, seconds: float = SECONDS) -> dict:
        async def said():
            now = await layers()
            # Each line is read by itself: a Node online has stated itself too before it is compared.
            stated = now["node"]["boot"] is not None or reach != "online"
            return now if stated and (now["node"]["reach"], now["player"]["state"]) == (reach, word) else None
        return await until(said, seconds, what)

    async def restart() -> dict:
        answer = await asyncio.to_thread(central.call, "GET", PLAYER_RESTARTS_PATH.format(device_id=DEVICE))
        return answer.json()["restart"]

    async def restarted(state: str, reached: int, what: str) -> dict:
        async def said():
            now = await restart()
            return now if now["state"] == state and sum(each["at"] is not None for each in now["steps"]) == reached else None
        return await until(said, SECONDS, what)

    def host(boot: str, version: str):
        session = host_session(NodeState(serial=SERIAL, version=version, boot=boot), url=node.client_url,
                               reboot=RebootAsks(boot=boot).ask, accepted=lambda: None)
        session.start()
        stoppers.append(lambda: asyncio.to_thread(session.stop))
        return session

    async def run() -> None:
        first = host(str(BOOT), "v2.0.0")
        broker.turn(Answered(broker.run))
        running = worker(database.dsn, hub, tmp_path, runtime=_runtime(database))
        running.start()
        stoppers.append(running.stop)

        # 1. Read, and restarted with no Frame and no screen.
        said = await reads("online", "running", "Central reads the Node and its Player", FIRST_SECONDS)
        # This Node's program states neither its kind, its start nor its health, so it reads as it says.
        assert said["node"] == {"reach": "online", "version": "v2.0.0", "boot": str(BOOT), "kind": None, "start": None,
                                "wrong": "cant_tell", "since": said["node"]["since"], "last_heard": None,
                                "offered_release": None}
        assert said["node"]["since"] is not None
        assert (said["player"]["version"], said["player"]["notes"]) == ("1.0", [])
        request_id = str(uuid4())
        answer = await asyncio.to_thread(central.call, "POST", PLAYER_RESTARTS_PATH.format(device_id=DEVICE),
                                         json={"request_id": request_id})
        assert answer.json() == {"duplicate": False}

        def outcome() -> list[str]:
            with database.transaction() as conn:
                return [row["outcome"] for row in conn.execute(
                    "SELECT body->'body'->>'outcome' AS outcome FROM events WHERE kind='link-action' "
                    "AND body->>'kind'=%s", (PLAYER_RESTART_KINDS.outcome,)).fetchall()]

        async def asked() -> bool:
            return await asyncio.to_thread(outcome) == ["accepted"]
        await until(asked, SECONDS, "the worker's job asks the broker over the Node's link")
        broker.turn()
        broker.driver.running = None       # the old run ended, and the new one starts
        broker.turn()
        await restarted("in_progress", 3, "Central reads the old run stopped and the new one starting up")
        broker.turn(Answered(broker.run))
        done = await restarted("done", 4, "the restart ends at Running")
        assert (done["request_id"], done["failure"]) == (request_id, None)
        assert [each["step"] for each in done["steps"]] == ["asked", "stopped", "starting_up", "running"]
        assert [each["at"] for each in done["steps"]] == sorted(each["at"] for each in done["steps"])
        assert (stops(broker.driver), starts(broker.driver)) == (1, 2)

        # 2. The broker's unit stops, the Node stays.
        await asyncio.to_thread(broker.stop)
        stoppers.pop(0)
        assert await asyncio.to_thread(write_last_word, url=node.client_url) is True
        assert (await reads("online", "cant_tell", "Central reads that nobody speaks for the Player")
                )["node"]["version"] == "v2.0.0"

        # 3. The Node restarts: never an ended bus's words.
        again = Broker(tmp_path / "boot-2", monkeypatch, node.client_url)
        stoppers.append(lambda: asyncio.to_thread(again.stop))
        again.turn(Answered(again.run))
        await reads("online", "running", "the Player runs")
        await asyncio.to_thread(again.session.stop)
        await asyncio.to_thread(first.stop)
        with database.transaction() as conn:
            ended = {row["epoch"] for row in conn.execute("SELECT DISTINCT epoch FROM node_states").fetchall()}
        node.crash()
        away = await reads("offline", "cant_tell", "Central reads the Node away")
        assert away["node"]["version"] is None
        node.start()
        seen: list[tuple[str, str]] = []
        host(NEXT_BOOT, "v2.1.0")

        async def back():
            now = await layers()
            seen.append((now["node"]["reach"], now["player"]["state"]))
            return (now["node"]["reach"], now["node"]["version"], now["node"]["boot"]) == ("online", "v2.1.0", NEXT_BOOT)
        await until(back, SECONDS, "Central reads the Node's new boot")
        for _ in range(10):
            await back()
            await asyncio.sleep(.1)
        assert {word for _, word in seen} == {"cant_tell"}, seen
        with database.transaction() as conn:
            kept = {row["epoch"] for row in conn.execute("SELECT DISTINCT epoch FROM node_states").fetchall()}
        assert kept and not kept & ended
        assert running.running()

    async def main() -> None:
        try:
            await run()
        finally:
            for stop in reversed(stoppers):
                await stop()

    try:
        hub.start()
        node.start()
        central.start()
        asyncio.run(main())
    finally:
        central.stop()
        node.stop()
        hub.stop()
