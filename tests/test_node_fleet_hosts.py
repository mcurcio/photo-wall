"""Host-health tracer, Central side (console DDD §60, §63-§64, bead T1), on real PostgreSQL: G12
(`GET /v1/operator/node/hosts`): the metrics and facts each Pi's host line states as Central's link
store records them (decision 0034, S4a), each Node's layers and its link
to Central's hub, its access rules and its lock-free snapshot."""
import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from support.devices import node_of, seed_device
from support.node_statements import hardware
from test_fleet_attempts import DEVICE_ID, SERIAL
from test_node_boot import cold_setup
from test_registry import ADMIN, enroll, frame

from central.app import create_app
from central.db import ProcessTransactionClock
from central.fleet.device_fence import fence_in
from central.fleet.node_bus_presence import (
    HUB_REACHABILITY,
    bus_links_in,
    record_hub_reachable_in,
    record_presence_in,
)
from central.fleet.node_observations import host_facts_in
from central.infra.display_store import PgDisplayQueries
from central.infra.node_link_store import PgLinkStores
from contracts.layers import NodeFault, PlayerWord, StartStepName
from contracts.node_boot import NodeBootRequestV2
from contracts.node_host_facts import HostFactsState, encode_host_facts_state
from contracts.node_link import Pipe
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, PlayerState, encode_player_state
from contracts.node_state import (
    BIRTH_KEY,
    HOST_FACTS_KEY,
    HOST_LINE,
    HOST_METRICS_KEY,
    HOST_NODE_KEY,
    NodeState,
    StartStep,
    encode_node_state,
)
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.epoch import Token
from nodeapi.pull import Batch, Read


class Host:
    """Host Management on one boot of the fixture box: Central's boot offer."""

    def __init__(self, registry, boots, boot_id=None):
        self.registry = registry
        self.offer = boots.offer(NodeBootRequestV2(SERIAL, boot_id or uuid4(), uuid4().hex + uuid4().hex))


def _in_a_thread(work):
    """Its own thread, so a caller already inside an event loop (Playwright's) can call it."""
    with ThreadPoolExecutor(1) as worker:
        worker.submit(asyncio.run, work).result()


def reached(registry, serial, *lines, epoch="epoch"):
    """Central's fleet link has read `serial`'s bus, whose `lines` have state buckets of `epoch`."""
    _in_a_thread(PgLinkStores(registry.db, {}).store(serial, Pipe.FLEET).reached(
        {state_stream(line): epoch for line in lines}))


def on_line(registry, serial, key, value, seq, *, line=HOST_LINE):
    """`serial`'s `line` (the host's unless named) states `value` under `key`, recorded by Central's real link store as the
    worker's fleet-pipe NodeLink records it."""
    read = Read(Token("epoch", seq), state_prefix(line) + key, {}, value)
    _in_a_thread(PgLinkStores(registry.db, {}).store(serial, Pipe.FLEET).commit(
        state_stream(line), Batch((read,), Token("epoch", seq), False)))


def metrics_on_line(registry, serial, temperature, seq):
    on_line(registry, serial, HOST_METRICS_KEY, encode_host_metrics_state(
        HostMetricsState((HostMetricV2("soc_temperature", temperature, "celsius"),))), seq)


FACTS = HostFactsState(kernel_release="6.6.51+rpt-rpi-v8", interface="eth0", link_state="up",
                       address="192.168.1.40", base_tag="v2.1.0", reset_cause=None,
                       wall_clock="synchronised", boot=None)


def _rig(registry):
    """Central's boot offer, the fixture box's version kept (cold_setup)."""
    boots, _ = cold_setup(registry)
    return boots


def _device(read, device_id=DEVICE_ID):
    return next((item for item in read["devices"] if item["device_id"] == device_id), None)


