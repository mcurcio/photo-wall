"""The fleet host read as Hardware needs it (decision 0038 step 6): `GET /v1/operator/node/hosts` over the
real routes, stores and link store, for a house of Nodes that each stand differently; what is asked of a
Node now; and the states Central drops when it reads a Node's bus again.

Mutation probes: `installs_restarting_in` left out of what is under way -> the Node that installs counts;
`request_under_way` hides a fault -> the hot Node that reboots counts for nothing; `reached` drops the
Show pipe's lines -> the Player's Frame reports go; it keeps a line no Node has -> the one gone stays.
"""
from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from support.devices import seed_device
from support.house_time import UTC_HOUSE, set_house
from support.node_statements import (
    BOOT,
    EPOCH,
    MNN,
    PORT,
    SINCE,
    black_port,
    display_says,
    display_state,
    frame_report,
    frames_say,
    node_says,
    node_state,
    on_the_hub,
    player_says,
    player_state,
    port_out,
    port_says,
    port_state,
    read_by_central,
)
from support.pi_reboots import ask_reboot, reboot_queue
from test_node_boot import cold_setup
from test_registry import enroll, frame

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.db import DatabaseTransactionClock
from central.fleet.pi_reboot import NODE_REBOOT_SECONDS
from central.fleet.player_restart import (
    PLAYER_RESTART_KINDS,
    PLAYER_RESTART_SECONDS,
    restarts_under_way_in,
)
from central.infra.events import link_action_in
from central.infra.player_versions import installs_restarting_in
from central.infra.power_store import PgPower
from contracts.layers import DisplayWord, NodeFault, PlayerReason, PlayerStopped, PlayerWord
from contracts.node_link import Pipe, node_name

ADMIN = "hardware-read-operator-" + "x" * 32
HEADERS = {"Authorization": f"Bearer {ADMIN}"}
pytestmark = pytest.mark.db


def node(registry, serial: str, frame_id: str | None = None) -> SimpleNamespace:
    """An enrolled Node, its HDMI 1 feeding `frame_id` (None: a spare)."""
    device = device_id_for_serial(serial)
    with registry.db.transaction() as conn:
        seed_device(conn, device, serial)
    enroll(registry, device_id=device)
    if frame_id is not None:
        frame(registry, frame_id)
        registry.bind(frame_id, device, PORT, expected_generation=0, by="console")
    return SimpleNamespace(serial=serial, device=device)


def well(registry, one: SimpleNamespace, frame_id: str | None = None) -> None:
    """It states everything, and nothing is wrong."""
    node_says(registry, node_state(one.serial))
    player_says(registry, one.serial, player_state())
    if frame_id is not None:
        port_says(registry, one.serial, port_state())
        display_says(registry, one.serial, display_state())
        frames_say(registry, one.serial, frame_report(frame_id))


def restart_asked(conn, device: str) -> None:
    link_action_in(conn, device, Pipe.FLEET, PLAYER_RESTART_KINDS.asked,
                   {"request_id": str(uuid4()), "by": "console", "boot": BOOT, "run": None})


def installing(registry, one: SimpleNamespace, deployment: UUID, step: str, since: float) -> None:
    """The Node's row as central/infra/player_versions.py leaves it at `step` of an install of `deployment`."""
    with registry.db.transaction() as conn:
        assert conn.execute("UPDATE devices SET deployment_id=%s, version_changed_at=%s, install=%s, changed_at=%s, "
                            "install_request_id=%s WHERE device_id=%s",
                            (deployment, since, step, since, None if step == "downloading" else str(uuid4()), one.device)).rowcount == 1


def hosts(registry, client: TestClient) -> tuple[dict, dict[str, dict]]:
    """The read, and its devices by serial."""
    read = client.get("/v1/operator/node/hosts", headers=HEADERS)
    assert read.status_code == 200, read.text
    return read.json(), {device["serial"]: device for device in read.json()["devices"]}


