"""A Node whose link dies reads Offline within the 15 s decision 0038 states, and Online again once it is back.

The bench (PR 165): 33 s from the cable pulled to Offline, 23 of them Can't tell. Central's fleet link
loses the Node within seconds (its reads go unanswered: `reached` is taken back, Can't tell); Offline
needs the hub to drop the Node's leaf, and the hub, on nats-server's default ping (2 min), held a silent
leaf until the WebSocket relay under it closed. The hub's own ping (central/fleet/node_bus_accounts.py
`HUB_PING_INTERVAL`) closes it. A powered-off Pi sends no FIN, so the Node's bus is SIGSTOPped, never
killed: a kill closes the socket at once and proves nothing.

A real hub on the configuration `FleetHub` writes, a real Node bus on the shipped configuration, Central's
fleet `NodeLinks` and `FleetHub` over PostgreSQL; the reach is `node_reach(bus_links_in(...))`, Hardware's
and a Frame's status's own read.

Mutation probes: drop `ping_interval` from the hub's configuration -> the leaf stays held, the first
test fails; skip `reached()` after a reconnect -> the second fails.
"""
from __future__ import annotations

import asyncio
import time

from integration.bus_servers import BusServer, Projection, _free_port, node_server, until
from support.devices import seed_device

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.fleet.node_bus_accounts import HubListeners
from central.fleet.node_bus_hub import FleetHub
from central.fleet.node_bus_presence import NodeReach, bus_links_in, node_reach
from central.infra.node_link_store import PgLinkStores, PgWallMarks
from central.infra.node_links import NodeLinks
from contracts.node_link import Pipe
from nodeapi.buffers import KeyTable

SERIAL = "serial-offline-time"
DEVICE = device_id_for_serial(SERIAL)
WALL_TABLE = KeyTable({"timing": 4096})
OFFLINE_SECONDS = 15        # decision 0038: Offline within 15 s of the link dying
SETTLE_SECONDS = 15


def _bed(database: Database, tmp_path):
    with database.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)
        conn.execute("DELETE FROM procrastinate_workers")
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    config_dir = tmp_path / "hub-config"
    config_dir.mkdir()
    config_path = config_dir / "hub.json"
    listeners = HubListeners(
        server_name="hub", client_host="127.0.0.1", client_port=_free_port(),
        websocket_host="127.0.0.1", websocket_port=_free_port(), leaf_host="127.0.0.1", leaf_port=_free_port(),
        monitor_port=_free_port(), max_memory_store_bytes=4 * 1024 * 1024)
    hub = BusServer(name="hub", config=config_path, client_url=f"nats://127.0.0.1:{listeners.client_port}",
                    environment={}, websocket_port=listeners.websocket_port,
                    monitor_url=f"http://127.0.0.1:{listeners.monitor_port}", listeners=listeners)
    node = node_server(tmp_path, SERIAL, hub)
    links = NodeLinks(Pipe.FLEET, hub.client_url, PgLinkStores(database), Projection())
    fleet = FleetHub(database, hub.client_url, config_path, listeners, WALL_TABLE,
                     PgWallMarks(database, lambda: None), [links])
    return hub, node, links, fleet, config_path


def _reach(database: Database) -> NodeReach:
    with database.read_snapshot() as conn:
        return node_reach(bus_links_in(conn, (DEVICE,))[DEVICE])


def _reads(database: Database, word: NodeReach):
    async def check():
        return word if await asyncio.to_thread(_reach, database) == word else None
    return check


async def _running(database: Database, hub: BusServer, node: BusServer, links: NodeLinks, fleet: FleetHub,
                   config_path, body) -> None:
    stop = asyncio.Event()
    tasks = [asyncio.create_task(fleet.run(stop)), asyncio.create_task(links.run(stop))]
    try:
        await until(lambda: asyncio.sleep(0, config_path.exists()), SETTLE_SECONDS,
                    "Fleet writes the hub's configuration")
        hub.start()
        node.start()
        await until(_reads(database, "online"), SETTLE_SECONDS, "Central reads the Node online")
        await body()
    finally:
        stop.set()
        await asyncio.wait_for(asyncio.gather(*tasks), 30)


def test_a_stopped_node_reads_offline_within_15_seconds(database, tmp_path):
    hub, node, links, fleet, config_path = _bed(database, tmp_path)

    async def body() -> None:
        node.pause()                                   # the cable pulled: the Node's sockets stay, silent
        try:
            began = time.monotonic()
            await until(_reads(database, "offline"), OFFLINE_SECONDS + 5, "Central reads the stopped Node offline")
            took = time.monotonic() - began
            assert took < OFFLINE_SECONDS, f"Offline after {took:.1f} s"
        finally:
            node.resume()

    try:
        asyncio.run(_running(database, hub, node, links, fleet, config_path, body))
    finally:
        node.stop()
        hub.stop()


def test_a_resumed_node_reads_online_again(database, tmp_path):
    hub, node, links, fleet, config_path = _bed(database, tmp_path)

    async def body() -> None:
        node.pause()
        try:
            await until(_reads(database, "offline"), OFFLINE_SECONDS + 5, "Central reads the stopped Node offline")
        finally:
            node.resume()
        await until(_reads(database, "online"), SETTLE_SECONDS, "Central reads the resumed Node online")

    try:
        asyncio.run(_running(database, hub, node, links, fleet, config_path, body))
    finally:
        node.stop()
        hub.stop()