def test_g12_serves_what_the_host_line_states(registry):
    """Criterion 4. Mutation probe: serve no metrics from the line -> `host` stays None, fails."""
    boots = _rig(registry)
    observations = hardware(registry)
    Host(registry, boots)
    served = _device(observations.fleet_hosts())
    assert served["host"] is None and served["facts"] is None
    assert "previous_boot_received_at" not in served
    metrics_on_line(registry, SERIAL, 81.2, 1)
    on_line(registry, SERIAL, HOST_FACTS_KEY, encode_host_facts_state(FACTS), 2)
    read = observations.fleet_hosts()
    served = _device(read)
    with registry.db.transaction() as conn:
        recorded = {row["subject"]: row["recorded_at"] for row in conn.execute(
            "SELECT subject, recorded_at FROM node_states WHERE device_id=%s", (DEVICE_ID,)).fetchall()}
    assert served["host"] == {"received_at": recorded[state_prefix(HOST_LINE) + HOST_METRICS_KEY],
                              "fault_code": None,
                              "metrics": [{"name": "soc_temperature", "value": 81.2,
                                           "unit": "celsius", "source": "host_sampler"}]}
    assert served["facts"] == {"first_received_at": recorded[state_prefix(HOST_LINE) + HOST_FACTS_KEY],
                               "kernel_release": "6.6.51+rpt-rpi-v8", "interface": "eth0",
                               "link_state": "up", "address": "192.168.1.40", "base_tag": "v2.1.0",
                               "reset_cause": None, "wall_clock": "synchronised", "boot": None}
    # read_at is the database's clock, the one every receipt here was stamped by.
    assert 0 <= read["read_at"] - served["host"]["received_at"] < 60
    # No limit is served: the Node judges itself (decision 0038), and the console judges nothing.
    assert "thresholds" not in read
    # A newer value replaces it; the Releases page and Central's state read the same facts.
    metrics_on_line(registry, SERIAL, 40.0, 3)
    assert _device(observations.fleet_hosts())["host"]["metrics"][0]["value"] == 40.0
    with registry.db.transaction() as conn:
        assert host_facts_in(conn)[DEVICE_ID]["address"] == "192.168.1.40"


def test_the_device_read_states_the_host_line_and_nothing_of_the_old_path(registry):
    """S4c-2a-iii and 2a-iv: the device read's host part is when Central recorded the host
    line's newest metrics or facts, its reboot the Node's newest (decision 0038); no session,
    producer, admission, host sample, App Manager preparation or display exchange is served, and no
    line start: a Node's start is its own statement's. Mutation probe: serve `sessions` again -> the
    key set differs, fails."""
    boots = _rig(registry)
    observations = hardware(registry)
    Host(registry, boots)
    assert observations.status(DEVICE_ID)["host"] is None   # nothing stated yet
    on_line(registry, SERIAL, BIRTH_KEY, b"{}", 1)
    assert observations.status(DEVICE_ID)["host"] is None   # a birth is no report of the host's
    metrics_on_line(registry, SERIAL, 50.0, 2)
    read = observations.status(DEVICE_ID)
    assert set(read) == {"device_id", "device_generation", "read_at", "host", "boot_claims",
                         "reboot", "physical_output"}
    assert read["reboot"] is None
    with registry.db.transaction() as conn:
        recorded = {row["subject"]: row["recorded_at"] for row in conn.execute(
            "SELECT subject, recorded_at FROM node_states WHERE device_id=%s", (DEVICE_ID,)).fetchall()}
    assert read["host"] == {"received_at": recorded[state_prefix(HOST_LINE) + HOST_METRICS_KEY]}
    assert read["boot_claims"][0]["kernel_boot_id"]


def test_a_pi_heard_only_on_its_line_is_served(registry):
    """A Pi with no old-path session at all (enrolled, never posted): its line alone is its host."""
    boots = _rig(registry)
    Host(registry, boots)
    metrics_on_line(registry, SERIAL, 50.0, 1)
    served = _device(hardware(registry).fleet_hosts())
    assert served["host"]["metrics"][0]["value"] == 50.0