def test_the_house_reads_row_by_row_and_counts_the_rows_that_need_a_person(registry):
    """A well Node; a hot one whose HDMI 1 is out; a spare that is offline; one on the released
    version, which states nothing; and one that is rebooting."""
    set_house(registry.db, UTC_HOUSE)
    reboot_queue(registry.db)
    fine, hot = node(registry, "c0ffee01", "hall"), node(registry, "c0ffee02", "porch")
    spare, released, rebooting = node(registry, "c0ffee03"), node(registry, "c0ffee04", "attic"), node(registry, "c0ffee05", "den")
    on_the_hub(registry, *(one.serial for one in (fine, hot, spare, released, rebooting)))
    well(registry, fine, "hall")
    for one in (spare, rebooting):
        well(registry, one)
    node_says(registry, node_state(hot.serial, wrong=(NodeFault.TOO_HOT,)))
    player_says(registry, hot.serial, player_state())
    port_says(registry, hot.serial, port_out())
    display_says(registry, hot.serial, display_state(word=DisplayWord.CANT_TELL))
    for one in (fine, hot, released, rebooting):
        read_by_central(registry, one.serial)
    ask_reboot(registry.db, registry.clock, rebooting.device, uuid4())
    on_the_hub(registry, spare.serial, rebooting.serial, linked=False, at=950.0)

    with TestClient(create_app(registry.db, registry.clock, ADMIN)) as client:
        read, devices = hosts(registry, client)
        assert {serial: [(need["layer"], need["word"], need["severity"]) for need in device["needs_you"]]
                for serial, device in devices.items()} == {
            fine.serial: [], hot.serial: [("node", "too_hot", "alarm"), ("port", "disconnected", "alarm")],
            spare.serial: [], released.serial: [], rebooting.serial: []}
        assert read["needs_you"] == {"count": 1, "severity": "alarm"}        # one row, two faults
        assert {serial: device["name"] for serial, device in devices.items()} == {
            serial: node_name(serial) for serial in devices}
        # The well one, word by word.
        layers = devices[fine.serial]["layers"]
        assert (layers["node"]["reach"], layers["player"]["state"]) == ("online", "running")
        port, other = layers["ports"]
        assert (other["output_id"], other["state"]) == ("HDMI-A-2", "cant_tell")       # known, and not stated
        assert (port["output_id"], port["state"], port["picture_size"], port["no_picture"], port["meant_off"]) == (
            PORT, "connected", [1920, 1080], None, False)
        assert port["display"]["identity"] == {"maker": MNN.maker, "product": MNN.product, "name": MNN.name, "serial": MNN.serial}
        # The released version: reached, and nothing of it is known.
        silent = devices[released.serial]["layers"]
        assert (silent["node"]["reach"], silent["node"]["wrong"], silent["player"]["state"],
                [(port["state"], port["display"]["state"]) for port in silent["ports"]]) == (
            "online", "cant_tell", "cant_tell", [("cant_tell", "cant_tell")] * 2)
        gone = devices[spare.serial]["layers"]["node"]
        with registry.db.transaction() as conn:          # its newest statement, never when its leaf went (950)
            said = conn.execute("SELECT max(recorded_at) AS at FROM node_states WHERE device_id=%s",
                                (spare.device,)).fetchone()["at"]
        assert (gone["reach"], gone["last_heard"], gone["wrong"]) == ("offline", said, "cant_tell")
        # Nothing was asked of it: the same Node counts once its Frame is missed.
        registry.bind("hall", fine.device, "HDMI-A-2", expected_generation=1, by="console")
        frame(registry, "cellar")
        registry.bind("cellar", spare.device, PORT, expected_generation=0, by="console")
        read, devices = hosts(registry, client)
        assert [need["word"] for need in devices[spare.serial]["needs_you"]] == ["offline"]
        assert read["needs_you"] == {"count": 2, "severity": "alarm"}


def test_a_dark_frame_says_why_and_central_names_it_when_its_node_was_told_nothing(registry):
    set_house(registry.db, UTC_HOUSE)
    one = node(registry, "c0ffee01", "hall")
    on_the_hub(registry, one.serial)
    read_by_central(registry, one.serial)
    well(registry, one, "hall")
    port_says(registry, one.serial, black_port())
    frames_say(registry, one.serial, frame_report("hall", showing=False, not_drawn=PlayerReason.NO_PLAN))
    with TestClient(create_app(registry.db, registry.clock, ADMIN)) as client:
        read, devices = hosts(registry, client)
        assert devices[one.serial]["layers"]["ports"][0]["no_picture"] == {
            "layer": "frame", "reason": "no_plan", "overdue": True, "since": SINCE}
        assert devices[one.serial]["needs_you"] == []                  # Central's fault, on Central's row
        told = [fault for fault in read["central"]["faults"] if fault["code"] == "no_instructions"]
        assert [fault["frames"] for fault in told] == [[{"id": "hall", "name": "Frame 1"}]]
        assert read["central"]["state"] == "at_fault" and read["needs_you"]["count"] == 1
        # All off: the display is meant to be off, and off it is not a fault.
        PgPower(registry.db, times=DatabaseTransactionClock()).all_off(uuid4(), by="console")
        display_says(registry, one.serial, display_state(word=DisplayWord.OFF))
        _, devices = hosts(registry, client)
        assert devices[one.serial]["layers"]["ports"][0]["meant_off"] is True and devices[one.serial]["needs_you"] == []


