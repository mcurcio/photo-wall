"""A version per Pi (Q2 A, 2026-10-16; central/infra/player_versions.py) through Central's real routes:
the Releases page's three routes, each Pi's boot offer, the install's restart and progress, and the
keep set. Releases are ingested by the real sync from a mock upstream; the app's cache is the sync
world's, so both read one readiness.

C5: two enrolled Pis; Install on A moves only A's next offer; its refusals; Update the wall sets both
and reboots none; a Pi with no version boots the newest ready stable release; the keep set holds every
Pi's version and previous.
"""
from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from runtime_fakes import apply_procrastinate_schema
from support.pi_reboots import (
    BOOT,
    NEXT_BOOT,
    RecordingReboot,
    StatingNode,
    ask_reboot,
    run_queued,
)
from test_node_boot import enroll
from test_node_release_catalog import store_files
from test_node_release_ingest import Upstream, make_sync_world, node_upload, sync
from test_registry import ADMIN

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.fleet.pi_reboot import (
    NODE_REBOOT_SECONDS,
    RebootFailure,
    RebootStateName,
    newest_reboot_in,
)
from central.infra.job_queue import task_name
from central.infra.node_releases import wanted_deployments
from central.infra.player_versions import InstallEnds, installs_in
from central.infra.release_wakes import RELEASES_CHANNEL
from central.kernel.job_types import RebootPi
from contracts.layers import NodeRebootOutcome
from contracts.node_boot import NodeBootRequestV2, encode_node_boot_request, parse_node_boot_offer
from contracts.node_state import HOST_LINE
from nodeapi.buffers import state_stream

HEADERS = {"Authorization": "Bearer " + ADMIN}
A, B = "pi-a", "pi-b"


@pytest.fixture
def wall(registry, tmp_path):
    """Two enrolled Pis; v2.0.0 and v2.1.0 ready, v2.2.0 downloading, v2.3.0 not deployable; the app
    over the same cache. (client, world, uploads, upstream)."""
    apply_procrastinate_schema(registry.db.dsn)
    upstream = Upstream()
    uploads = {tag: node_upload(tag) for tag in ("v2.0.0", "v2.1.0", "v2.2.0")}
    for upload in uploads.values():
        upstream.put(upload)
    upstream.put(node_upload("v2.3.0"), manifest=b"[]")
    world = make_sync_world(registry, tmp_path)(upstream)
    sync(world)
    store_files(world, uploads["v2.0.0"])
    store_files(world, uploads["v2.1.0"])
    for serial in (A, B):
        enroll(registry.db, serial, registry.clock.utc())
    app = create_app(registry.db, registry.clock, ADMIN, cache_root=tmp_path)
    with TestClient(app) as client:
        yield client, world, uploads, upstream


def _offer(client, serial: str):
    answer = client.post("/v2/node/boot-offers", content=encode_node_boot_request(
        NodeBootRequestV2(serial, uuid4(), uuid4().hex + uuid4().hex)))
    assert answer.status_code == 200, answer.text
    return parse_node_boot_offer(answer.content)


def _install(client, serial: str, version: str):
    return client.post(f"/v1/operator/players/{serial}/install", json={"version": version}, headers=HEADERS)


def _pis(client) -> dict[str, dict]:
    page = client.get("/v1/operator/releases", headers=HEADERS)
    assert page.status_code == 200, page.text
    return {pi["serial"]: pi for pi in page.json()["players"]}


def _rows(registry, sql: str, params=()) -> list[dict]:
    with registry.db.transaction() as conn:
        return conn.execute(sql, params).fetchall()


def test_install_on_one_pi_moves_only_that_pis_next_offer(registry, wall):
    """Mutation probes: boot_deployment_in ignores the Pi's version -> A's offer carries v2.1.0;
    install writes every Pi -> B's offer moves too."""
    client, *_ = wall
    # No version yet: both boot the newest READY stable release (v2.2.0 still downloads), which their
    # first offers record as their versions.
    assert {serial: _offer(client, serial).base.tag for serial in (A, B)} == {A: "v2.1.0", B: "v2.1.0"}
    assert client.get("/v1/operator/releases", headers=HEADERS).json()["default"] == "v2.1.0"
    started = _install(client, A, "v2.0.0")
    assert started.status_code == 200, started.text
    assert started.json() == {"kind": "started", "serial": A, "version": "v2.0.0", "install": "restarting"}
    assert _offer(client, A).base.tag == "v2.0.0"
    assert _offer(client, B).base.tag == "v2.1.0"
    pis = _pis(client)
    assert (pis[A]["version"], pis[A]["chosen"], pis[A]["previous"]) == ("v2.0.0", True, "v2.1.0")
    assert (pis[B]["version"], pis[B]["chosen"]) == ("v2.1.0", True)   # recorded by its first boot offer