def test_the_offered_release_is_the_one_offered_at_the_newest_boot(registry):
    """A Node offered two releases at two boots states the newer boot's in its sentence, never an
    older one. Mutation probe: `ORDER BY device_id, created_at ASC` in `offered_releases_in` ->
    the first release is served, fails."""
    from dataclasses import replace

    from test_node_boot import cold_setup, keep_version, publish_deployment, released

    boots, first = cold_setup(registry, app=False)
    assert Host(registry, boots).offer.base.tag == first.base.tag
    newer = released(replace(first, base=replace(first.base, tag="v1.1.0", content_key="7" * 64,
                                                  squashfs_sha256="8" * 64)))
    publish_deployment(registry.db, newer, registry.clock, tag="v1.1.0")
    registry.clock.advance(60)
    keep_version(registry.db, SERIAL, newer.deployment_id, registry.clock.utc())   # Install, then a reboot
    assert Host(registry, boots).offer.base.tag == "v1.1.0"
    assert _device(hardware(registry).fleet_hosts())["layers"]["node"]["offered_release"] == "v1.1.0"


def test_g12_omits_retired_boxes_and_lists_active_ones_without_a_boot(registry):
    boots = _rig(registry)
    Host(registry, boots)
    metrics_on_line(registry, SERIAL, 50.0, 1)
    spare_id = "device-" + "e" * 64
    with registry.db.transaction() as conn:
        seed_device(conn, spare_id, "spare-e")
    retired_id = "device-" + "f" * 64
    retired = enroll(registry, count=1, device_id=retired_id)[0]["player_id"]
    registry.retire(node_of(registry, retired), by="console")
    read = hardware(registry).fleet_hosts()
    assert _device(read, retired_id) is None
    assert _device(read)["serial"] == SERIAL  # the box's claim at boot, for the console's names
    assert _device(read, spare_id) == {"device_id": spare_id, "serial": "spare-e", "host": None,
                                       "facts": None,
                                       "name": "Node pare-e", "needs_you": [],
                                       "layers": {"node": {"reach": "cant_tell", "version": None, "boot": None,
                                                           "kind": None, "start": None, "wrong": "cant_tell",
                                                           "since": None, "last_heard": None,
                                                           "offered_release": None},
                                                  "player": {"state": "cant_tell", "why_stopped": None, "notes": [],
                                                             "version": None, "since": None},
                                                  "ports": []}}


def test_each_nodes_own_link_reads_linked_unlinked_and_never_seen(registry):
    boots = _rig(registry)
    Host(registry, boots)
    unlinked_id, unseen_id = "device-" + "d" * 64, "device-" + "e" * 64
    with registry.db.transaction() as conn:
        for device_id, serial in ((unlinked_id, "unlinked-d"), (unseen_id, "unseen-e")):
            seed_device(conn, device_id, serial)
        record_presence_in(conn, {DEVICE_ID: True}, 100.0)
        record_presence_in(conn, {unlinked_id: True}, 110.0)
        record_presence_in(conn, {unlinked_id: False}, 120.0)
        record_presence_in(conn, {unlinked_id: False}, 130.0)   # unchanged: not rewritten
        record_hub_reachable_in(conn, True, times=ProcessTransactionClock(registry.clock))
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    reached(registry, SERIAL, HOST_LINE)
    with registry.db.transaction() as conn:
        links = bus_links_in(conn, (DEVICE_ID, unlinked_id, unseen_id))
    assert links == {
        DEVICE_ID: {"linked": True, "last_heard": None, "hub": "reachable", "reached": True, "frames_read": False},
        unlinked_id: {"linked": False, "last_heard": None, "hub": "reachable", "reached": False, "frames_read": False},
        unseen_id: {"linked": None, "last_heard": None, "hub": "reachable", "reached": False, "frames_read": False}}
    read = hardware(registry).fleet_hosts()
    assert [_device(read, each)["layers"]["node"]["reach"] for each in links] == ["online", "offline", "cant_tell"]


