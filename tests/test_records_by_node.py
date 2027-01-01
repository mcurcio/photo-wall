"""Central's records of a port and its Frame hang off the Node, not its Player (decision 0038, step 4).

A port is recorded when the Node reports it, Player or no Player; an enrolment records its Node; a
demo Player's Node is no hardware until a boot offer gives it a serial. Every report goes through
Central's link store and real judge, every enrolment and bind through the Registry.

Mutation probes: the judge returns when the Node has no Player -> nothing is there at enrolment;
`claim_new_device` ignores a missing serial -> the Node never appears on Hardware; it overwrites one
-> the second claim renames it; `_FLEET_HOSTS_SQL` drops its filter -> the demo Player appears;
`lost_in` names no Player, or another Node's -> the loss is missing or on the other Frame.
"""
from __future__ import annotations

import re
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from support.devices import node_of, seed_device
from support.node_statements import hardware
from support.output_report import report_modes
from support.trial_bus import documents_in, trials_of
from test_display_identity import SERIAL_DISPLAY, _report, _seen, enroll_pi
from test_display_picture_settings import _picture_report
from test_node_boot import cold_setup
from test_registry import enroll, frame

from central.content_catalog.catalog import device_id_for_serial
from central.coordination import Coordinator
from central.fleet.device_fence import claim_new_device
from central.infra.node_players import node_of_player_in, player_of_node_in
from central.infra.output_wakes import wake_every_node_in
from contracts.node_boot import NodeBootRequestV2
from contracts.node_output import decode_output_document, output_document_key

SERIAL = "node-first"
DEVICE = device_id_for_serial(SERIAL)
DEMO = "demo-player"
PORT = "HDMI-A-1"


def _hosts(registry) -> dict[str, str]:
    """device id -> serial of every Node Hardware lists."""
    return {device["device_id"]: device["serial"] for device in hardware(registry).fleet_hosts()["devices"]}


@pytest.mark.db
def test_a_nodes_ports_are_recorded_before_its_player_enrols_and_are_there_for_it(registry):
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE, SERIAL)
    _report(registry, SERIAL, PORT, SERIAL_DISPLAY, current_mode=(1920, 1080))
    _picture_report(registry, serial=SERIAL, identity=SERIAL_DISPLAY)
    with registry.db.transaction() as conn:
        assert player_of_node_in(conn, DEVICE) is None
        [recorded] = conn.execute("SELECT output_id, connected, display_id, picture_report FROM outputs "
                                  "WHERE device_id=%s", (DEVICE,)).fetchall()
        unbound = decode_output_document(documents_in(conn, trials_of(registry), DEVICE)[output_document_key(PORT)])
    assert recorded["connected"] and recorded["display_id"] and recorded["picture_report"]["offered"]
    assert unbound.binding is None and unbound.turn == 0
    assert registry.inventory().outputs == ()        # the inventory lists what an enrolment named

    player = enroll_pi(registry, SERIAL)
    frame(registry)
    registry.bind("portrait", node_of(registry, player), PORT, expected_generation=0, by="console")
    assert _seen(registry, player, PORT)["display_id"] == recorded["display_id"]
    [bound] = registry.inventory().frames
    assert (bound.device_id, bound.output_id, bound.screen_px) == (DEVICE, PORT, (1920, 1080))
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT picture_report FROM outputs WHERE device_id=%s AND output_id=%s",
                            (DEVICE, PORT)).fetchone()["picture_report"] == recorded["picture_report"]


@pytest.mark.db
def test_a_node_with_no_player_is_woken_for_a_change_every_timetable_follows(registry):
    with psycopg.connect(registry.db.dsn, autocommit=True) as listener:
        listener.execute("LISTEN photo_wall_output_documents")
        with registry.db.transaction() as conn:
            seed_device(conn, DEVICE, SERIAL)
            seed_device(conn, "retired", "retired", retired_at=5)
            wake_every_node_in(conn)
        assert [notice.payload for notice in listener.notifies(timeout=2, stop_after=1)] == [DEVICE]
        assert [notice.payload for notice in listener.notifies(timeout=0.1)] == []


