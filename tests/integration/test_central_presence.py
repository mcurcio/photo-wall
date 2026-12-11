"""Central reads whether a Node's leaf is linked to Central's hub (E3d S4; E3b design §13
Deferrals "Presence for the console"; 0017 Open item "Presence", leaf state only: E-E3D-CUT-8).

S2's bed with one enrolled Node: `FleetHub` writes the hub's configuration, a real nats-server hub
starts from it, and the Node is a real bus on the shipped configuration whose leaf dials the hub.
Central's read is the fleet host read's `bus_link` (the Hardware pages' one source, erratum
E-CDS-FIX-10). Presence and the hub's reachability are written only when they change (decision
0034); how fresh they are comes from the worker's queue heartbeat (a `procrastinate_workers` row,
inserted here as a running worker's would be). 1: the leaf links: the hub reachable, linked. 2: the Node bus crashes: not linked with a later changed_at; it restarts:
linked again. 3: the hub stops: `unreachable`. 4: the worker's heartbeat ages past
30 s: `worker_stopped`.
"""
from __future__ import annotations

import asyncio

from integration.bus_servers import BusServer, _free_port, node_server, until
from support.devices import seed_device

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.fleet.node_bus_accounts import HubListeners
from central.fleet.node_bus_hub import FleetHub
from central.fleet.node_observations import NodeObservations
from central.infra.node_link_store import PgWallMarks
from central.scheduler import SchedulerFacts, SchedulerStatus
from nodeapi.buffers import KeyTable

SERIAL = "serial-presence-1"
DEVICE = device_id_for_serial(SERIAL)
WALL_TABLE = KeyTable({"timing": 4096})
SETTLE_SECONDS = 10

def _worker_beat(db: Database, seconds_ago: float) -> None:
    """The worker's one queue heartbeat, `seconds_ago` by the database's clock."""
    with db.transaction() as conn:
        conn.execute("DELETE FROM procrastinate_workers")
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) "
                     "VALUES (now() - make_interval(secs => %s))", (seconds_ago,))


def _enrol(db: Database, serial: str) -> None:
    with db.transaction() as conn:
        seed_device(conn, device_id_for_serial(serial), serial)


def test_central_reads_whether_a_node_is_linked(database, tmp_path):
    _enrol(database, SERIAL)
    _worker_beat(database, 0)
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
    fleet = FleetHub(database, hub.client_url, config_path, listeners, WALL_TABLE,
                     PgWallMarks(database, lambda: None), [])
    hosts = NodeObservations(database, lambda: SchedulerFacts(SchedulerStatus.OK, {}, 0.0))

    def hardware_read() -> dict:
        """The fleet host read, the Hardware pages' one source of the link (E-CDS-FIX-10)."""
        document = hosts.fleet_hosts()
        [device] = [device for device in document["devices"] if device["device_id"] == DEVICE]
        return {"read_at": document["read_at"], "bus_link": device["bus_link"]}

    async def read() -> tuple[float, dict]:
        page = await asyncio.to_thread(hardware_read)
        return page["read_at"], page["bus_link"]

    def link_is(linked: bool, after: float | None = None):
        async def check():
            read_at, bus_link = await read()
            if bus_link["linked"] is linked and (after is None or bus_link["changed_at"] > after):
                return read_at, bus_link
            return None
        return check

    async def run() -> None:
        stop = asyncio.Event()
        running = asyncio.create_task(fleet.run(stop))
        try:
            await until(lambda: asyncio.sleep(0, config_path.exists()), SETTLE_SECONDS,
                        "Fleet writes the hub's configuration")
            hub.start()
            node.start()

            # 1. The leaf links: Central reads the hub reachable and the Node linked.
            _, bus_link = await until(link_is(True), SETTLE_SECONDS, "Central reads the Node linked")
            assert bus_link["hub"] == "reachable"

            # 2. The Node bus crashes: not linked, with a later changed_at; it restarts: linked again.
            node.crash()
            _, down = await until(link_is(False, after=bus_link["changed_at"]), SETTLE_SECONDS,
                                  "Central reads the crashed Node not linked")
            assert down["hub"] == "reachable"
            node.start()
            await until(link_is(True, after=down["changed_at"]), SETTLE_SECONDS,
                        "Central reads the restarted Node linked")

            # 3. The hub stops: FleetHub's next look records it unreachable.
            hub.stop()

            async def unreachable():
                read_at, bus_link = await read()
                return (read_at, bus_link) if bus_link["hub"] == "unreachable" else None

            await until(unreachable, SETTLE_SECONDS, "Central reads its hub unreachable")

            # 4. The worker's heartbeat ages past STALLED_WORKER_SECONDS: its bus task is not
            # running, whatever the hub's last state.
            stop.set()
            await asyncio.wait_for(running, 30)
            _worker_beat(database, 31)
            assert (await read())[1]["hub"] == "worker_stopped"
        finally:
            stop.set()
            await asyncio.wait_for(running, 30)

    try:
        asyncio.run(run())
    finally:
        node.stop()
        hub.stop()