def test_last_heard_is_the_same_on_the_node_and_power_pages(registry):
    """A Node's last heard is Central's time of its last read the Node answered, as its link told the store
    when it lost the Node (`node_links.last_heard_at`): never the Node's newest statement, which on a quiet
    Node can be hours older, nor when the hub noticed its leaf go. The Node's page and its Frame's power page
    serve the one value, by the one rule: only while the Node reads Offline.

    Mutation probes: read `max(recorded_at)` again in display_store.py (or in `bus_links_in`) -> the newest
    statement's time, fails; serve it while linked and not read (Can't tell) -> fails; serve it whenever the
    leaf is gone (`linked is False`), the hub unreachable included -> fails."""
    boots = _rig(registry)
    Host(registry, boots)
    enroll(registry, count=1, device_id=DEVICE_ID)
    frame(registry, "hall")
    registry.bind("hall", DEVICE_ID, "HDMI-A-1", expected_generation=0, by="console")
    with registry.db.transaction() as conn:
        record_presence_in(conn, {DEVICE_ID: True}, 100.0)
        record_hub_reachable_in(conn, True, times=ProcessTransactionClock(registry.clock))
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    reached(registry, SERIAL, HOST_LINE)
    metrics_on_line(registry, SERIAL, 50.0, 1)

    def both() -> tuple[str, float | None, float | None]:
        node = _device(hardware(registry).fleet_hosts())["layers"]["node"]
        return node["reach"], node["last_heard"], PgDisplayQueries(registry.db).frame_power("hall").last_heard_at

    assert both() == ("online", None, None)
    store = PgLinkStores(registry.db, {}).store(SERIAL, Pipe.FLEET)
    _in_a_thread(store.unreached(1791000123.5))          # the link's last answered read, told as it lost the Node
    assert both() == ("cant_tell", None, None)           # the leaf still held: not Offline yet
    with registry.db.transaction() as conn:
        record_presence_in(conn, {DEVICE_ID: False}, 900.0)      # its leaf went, noticed later
    assert both() == ("offline", 1791000123.5, 1791000123.5)
    # The leaf gone while the hub cannot be reached: Central cannot tell, so neither page says when.
    with registry.db.transaction() as conn:
        record_hub_reachable_in(conn, False, times=ProcessTransactionClock(registry.clock))
    assert both() == ("cant_tell", None, None)
    with registry.db.transaction() as conn:
        record_hub_reachable_in(conn, True, times=ProcessTransactionClock(registry.clock))
    assert both() == ("offline", 1791000123.5, 1791000123.5)
    with registry.db.transaction() as conn:
        newest = conn.execute("SELECT max(recorded_at) AS at FROM node_states WHERE device_id=%s",
                              (DEVICE_ID,)).fetchone()["at"]
        assert newest != 1791000123.5
        assert bus_links_in(conn, (DEVICE_ID,))[DEVICE_ID]["last_heard"] == 1791000123.5