@pytest.mark.db
def test_a_demo_player_enrols_binds_shows_and_retires_and_is_never_hardware(registry):
    identity, _, _ = enroll(registry, device_id=DEMO, report=False)
    frame(registry)
    registry.bind("portrait", node_of(registry, identity["player_id"]), PORT, expected_generation=0, by="console")
    report_modes(registry, DEMO, (PORT,), (1920, 1080))
    [binding] = registry.bindings_for(identity["player_id"], identity["authority_epoch"], include_unvalidated=True)
    assert (binding.frame_id, binding.output_id) == ("portrait", PORT)
    assert _hosts(registry) == {}
    registry.unbind("portrait", expected_generation=1, by="console")
    registry.retire(node_of(registry, identity["player_id"]), by="console")
    inventory = registry.inventory()
    assert [(player.id, player.retired_at is not None) for player in inventory.players] == [(identity["player_id"], True)]
    assert {output.device_id for output in inventory.outputs} == {DEMO}   # still listed, as its own
    assert _hosts(registry) == {}


@pytest.mark.db
def test_a_node_whose_player_enrolled_first_gets_its_serial_at_its_first_boot_offer(registry):
    service, _ = cold_setup(registry)
    serial = "player-first"
    device = device_id_for_serial(serial)
    identity, _, _ = enroll(registry, device_id=device, report=False)
    assert device not in _hosts(registry)
    with pytest.raises(Exception, match="node_boot_policy_unconfigured"):      # no version kept for it: still claimed
        service.offer(NodeBootRequestV2(serial, uuid4(), "b" * 64))
    assert _hosts(registry)[device] == serial
    with registry.db.transaction() as conn:
        claim_new_device(conn, device_id=device, serial="another", now=2000.0)
        claim_new_device(conn, device_id=device, serial=None, now=2000.0)
        assert node_of_player_in(conn, identity["player_id"]) == device
    assert _hosts(registry)[device] == serial


def _losses(registry) -> list[tuple[str, str]]:
    """(Frame, Player) of every loss that fences a binding now."""
    with registry.db.transaction() as conn:
        return [(loss.frame_id, loss.device_id) for loss in Coordinator.output_interruptions_in(conn)]


@pytest.mark.db
def test_a_loss_is_the_session_of_the_node_that_lost_the_screen(registry):
    """Two Nodes, a Frame on the same port of each: an unplug on one fences its Frame alone, and the
    other's reconnection resolves nothing."""
    for name in ("one", "two"):
        player, _, _ = enroll(registry, device_id=f"node-{name}", size=(1920, 1080))
        frame(registry, name)
        registry.bind(name, node_of(registry, player["player_id"]), PORT, expected_generation=0, by="console")
    lost = [("two", "node-two")]
    report_modes(registry, "node-two", (PORT,), None)
    assert _losses(registry) == lost
    report_modes(registry, "node-one", (PORT,), None)
    report_modes(registry, "node-one", (PORT,), (1920, 1080))
    assert _losses(registry) == lost


# Every place in Central that reads `players` (itself or through ENROLLED_PLAYERS), and what it reads there: the Player's own. A port or
# a Frame joins its Player in central/infra/node_players.py alone.
_PLAYERS_READ = {
    "central/coordination.py": (1, "its losses' session"),
    "central/infra/node_link_latest.py": (1, "what an enrolled Player's line states: who is enrolled, the values from the process's copy"),
    "central/infra/own_show_store.py": (1, "the Player's id, which a Node's own show is stated for"),
    "central/infra/plan_offer_store.py": (1, "the Player's newest offer in its current epoch"),
    "central/infra/player_contact_store.py": (1, "when the Player was last heard"),
    "central/infra/wall_action_store.py": (1, "the Player's newest offer, for what each Frame shows now"),
    "central/installation_repository.py": (3, "the Player's session"),
    "central/readiness_diagnostics.py": (1, "the Player's readiness"),
    "central/registry.py": (6, "the Player's enrolment, control session and retirement"),
}


def test_only_the_players_own_records_are_read_from_players():
    root = Path(__file__).resolve().parents[1]
    found = {}
    for path in (root / "central").rglob("*.py"):
        name = path.relative_to(root).as_posix()
        hits = len(re.findall(r"\b(?:JOIN|FROM) \(?(?:players\b|\{ENROLLED_PLAYERS\})", path.read_text()))
        if hits and name != "central/infra/node_players.py":
            found[name] = hits
    assert found == {name: count for name, (count, _) in _PLAYERS_READ.items()}