@pytest.mark.parametrize("serial, version, status, code", [
    ("pi-unknown", "v2.0.0", 404, "unknown_player"),
    (A, "v9.9.9", 404, "unknown_version"),
    (A, "v2.3.0", 409, "not_deployable"),
])
def test_installs_refusals(registry, wall, serial, version, status, code):
    client, *_ = wall
    refused = _install(client, serial, version)
    assert (refused.status_code, refused.json()) == (status, {"error": code})
    assert _rows(registry, "SELECT device_id FROM devices WHERE deployment_id IS NOT NULL") == []   # refused before any write


def test_update_the_wall_sets_every_pi_and_restarts_none(registry, wall):
    client, *_ = wall
    _offer(client, A)   # A has booted: a reboot could go to it
    answer = client.put("/v1/operator/releases/wall", json={"version": "v2.0.0"}, headers=HEADERS)
    assert answer.status_code == 200, answer.text
    assert {pi["serial"]: (pi["version"], pi["chosen"], pi["install"]) for pi in answer.json()["players"]} == {
        A: ("v2.0.0", True, None), B: ("v2.0.0", True, None)}
    assert _reboots(registry) == []
    refused = client.put("/v1/operator/releases/wall", json={"version": "v9.9.9"}, headers=HEADERS)
    assert (refused.status_code, refused.json()) == (404, {"error": "unknown_version"})


def _reboots(registry) -> list[dict]:
    """The queued `RebootPi` jobs' fields."""
    return [{key: row["args"][key] for key in ("device_id", "reason", "by", "boot", "version")} for row in _rows(
        registry, "SELECT args FROM procrastinate_jobs WHERE task_name=%s AND status='todo' ORDER BY id",
        (task_name(RebootPi),))]


DEVICE = device_id_for_serial(A)


@pytest.fixture
def node(registry, wall) -> StatingNode:
    """A's Node online, stating v2.1.0 and its boot, its statements judged as the worker judges them."""
    stating = StatingNode(registry.db, registry.clock, A, DEVICE, judges={state_stream(HOST_LINE): InstallEnds()})
    stating.states(BOOT, "v2.1.0")
    return stating


def _step(registry) -> str | None:
    """The step of A's install, as a Frame's status reads it."""
    with registry.db.read_snapshot() as conn:
        return installs_in(conn).get(DEVICE, (None, None))[0]


def _answer(registry, outcome: NodeRebootOutcome | None) -> None:
    pi = RecordingReboot()
    pi.outcome = outcome
    run_queued(registry.db, DEVICE, pi=pi)


def _reboot_of(registry):
    with registry.db.read_snapshot() as conn:
        return newest_reboot_in(conn, DEVICE).reboot


def test_an_install_restarts_its_pi_once_ready_and_ends_when_its_node_states_a_boot_of_the_version(registry, wall, node):
    """Mutation probes: `_reboot` publishes nothing -> no reboot queued; RebootPi queued per every
    field -> two reboots queued; `_ended` reads a constant -> the install never ends."""
    client, world, uploads, _ = wall
    assert _install(client, A, "v2.2.0").json()["install"] == "downloading"   # not ready: no restart yet
    assert _reboots(registry) == []
    versions = client.app.state.player_versions
    versions.advance_installs()
    assert _pis(client)[A]["install"] == "downloading"
    asked_at = registry.clock.utc()
    with registry.db.read_snapshot() as conn:      # a Frame's status reads the step and since when
        assert installs_in(conn) == {DEVICE: ("downloading", asked_at)}
    registry.clock.advance(100)
    store_files(world, uploads["v2.2.0"])
    versions.advance_installs()
    assert _pis(client)[A]["install"] == "restarting"
    with registry.db.read_snapshot() as conn:      # the step's own beginning, not the install's
        assert installs_in(conn) == {DEVICE: ("restarting", asked_at + 100)}
    assert _reboots(registry) == [{"device_id": DEVICE, "reason": "install:v2.2.0", "by": "central", "boot": BOOT,
                                   "version": "v2.2.0"}]
    # A second Install of it while that reboot is under way is that one, queued or run.
    assert _install(client, A, "v2.2.0").json()["install"] == "restarting"
    assert len(_reboots(registry)) == 1
    _answer(registry, NodeRebootOutcome.ACCEPTED)
    assert _install(client, A, "v2.2.0").json()["install"] == "restarting"
    assert _reboots(registry) == []
    node.states(BOOT, "v2.1.0", wrong=())
    versions.advance_installs()
    assert _step(registry) == "restarting"         # still the boot it was asked of
    # A's next boot is of the version, and the install ends.
    node.states(NEXT_BOOT, "v2.2.0")
    versions.advance_installs()
    assert _pis(client)[A]["install"] is None and _step(registry) is None
    assert _reboot_of(registry).state is RebootStateName.DONE