def test_g12_serves_each_nodes_layers_as_they_state_themselves(registry):
    """Decision 0038: the Node's release and boot, and its Player's word, as they are on the Node's
    bus now. A statement that does not decode counts as not stated; a bus that started anew drops what
    the ended one stated."""
    boots = _rig(registry)
    offered = Host(registry, boots).offer.base.tag
    boot = str(uuid4())
    node = encode_node_state(NodeState(serial=SERIAL, version="v2.1.0", boot=boot, kind="Raspberry Pi 5",
                                       start=StartStep(step=StartStepName.DONE, failed=None), wrong=(NodeFault.LOW_POWER,)))
    player = PlayerState(state=PlayerWord.RUNNING, boot=boot, run=f"{boot}.1", version="2.1.0", notes=(),
                         last_restart=None)
    with registry.db.transaction() as conn:
        record_presence_in(conn, {DEVICE_ID: True}, 100.0)
        record_hub_reachable_in(conn, True, times=ProcessTransactionClock(registry.clock))
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    on_line(registry, SERIAL, HOST_NODE_KEY, node, 1)
    on_line(registry, SERIAL, PLAYER_STATE_KEY, encode_player_state(player), 1, line=APPS_LINE)
    observations = hardware(registry)
    assert _device(observations.fleet_hosts())["layers"]["node"]["reach"] == "cant_tell"   # linked, not read yet
    reached(registry, SERIAL, HOST_LINE, APPS_LINE)
    read = observations.fleet_hosts()
    layers = _device(read)["layers"]
    assert layers["node"] == {
        "reach": "online", "version": "v2.1.0", "boot": boot, "kind": "Raspberry Pi 5",
        "start": {"step": "done", "failed": None}, "wrong": ["low_power"], "since": layers["node"]["since"],
        "last_heard": None, "offered_release": offered}     # the release Central offered at its boot
    assert 0 <= read["read_at"] - layers["node"]["since"] < 60
    assert (layers["player"]["state"], layers["player"]["version"]) == ("running", "2.1.0")
    assert 0 <= read["read_at"] - layers["player"]["since"] < 60
    on_line(registry, SERIAL, PLAYER_STATE_KEY, b"{}", 2, line=APPS_LINE)
    layers = _device(observations.fleet_hosts())["layers"]
    assert (layers["node"]["reach"], layers["player"]["state"]) == ("online", "cant_tell")
    reached(registry, SERIAL, HOST_LINE, epoch="another")       # the bus started anew, no apps line yet
    assert _device(observations.fleet_hosts())["layers"]["node"] == {
        "reach": "online", "version": None, "boot": None, "kind": None, "start": None, "wrong": "cant_tell",
        "since": None, "last_heard": None, "offered_release": offered}
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM node_states WHERE device_id=%s", (DEVICE_ID,)).fetchone()["n"] == 0


def test_the_hubs_reachability_is_written_only_when_it_changes(registry):
    """Mutation probe (H1): make `Singleton.write_in` skip its equality check -> revision 2."""
    times = ProcessTransactionClock(registry.clock)
    with registry.db.transaction() as conn:
        record_hub_reachable_in(conn, True, times=times)
    registry.clock.advance(5)
    with registry.db.transaction() as conn:
        record_hub_reachable_in(conn, True, times=times)
        assert conn.execute("SELECT pg_current_xact_id_if_assigned() AS x").fetchone()["x"] is None
        stored = HUB_REACHABILITY.read_in(conn)
    assert (stored.revision, stored.changed_at, stored.changed_by) == (1, 1000.0, "central")
    with registry.db.transaction() as conn:
        record_hub_reachable_in(conn, False, times=times)
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
        assert HUB_REACHABILITY.read_in(conn).revision == 2
    assert _device_hub(registry) == "unreachable"


def _device_hub(registry) -> str:
    with registry.db.transaction() as conn:
        return bus_links_in(conn, [DEVICE_ID])[DEVICE_ID]["hub"]


def test_a_held_device_fence_does_not_block_g12(registry):
    boots = _rig(registry)
    Host(registry, boots)
    metrics_on_line(registry, SERIAL, 50.0, 1)
    held, release = threading.Event(), threading.Event()

    def hold():
        with registry.db.transaction() as conn:
            fence_in(conn, DEVICE_ID, "change")
            conn.execute("SELECT 1 FROM devices WHERE device_id=%s FOR UPDATE", (DEVICE_ID,))
            held.set()
            release.wait(30)

    holder = threading.Thread(target=hold)
    holder.start()
    try:
        assert held.wait(10)
        started = time.monotonic()
        read = hardware(registry).fleet_hosts()
        assert time.monotonic() - started < 2
        assert _device(read)["host"] is not None
    finally:
        release.set()
        holder.join()


