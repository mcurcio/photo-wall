"""137 (decision 0038, step 8) over rows seeded at the schema before it, in raw SQL: a retirement is its
Node's alone. A Player marked retired while its Node was not (written before 134) retires its Node, also
one that still feeds a Frame; every other Node, and every Player but for the column, stays as it was.

Mutation probes: leave the UPDATE out -> the Player retired alone loses its retirement; raise no
generation in it -> the same test fails; drop `d.retired_at IS NULL` -> a Node retired before is written again.
"""
from __future__ import annotations

import pytest
from support.devices import seed_device
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db

LIVE, RETIRED, ALONE, FEEDING, NO_PLAYER = "node-live", "node-retired", "node-alone", "node-feeding", "node-no-player"
#         device: (the Node's retirement, its Player's)
SEEDED = {LIVE: (None, None), RETIRED: (50.0, 51.0), ALONE: (None, 60.0), FEEDING: (None, 70.0)}


def _seed(conn) -> None:
    seed_device(conn, NO_PLAYER, NO_PLAYER, at=5)
    for device, (node, player) in SEEDED.items():
        seed_device(conn, device, device, at=5, retired_at=node)
        conn.execute("INSERT INTO players(id, public_key, token_hash, registered_at, last_seen, retired_at, device_id, "
                     "authority_epoch, created_at, created_by, changed_at, changed_by) "
                     "VALUES (%s, %s, %s, 10, 20, %s, %s, 3, 10, 'node', 20, 'node')",
                     (f"p-{device}", f"key-{device}", f"hash-{device}", player, device))
    conn.execute("INSERT INTO outputs(device_id, output_id, observation, created_at, created_by, changed_at, changed_by) "
                 "VALUES (%s, 'HDMI-A-1', '{}', 1, 'node', 1, 'node')", (FEEDING,))
    conn.execute("INSERT INTO walls(surface_id, name, created_at, created_by, changed_at, changed_by) "
                 "VALUES ('w-137', 'Wall', 1, 'console', 1, 'console')")
    conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, device_id, output_id, "
                 "created_at, created_by, changed_at, changed_by) VALUES ('fed', 'w-137', 0, 0, '{}', 'Fed', '{}', %s, "
                 "'HDMI-A-1', 1, 'console', 1, 'console')", (FEEDING,))


def _rows(conn, table: str) -> dict[str, dict]:
    return {row["device_id"]: dict(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()}  # noqa: S608


@pytest.fixture(scope="module")
def migrated(database_provisioner):
    """(devices and players before, the same after, the migrated database)."""
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "137")
            with db.transaction() as conn:
                _seed(conn)
                before = {table: _rows(conn, table) for table in ("devices", "players")}
            migrate_before(db, "138")
            with db.transaction() as conn:
                after = {table: _rows(conn, table) for table in before}
            yield before, after, db
        finally:
            db.close()


@pytest.mark.parametrize("device", (ALONE, FEEDING))
def test_137_a_player_retired_alone_retires_its_node(migrated, device):
    before, after, _ = migrated
    was, now = before["devices"][device], dict(after["devices"][device])
    assert now.pop("changed_at") > 1_700_000_000
    assert now == {**{column: value for column, value in was.items() if column != "changed_at"},
                   "retired_at": SEEDED[device][1], "generation": was["generation"] + 1, "changed_by": "central"}


@pytest.mark.parametrize("device", (LIVE, RETIRED, NO_PLAYER))
def test_137_leaves_every_other_node_as_it_was(migrated, device):
    before, after, _ = migrated
    assert after["devices"][device] == before["devices"][device]


def test_137_takes_the_column_from_the_players_and_nothing_else(migrated):
    before, after, db = migrated
    assert after["players"] == {device: {column: value for column, value in row.items() if column != "retired_at"}
                                for device, row in before["players"].items()}
    db.migrate()                # the whole migrator again: nothing of it runs twice
    with db.transaction() as conn:
        final = {table: _rows(conn, table) for table in after}
    # What later migrations add to `devices` is theirs (151).
    assert {table: {key: {column: row[column] for column in after[table][key]} for key, row in rows.items()}
            for table, rows in final.items()} == after