def test_what_is_asked_of_a_node_waits_for_its_end_and_hides_no_fault(registry):
    """A restart of its Player, and an install at its restart: the stopped Player, the Node that is gone,
    count for nothing while it runs; the heat does."""
    set_house(registry.db, UTC_HOUSE)
    release = cold_setup(registry)[1].deployment_id
    one = node(registry, "c0ffee01", "hall")
    on_the_hub(registry, one.serial)
    read_by_central(registry, one.serial)
    node_says(registry, node_state(one.serial, wrong=(NodeFault.TOO_HOT,)))
    player_says(registry, one.serial, player_state(PlayerWord.STOPPED, why_stopped=PlayerStopped.ENDED))
    with TestClient(create_app(registry.db, registry.clock, ADMIN)) as client:
        def words() -> list[str]:
            return [need["word"] for need in hosts(registry, client)[1][one.serial]["needs_you"]]
        assert words() == ["too_hot", "stopped"]
        with registry.db.transaction() as conn:
            restart_asked(conn, one.device)
        assert words() == ["too_hot"]
        with registry.db.transaction() as conn:
            conn.execute("DELETE FROM events")
        assert words() == ["too_hot", "stopped"]
        installing(registry, one, release, "downloading", registry.clock.utc())        # nothing happens on the Node yet
        assert words() == ["too_hot", "stopped"]
        installing(registry, one, release, "restarting", registry.clock.utc())
        assert words() == ["too_hot"]


def test_an_ask_is_under_way_for_as_long_as_it_may_take(registry):
    release = cold_setup(registry)[1].deployment_id
    one, other = node(registry, "c0ffee01"), node(registry, "c0ffee02")
    now = registry.clock.utc()
    installing(registry, one, release, "restarting", now - NODE_REBOOT_SECONDS)
    with registry.db.transaction() as conn:
        assert installs_restarting_in(conn, now) == {one.device} and installs_restarting_in(conn, now + 1) == frozenset()
        assert restarts_under_way_in(conn) == frozenset()
        restart_asked(conn, other.device)
        assert restarts_under_way_in(conn) == {other.device}
        conn.execute("UPDATE events SET recorded_at = recorded_at - %s", (PLAYER_RESTART_SECONDS + 1,))
        assert restarts_under_way_in(conn) == frozenset()


def test_a_node_read_again_loses_the_states_of_lines_it_no_longer_has_and_no_others(registry):
    """A line this release's Nodes no longer have (the `health` line went so) keeps its last state for ever otherwise."""
    one, other = node(registry, "c0ffee01", "hall"), node(registry, "c0ffee02")
    well(registry, one, "hall")
    with registry.db.transaction() as conn:
        for device in (one.device, other.device):
            conn.execute("INSERT INTO node_states (device_id, stream, subject, epoch, seq, removed, headers, data, recorded_at) "
                         "VALUES (%s, 'KV_state_gone', 'x', %s, 1, false, '{}', '', 1.0)", (device, EPOCH))

    def kept() -> dict[str, set[str]]:
        with registry.db.transaction() as conn:
            rows = conn.execute("SELECT device_id, stream FROM node_states").fetchall()
        return {device: {row["stream"] for row in rows if row["device_id"] == device} for device in (one.device, other.device)}
    before = kept()
    read_by_central(registry, one.serial)
    assert kept() == {one.device: before[one.device] - {"KV_state_gone"}, other.device: before[other.device]}
    assert len(before[one.device]) == 5        # the host, apps, display and player lines, and the one gone