def test_g12_route_access(registry):
    boots = _rig(registry)
    Host(registry, boots)
    metrics_on_line(registry, SERIAL, 50.0, 1)
    app = create_app(registry.db, registry.clock, ADMIN)
    with TestClient(app) as client:
        assert client.get("/v1/operator/node/hosts").status_code == 401
        player = {"Authorization": "Bearer " + uuid4().hex + uuid4().hex}   # not the operator's token
        assert client.get("/v1/operator/node/hosts", headers=player).status_code == 401
        response = client.get("/v1/operator/node/hosts", headers={"Authorization": "Bearer " + ADMIN})
        assert response.status_code == 200, response.text
        assert _device(response.json())["host"]["metrics"][0]["name"] == "soc_temperature"


class _Hub:
    """HubAdmin and WallWriter as FleetHub's look asks them: the hub's server id and the leaves it holds."""

    def __init__(self, identity: str, linked: frozenset[str]) -> None:
        self.server, self.leaves = identity, linked

    async def identity(self) -> str:
        return self.server

    async def linked(self) -> frozenset[str]:
        return self.leaves

    async def reload(self) -> None:
        pass

    async def ensure(self) -> None:
        pass

    async def unlink(self, _accounts) -> None:
        pass

    async def close(self) -> None:
        pass


def test_a_hub_that_came_back_does_not_take_a_leaf_not_back_yet_for_a_node_gone(registry, tmp_path):
    """The bench: for about 2 s after the hub came back, the Node read Offline and Home listed its Frame,
    though the Node never left. A look at a hub it has not looked at before (it restarted, or the worker
    did) records only the leaves the hub holds: a leaf not back yet is not a Node gone. The next look at
    the same hub records every leaf. A Node linked and not read yet reads Can't tell.

    Mutation probes: record every leaf at the first look -> Offline at once, fails; never record a leaf
    gone -> the second look still reads linked, fails."""
    from central.fleet.node_bus_hub import HUB_LISTENERS, FleetHub
    from central.fleet.node_layers import node_layers_in
    from central.infra.node_link_store import PgWallMarks
    from contracts.node_link import account_id
    from nodeapi.buffers import KeyTable

    boots = _rig(registry)
    Host(registry, boots)
    with registry.db.transaction() as conn:
        conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES (now())")
    fleet = FleetHub(registry.db, "nats://127.0.0.1:1", tmp_path / "hub.json", HUB_LISTENERS, KeyTable({"timing": 4096}),
                     PgWallMarks(registry.db, lambda: None), [])

    def look(identity: str, *serials: str) -> tuple[bool | None, str]:
        fleet._admin = fleet._writer = _Hub(identity, frozenset(account_id(serial) for serial in serials))
        asyncio.run(fleet._look())
        with registry.db.transaction() as conn:
            link = bus_links_in(conn, (DEVICE_ID,))[DEVICE_ID]
            return link["linked"], node_layers_in(conn, {DEVICE_ID: link}, {})[DEVICE_ID].node.reach

    assert look("hub-1") == (None, "cant_tell")              # the worker's first look: nothing is known yet
    assert look("hub-1", SERIAL) == (True, "cant_tell")       # linked, its bus not read yet
    reached(registry, SERIAL, HOST_LINE)
    assert look("hub-1", SERIAL) == (True, "online")
    _in_a_thread(PgLinkStores(registry.db, {}).store(SERIAL, Pipe.FLEET).unreached())   # the hub went
    assert look("hub-2") == (True, "cant_tell")               # it came back, the Node's leaf not yet
    assert look("hub-2") == (False, "offline")                # the same hub, a whole look: the leaf is gone
    assert look("hub-2", SERIAL) == (True, "cant_tell")
