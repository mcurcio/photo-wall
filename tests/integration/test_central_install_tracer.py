"""The install tracer (the Home Assistant system design, draft 4, Q2 A: "each node can use its own
version"): Install on one Pi, called as Home Assistant calls it at Central's door, changes only that
Pi's next boot offer, and its installed version is what its Node states.

Real composition: Central's app under uvicorn (its door relayed to the hub), the worker as
`media.worker` runs it with its Node bus from `build_node_bus` (Central's hub session inside, serving
`versions` and `installPlayer`), two stable releases ingested by the release sync from a mock GitHub
upstream with their files in Central's cache, two Pis enrolled by their boot offers, and Pi A's Node
on the shipped node-bus.conf with HostCore's bus (appliance/host/bus.py `host_session`) on the base
its offer named.

1. Update the wall (PUT /v1/operator/releases/wall) puts both Pis on the older release.
2. As Home Assistant: installPlayer(A, newer) answers InstallStarted.
3. A's next boot offer is the newer release's base, B's still the older one's; Central's `versions`
   shows A chosen at the newer release and B unchanged.
4. HostCore on A's Node, on the base its offer named: what it states as its version, read through A's
   read-only door, is the newer release (the Player device's installed version follows its Pi).
5. installPlayer for a serial Central never enrolled answers InstallRefused(unknown_player).

The reboot (decisions 0034 and 0038): Install from the console's route on a Pi whose host is on its bus
queues one `RebootPi`, which the worker's job runtime runs over A's fleet-pipe link: A's host is
asked to reboot once, of the boot it states, and the install ends when A's Node states another boot, of
the new release. The operator's reboot (S4c) is the same job: the console's reboot route
queues it, A's host is asked over its link, and the device read lists it asked.
"""
from __future__ import annotations

import asyncio
from uuid import uuid4

from integration.bus_servers import hub_server, node_server, until
from integration.home_assistant_rig import CentralOrigin, PiReader, central_state, worker
from integration.room_light_rig import HomeAssistant
from test_node_release_catalog import store_files
from test_node_release_ingest import Upstream, make_sync_world, node_upload, sync

from appliance.host.bus import host_session
from appliance.host.reboot import RebootAsks
from central.content_catalog.catalog import device_id_for_serial
from central.fleet.pi_reboot import RebootPiHandler
from central.infra.asset_records import PgAssetRecords
from central.infra.job_queue import task_name
from central.infra.runtime import JobRuntime
from central.infra.transactions import PgTransactions
from central.kernel.job_types import Prefetch, RebootPi
from contracts.central_api import (
    VERSIONS_KEY,
    InstallRefusal,
    InstallRefused,
    InstallStarted,
    Versions,
)
from contracts.node_boot import (
    NodeBootOfferV2,
    NodeBootRequestV2,
    encode_node_boot_request,
    parse_node_boot_offer,
)
from contracts.node_state import HOST_LINE, HOST_NODE_KEY, NodeReboot, NodeState, decode_node_state
from contracts.time import SystemClock
from nodeapi.buffers import state_prefix, state_stream

A, B = "serial-install-a", "serial-install-b"
OLDER, NEWER = "v2.0.0", "v2.1.0"
FIRST_SECONDS = 30   # the worker reaches the hub and its hub session puts Central's state
SECONDS = 10


def _node(serial: str, tag: str) -> NodeState:
    """What HostCore states of a Node that booted `tag`: a new boot each time."""
    return NodeState(serial=serial, version=tag, boot=str(uuid4()))


def _boot(central: CentralOrigin, serial: str) -> NodeBootOfferV2:
    """A fresh boot of `serial` (a new kernel boot id and nonce) asks Central for its offer."""
    request = NodeBootRequestV2(serial, uuid4(), uuid4().hex + uuid4().hex)
    answer = central.call("POST", "/v2/node/boot-offers", content=encode_node_boot_request(request), headers={})
    return parse_node_boot_offer(answer.content)


class _NoPrefetch:
    """Install queues a Prefetch too; this runtime only takes it off the queue."""

    async def handle(self, job: Prefetch) -> None:
        return None


def _reboot_runtime(database):
    """The worker's job runtime for this test: RebootPi over the bus's links (its handler as
    build_job_runtime wires it), and Prefetch taken off the queue."""
    def build(bus):
        transactions = PgTransactions(database)
        return JobRuntime(database.dsn, (RebootPiHandler(bus.pi_reboot(), transactions), _NoPrefetch()), 1,
                          transactions=transactions, assets=PgAssetRecords(SystemClock()), clock=SystemClock(),
                          catalog=(RebootPi, Prefetch))
    return build


