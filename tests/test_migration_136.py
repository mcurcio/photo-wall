"""Migration 136: a Pi's light sensor is named by its Node (decision 0038, step 4).

Seeded at the schema before it: the house's setup document with two Pis' Sensors, a Home Assistant
Sensor, a Sensor whose address no Player has, and a light and a colour sensor that name a Pi; and the
facts kept for them. After it, every Pi reference names the Node, in both stores, and nothing else
moved. Mutation probe: 136 leaves the document's reference -> the Sensors still name the Players.
"""
from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db

NODE, OTHER = "device-" + "a" * 64, "device-" + "b" * 64
PLAYERS = {"p-a": NODE, "p-b": OTHER}
ENTITY = "sensor.daylight_illuminance"
HA, PI = "home-assistant", "pi"


def _at(source: str, address: str) -> dict:
    return {"source": source, "address": address}


def _setup(of) -> dict:
    """The setup document with each Pi named by `of(player id)`."""
    return {
        "lights": {"lamp": {"light": {"kind": "reported", "name": "Lamp", "reporter": _at(PI, of("p-a"))}},
                   "spot": {"light": {"kind": "reported", "name": "Spot", "reporter": _at(HA, "light.spot")}},
                   "room": {"light": {"kind": "fixed", "name": "Room"}}},
        "sensors": {"one": {"name": "One", "at": _at(PI, of("p-a")), "ordinal": 0},
                    "two": {"name": "Two", "at": _at(PI, of("p-b")), "ordinal": 1},
                    "window": {"name": "Window", "at": _at(HA, ENTITY), "ordinal": 2},
                    "gone": {"name": "Gone", "at": _at(PI, "p-unknown"), "ordinal": 3}},
        "colour_sensors": {"sky": {"name": "Sky", "at": _at(PI, of("p-b"))}}}


def _seed(conn) -> None:
    for player, device in PLAYERS.items():
        conn.execute("INSERT INTO devices(device_id, serial, first_seen, last_seen, generation, created_at, created_by, "
                     "changed_at, changed_by) VALUES (%s, %s, 1, 2, 1, 1, 'node', 1, 'node')", (device, f"serial-{player}"))
        conn.execute("INSERT INTO players(id, public_key, token_hash, registered_at, last_seen, device_id, "
                     "authority_epoch, created_at, created_by, changed_at, changed_by) "
                     "VALUES (%s, %s, %s, 1, 2, %s, 1, 1, 'node', 1, 'node')",
                     (player, f"key-{player}", f"hash-{player}", device))
    conn.execute("INSERT INTO singletons(name, document, revision, created_at, created_by, changed_at, changed_by) "
                 "VALUES ('room_light_setup', %s, 7, 1, 'console', 2, 'console') ON CONFLICT (name) DO UPDATE SET "
                 "document = EXCLUDED.document, revision = 7, changed_at = 2, changed_by = 'console'",
                 (Jsonb(_setup(lambda player: player)),))
    for kind, source, address in (("reading", PI, "p-a"), ("light", PI, "p-a"), ("reading", PI, "p-unknown"),
                                  ("reading", HA, ENTITY), ("reading", HA, "p-b")):
        conn.execute("INSERT INTO room_light_facts(kind, source, address, facts, heard_at, created_at, created_by, changed_at, "
                     "changed_by) VALUES (%s, %s, %s, '{\"kept\": 1}', 1, 1, 'node', 2, 'node')", (kind, source, address))


@pytest.fixture(scope="module")
def migrated(database_provisioner):
    """The database after migration 136, and what it held."""
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "136")
            with db.transaction() as conn:
                _seed(conn)
            migrate_before(db, "137")
            with db.transaction() as conn:
                setup = conn.execute("SELECT * FROM singletons WHERE name='room_light_setup'").fetchone()
                facts = conn.execute("SELECT * FROM room_light_facts ORDER BY kind, source, address").fetchall()
            yield setup, facts
        finally:
            db.close()


def test_every_pi_the_document_names_is_named_by_its_node_and_nothing_else_moved(migrated):
    setup, _ = migrated
    assert setup["document"] == _setup(PLAYERS.__getitem__)
    assert (setup["revision"], setup["changed_by"]) == (7, "central")


def test_the_kept_facts_move_with_the_reference_they_belong_to(migrated):
    _, facts = migrated
    assert [(row["kind"], row["source"], row["address"], row["changed_by"]) for row in facts] == [
        ("light", PI, NODE, "central"), ("reading", HA, "p-b", "node"), ("reading", HA, ENTITY, "node"),
        ("reading", PI, NODE, "central"), ("reading", PI, "p-unknown", "node")]
    assert all(row["facts"] == {"kept": 1} for row in facts)
