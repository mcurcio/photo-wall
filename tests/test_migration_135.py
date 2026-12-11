"""135 (decision 0038, step 3) over rows seeded at the schema before it: an install that was restarting its Pi
the old way ends (nothing will state its end) with its version kept, one still downloading goes on, and the
new column is set exactly while an install is `restarting`.

Mutation probe: drop the migration's UPDATE -> the restarting row fails the migration.
"""
from __future__ import annotations

from uuid import UUID

import psycopg
import pytest
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db

VERSION = UUID(int=135)
INSTALLS = {"node-a": "restarting", "node-b": "downloading", "node-c": None}


def _rows(db) -> dict[str, dict]:
    with db.transaction() as conn:
        return {row["device_id"]: dict(row) for row in conn.execute("SELECT * FROM devices").fetchall()}


@pytest.fixture(scope="module")
def migrated(database_provisioner):
    """(the migrated database, each device's row before it, and after)."""
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "135")
            with db.transaction() as conn:
                conn.execute("INSERT INTO node_releases(tag, is_prerelease, observed_at, manifest_sha256, revision, document, "
                             "asset_locators, discovered_at, deployment_id, deployment_document, published_at, created_at, "
                             "created_by, changed_at, changed_by) VALUES ('v2.0.0', false, 1, 'm', 'r', 'd', '{}', 1, %s, "
                             "'d', 1, 1, 'central', 1, 'central')", (VERSION,))
                for device, install in INSTALLS.items():
                    conn.execute("INSERT INTO devices(device_id, serial, first_seen, last_seen, generation, deployment_id, "
                                 "install, version_changed_at, created_at, created_by, changed_at, changed_by) VALUES "
                                 "(%s, %s, 1, 2, 3, %s, %s, 4, 1, 'node', 5, 'person:1')", (device, device, VERSION, install))
            before = _rows(db)
            migrate_before(db, "136")
            yield db, before, _rows(db)
        finally:
            db.close()


def test_135_ends_the_install_that_was_restarting_its_pi_and_keeps_every_version(migrated):
    _, before, after = migrated
    ended = after.pop("node-a")
    assert (ended["install"], ended["deployment_id"], ended["changed_by"]) == (None, VERSION, "central")
    assert ended["changed_at"] > 5
    assert after == {device: {**before[device], "install_request_id": None} for device in ("node-b", "node-c")}


@pytest.mark.parametrize(("install", "request_id"), [("restarting", None), ("downloading", "r"), (None, "r")])
def test_an_install_names_its_reboot_exactly_while_it_restarts(migrated, install, request_id):
    db, _, _ = migrated
    with pytest.raises(psycopg.errors.CheckViolation, match="devices_install_request"), db.transaction() as conn:
        conn.execute("UPDATE devices SET install=%s, install_request_id=%s WHERE device_id='node-b'", (install, request_id))


def test_a_restarting_install_with_its_reboot_is_taken(migrated):
    db, _, _ = migrated
    with db.transaction() as conn:
        conn.execute("UPDATE devices SET install='restarting', install_request_id='r' WHERE device_id='node-c'")