def _rows(database, sql: str, params=()) -> list[dict]:
    with database.transaction() as conn:
        return conn.execute(sql, params).fetchall()


def test_install_reboots_its_pi_over_its_link_and_ends_when_its_node_states_a_boot_of_the_version(registry, tmp_path):
    """Mutation probes: `_reboot` publishes nothing -> the host is never asked; `_ended` reads a
    constant -> the install never ends."""
    database = registry.db
    upstream, older, newer = Upstream(), node_upload(OLDER), node_upload(NEWER)
    for upload in (older, newer):
        upstream.put(upload)
    world = make_sync_world(registry, tmp_path)(upstream)
    sync(world)
    for upload in (older, newer):
        store_files(world, upload)
    sync(world)

    hub = hub_server(tmp_path, [A])
    node = node_server(tmp_path, A, hub)
    central = CentralOrigin(database, registry.clock, hub, cache_root=tmp_path)
    device = device_id_for_serial(A)
    stoppers: list = []

    def install_of() -> str | None:
        [row] = _rows(database, "SELECT install FROM devices WHERE device_id=%s", (device,))
        return row["install"]

    def version_recorded(tag: str):
        async def check() -> bool:
            rows = await asyncio.to_thread(_rows, database, "SELECT data FROM node_states WHERE device_id=%s "
                                           "AND subject=%s", (device, state_prefix(HOST_LINE) + HOST_NODE_KEY))
            return bool(rows) and decode_node_state(bytes(rows[0]["data"])).version == tag
        return check

    async def run() -> None:
        await asyncio.to_thread(_boot, central, A)
        await asyncio.to_thread(central.call, "PUT", "/v1/operator/releases/wall", json={"version": OLDER})
        asked: list[NodeReboot] = []

        def a_boot_of(tag: str):
            """HostCore on a fresh boot of A from `tag`; each ask its loop takes is in `asked`."""
            state = _node(A, tag)
            asks = RebootAsks(boot=state.boot)
            return state.boot, host_session(state, url=node.client_url, reboot=asks.ask,
                                            accepted=lambda: asked.append(asks.take()))

        def asked_for() -> list[tuple[str, str]]:
            return [(ask.reason, ask.boot) for ask in asked]
        older_boot, host = a_boot_of(OLDER)
        host.start()
        stoppers.append(lambda: asyncio.to_thread(host.stop))
        running = worker(database.dsn, hub, tmp_path, runtime=_reboot_runtime(database))
        running.start()
        stoppers.append(running.stop)
        await until(version_recorded(OLDER), FIRST_SECONDS, "A's fleet link records its Node's statement")

        async def heard_by_central() -> bool:
            """Central's own process reads the Node's statement too (it watches the Node itself, decision 0042)."""
            read = await asyncio.to_thread(central.call, "GET", "/v1/operator/node/hosts")
            return any(each["device_id"] == device and each["layers"]["node"]["version"] == OLDER
                       for each in read.json()["devices"])
        await until(heard_by_central, SECONDS, "Central's process hears A's Node statement")

        answer = await asyncio.to_thread(central.call, "POST", f"/v1/operator/players/{A}/install",
                                         json={"version": NEWER})
        assert answer.json()["install"] == "restarting", answer.text

        async def rebooted() -> bool:
            return asked_for() == [(f"install:{NEWER}", older_boot)]
        await until(rebooted, SECONDS, "A's host is asked to reboot over its link")

        async def recorded():
            rows = await asyncio.to_thread(_rows, database, "SELECT body FROM events WHERE device_id=%s AND "
                                           "kind='link-action' AND body->>'kind'='reboot'", (device,))
            return rows or None
        [row] = await until(recorded, SECONDS, "the reboot ask is recorded")
        assert row["body"]["pipe"] == "fleet"
        assert {key: row["body"]["body"][key] for key in ("reason", "delivered", "outcome", "version")} == {
            "reason": f"install:{NEWER}", "delivered": True, "outcome": "accepted", "version": NEWER}
        assert install_of() == "restarting"

        # A reboots onto the newer release: its Node states the new boot and version, and the install ends.
        await asyncio.to_thread(host.stop)
        newer_boot, host = a_boot_of(NEWER)
        host.start()
        stoppers.append(lambda: asyncio.to_thread(host.stop))

        async def ended() -> bool:
            return await asyncio.to_thread(install_of) is None
        await until(ended, SECONDS, "A's install ends once its Node states a boot of the newer release")
        assert len(asked) == 1
        assert len(_rows(database, "SELECT id FROM procrastinate_jobs WHERE task_name=%s",
                         (task_name(RebootPi),))) == 1
        assert running.running()

        # The operator's reboot (S4c): the console's route queues the same job; A's host is asked.
        command_id = str(uuid4())
        answer = await asyncio.to_thread(central.call, "POST", f"/v1/operator/node/devices/{device}/reboots",
                                         json={"command_id": command_id, "reason": "console/2026-11-18"})
        assert answer.json() == {"duplicate": False}, answer.text

        async def operator_asked() -> bool:
            return asked_for()[1:] == [("console/2026-11-18", newer_boot)]
        await until(operator_asked, SECONDS, "A's host is asked the operator's reboot over its link")

        async def listed():
            read = await asyncio.to_thread(central.call, "GET", f"/v1/operator/node/devices/{device}")
            newest = read.json()["reboot"]
            taken = {step["step"] for step in newest["steps"] if step["at"] is not None}
            return newest if newest["request_id"] == command_id and "accepted" in taken else None
        newest = await until(listed, SECONDS, "the device read shows the operator's reboot as accepted")
        assert (newest["reason"], newest["version"], newest["failure"]) == ("console/2026-11-18", None, None)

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


