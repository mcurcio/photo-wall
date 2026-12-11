"""138 (Identify removed, owner 2026-12-11: "Remove") over rows seeded at the schema before it, in raw
SQL: the request's column goes, every row and every other column of a Player's show state stays.

Mutation probes: drop another column -> the row differs; delete the rows that hold a request -> it is missing.
"""
from __future__ import annotations

import pytest
from support.devices import seed_device
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db

ASKED, IDLE = "player-asked", "player-idle"
REQUEST = '{"request_id": "r-1", "output_id": "HDMI-A-2", "authority_epoch": 3, "created_at": 11, "expires_at": 26}'


def _seed(conn) -> None:
    for player, request in ((ASKED, REQUEST), (IDLE, None)):
        seed_device(conn, f"node-{player}", f"node-{player}", at=5)
        conn.execute("INSERT INTO players(id, public_key, token_hash, registered_at, last_seen, device_id, "
                     "authority_epoch, created_at, created_by, changed_at, changed_by) "
                     "VALUES (%s, %s, %s, 10, 20, %s, 3, 10, 'node', 20, 'node')",
                     (player, f"key-{player}", f"hash-{player}", f"node-{player}"))
        conn.execute("INSERT INTO player_show_state(player_id, authority_epoch, identify, created_at, created_by, "
                     "changed_at, changed_by) VALUES (%s, 3, %s, 10, 'console', 11, 'console')", (player, request))


def _rows(conn) -> dict[str, dict]:
    return {row["player_id"]: dict(row) for row in conn.execute("SELECT * FROM player_show_state").fetchall()}


def test_138_takes_the_request_and_leaves_every_players_show_state(database_provisioner):
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "138")
            with db.transaction() as conn:
                _seed(conn)
                before = _rows(conn)
            assert before[ASKED]["identify"]["request_id"] == "r-1"
            migrate_before(db, "139")
            with db.transaction() as conn:
                after = _rows(conn)
            assert after == {player: {column: value for column, value in row.items() if column != "identify"}
                             for player, row in before.items()}
            db.migrate()                # the whole migrator again: nothing of it runs twice
        finally:
            db.close()