def test_an_install_ends_on_a_boot_of_another_version_and_its_reboot_says_so(registry, wall, node):
    """Acceptance 7."""
    client, *_ = wall
    assert _install(client, A, "v2.0.0").json()["install"] == "restarting"
    _answer(registry, NodeRebootOutcome.ACCEPTED)
    node.states(NEXT_BOOT, "v2.1.0")
    client.app.state.player_versions.advance_installs()
    assert _step(registry) is None
    assert (_reboot_of(registry).version, _reboot_of(registry).failure) == ("v2.0.0", RebootFailure.OTHER_VERSION)
    assert (_pis(client)[A]["version"], _offer(client, A).base.tag) == ("v2.0.0", "v2.0.0")     # its next boot takes it


def test_an_install_of_a_pi_central_does_not_hear_keeps_the_version_and_ends_not_delivered(registry, wall):
    """Acceptance 8: there is no boot to name, so nobody is asked."""
    client, *_ = wall
    assert _install(client, A, "v2.0.0").json()["install"] == "restarting"
    pi = RecordingReboot()
    job = run_queued(registry.db, DEVICE, pi=pi)
    assert pi.asked == [] and (job.boot, job.version) == ("", "v2.0.0")
    client.app.state.player_versions.advance_installs()
    assert _step(registry) is None and _pis(client)[A]["version"] == "v2.0.0"
    assert _reboot_of(registry).failure is RebootFailure.NOT_DELIVERED


def test_an_install_ends_once_its_reboot_is_late_and_the_reboot_goes_on_being_read(registry, wall, node):
    """A release from before the Node stated its boot (a rollback) never says it started, so nothing else
    would end its install (the test Node, 2026-12-10: "restarting onto it" for ever). Mutation probe: leave
    LATE out of `_ENDED` -> the install never ends."""
    client, *_ = wall
    _install(client, A, "v2.0.0")
    _answer(registry, NodeRebootOutcome.ACCEPTED)
    client.app.state.player_versions.advance_installs()
    assert _step(registry) == "restarting"
    with registry.db.transaction() as conn:
        conn.execute("UPDATE events SET recorded_at = recorded_at - %s WHERE kind='link-action'", (NODE_REBOOT_SECONDS + 1,))
    assert _reboot_of(registry).state is RebootStateName.LATE
    client.app.state.player_versions.advance_installs()
    assert _step(registry) is None and _pis(client)[A]["version"] == "v2.0.0"
    node.states(NEXT_BOOT, "v2.0.0")                         # it was only slow
    assert _reboot_of(registry).state is RebootStateName.DONE


def test_an_install_waits_for_another_reboot_of_its_pi_that_is_queued(registry, wall, node):
    client, *_ = wall
    ask_reboot(registry.db, registry.clock, DEVICE, uuid4())
    assert _install(client, A, "v2.0.0").json()["install"] == "downloading"
    versions = client.app.state.player_versions
    versions.advance_installs()
    assert _step(registry) == "downloading" and [job["version"] for job in _reboots(registry)] == [""]
    _answer(registry, None)
    versions.advance_installs()
    assert _step(registry) == "restarting" and [job["version"] for job in _reboots(registry)] == ["v2.0.0"]


def test_what_ends_an_install_wakes_the_look_that_ends_it(registry, wall, node):
    """Its Node's statement, and an outcome that brings none (not delivered). A person's reboot wakes it by
    its outcome alone, for an Install queued behind it; its Node's statement ends no Install."""
    client, *_ = wall
    with psycopg.connect(registry.db.dsn, autocommit=True) as heard:
        heard.execute(f"LISTEN {RELEASES_CHANNEL}")

        def woken() -> int:
            return len(list(heard.notifies(timeout=.2)))
        ask_reboot(registry.db, registry.clock, DEVICE, uuid4())
        assert woken() == 0
        _answer(registry, None)
        assert woken() == 1
        node.states(BOOT, "v2.1.0", wrong=())
        assert woken() == 0
        _install(client, A, "v2.0.0")
        assert woken() > 0
        _answer(registry, None)
        assert woken() > 0
        node.states(NEXT_BOOT, "v2.0.0")
        assert woken() > 0


def test_the_keep_set_holds_every_pis_version_and_previous(registry, wall):
    """Mutation probe: kept() drops `previous` -> v2.0.0 leaves the keep set."""
    client, world, uploads, upstream = wall
    for tag in ("v2.4.0", "v2.5.0", "v2.6.0"):   # the window moves past every Pi's versions
        upstream.put(node_upload(tag))
    sync(world)
    assert _install(client, A, "v2.0.0").status_code == 200
    assert _install(client, A, "v2.1.0").status_code == 200
    assert _install(client, B, "v2.2.0").status_code == 200
    with registry.db.transaction() as conn:
        wanted = wanted_deployments(conn)
    assert {uploads["v2.1.0"].deployment_id, uploads["v2.2.0"].deployment_id} <= wanted.versions
    assert uploads["v2.0.0"].deployment_id in wanted.previous
    assert not {upload.deployment_id for upload in uploads.values()} & {d for _, d in wanted.window}
    assert {upload.deployment_id for upload in uploads.values()} <= wanted.deployments