def test_install_on_one_pi_changes_only_that_pis_boot_and_installed_version(registry, tmp_path):
    database = registry.db
    upstream, older, newer = Upstream(), node_upload(OLDER), node_upload(NEWER)
    for upload in (older, newer):
        upstream.put(upload)
    world = make_sync_world(registry, tmp_path)(upstream)
    sync(world)
    for upload in (older, newer):
        store_files(world, upload)
    sync(world)

    hub = hub_server(tmp_path, [A, B])
    node = node_server(tmp_path, A, hub)
    central = CentralOrigin(database, registry.clock, hub, cache_root=tmp_path)
    stoppers: list = []

    async def run() -> None:
        # 1. Two Pis enrolled by their boot offers, then both put on the older release.
        for serial in (A, B):
            await asyncio.to_thread(_boot, central, serial)
        await asyncio.to_thread(central.call, "PUT", "/v1/operator/releases/wall", json={"version": OLDER})
        assert (await asyncio.to_thread(_boot, central, A)).base.tag == OLDER

        running = worker(database.dsn, hub, tmp_path)
        running.start()
        stoppers.append(running.stop)
        async with HomeAssistant(central.door_url) as house:
            def versions(check):
                async def read() -> Versions | None:
                    value = await central_state(house, VERSIONS_KEY)
                    return value if value is not None and {A, B} <= value.pis.keys() and check(value) else None
                return read
            await until(versions(lambda v: (v.pis[A].version, v.pis[B].version) == (OLDER, OLDER)), FIRST_SECONDS,
                        "Central's versions show both Pis on the older release")

            # 2. installPlayer, as Home Assistant calls it.
            started = await house.install(A, NEWER)
            assert isinstance(started, InstallStarted), started
            assert (started.serial, started.version) == (A, NEWER)

            # 3. Only A's next boot moves; `versions` says the same.
            offer_a = await asyncio.to_thread(_boot, central, A)
            offer_b = await asyncio.to_thread(_boot, central, B)
            assert (offer_a.base.tag, offer_b.base.tag) == (NEWER, OLDER)
            shown = await until(versions(lambda v: v.pis[A].version == NEWER), SECONDS,
                                "Central's versions show A at the newer release")
            assert shown.pis[A].chosen
            assert (shown.pis[B].version, shown.pis[B].chosen, shown.pis[B].install) == (OLDER, True, None)

            # 4. HostCore on A's Node, on the base A's offer named: its installed version, through A's door.
            state = _node(A, offer_a.base.tag)
            host = host_session(state, url=node.client_url, reboot=RebootAsks(boot=state.boot).ask, accepted=lambda: None)
            host.start()
            stoppers.append(lambda: asyncio.to_thread(host.stop))
            reader = await PiReader.at(node, A, SECONDS)
            stoppers.append(reader.close)

            async def installed():
                raw = await reader.get(state_stream(HOST_LINE), state_prefix(HOST_LINE) + HOST_NODE_KEY)
                return None if raw is None else decode_node_state(raw)
            assert (await until(installed, SECONDS, "A's host line holds its Node's statement")).version == NEWER

            # 5. A serial Central never enrolled.
            assert await house.install("serial-never-enrolled", NEWER) == InstallRefused(
                refusal=InstallRefusal.UNKNOWN_PLAYER)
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
