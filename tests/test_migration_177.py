"""177 (how a setup tool ended, decisions 0048 and 0066) leaves an open tool open and a closed one without a word of how,
and keeps what was said of the TV's settings for a Frame on a Display, in raw SQL over the schema before it."""
from __future__ import annotations

from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation
from support.migrations import migrate_before

from central.db import Database

pytestmark = pytest.mark.db


def test_177_leaves_an_open_tool_open_and_lets_what_was_said_go_with_its_frame(database_provisioner):
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "177")
            display = uuid4()
            with db.transaction() as conn:
                conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, created_at, "
                             "created_by, changed_at, changed_by) VALUES ('f', 'wall', 0, 0, '{}', 'F', '{}', 1, "
                             "'console', 1, 'console')")
                conn.execute("INSERT INTO displays(id, maker, product, name, serial, matched_lux, panel_black, created_at, created_by, changed_at, changed_by) "
                             "VALUES (%s, 'SAM', 1, 'TV', '1', 300, 0.1, 1, 'console', 1, 'console')", (display,))
                conn.execute("INSERT INTO frame_setup_sittings(frame_id, sitting_id, display_id, sitting, sequence, lease_until, "
                             "ask, asked_at, lamps_at, created_at, created_by, changed_at, changed_by) VALUES "
                             "('f', %s, %s, '{\"tool\": \"room\"}', 1, 9e9, 1, 1, 1, 1, 'console', 1, 'console')",
                             (uuid4(), display))
            db.migrate()
            with db.transaction() as conn:
                [row] = conn.execute("SELECT ended, lease_until FROM frame_setup_sittings").fetchall()
                assert (row["ended"], row["lease_until"]) == (None, 9e9)
                conn.execute("INSERT INTO frame_setup_said VALUES ('f', %s, '{\"Sharpness\": \"done\"}', 1, 'console', 1, 'console')",
                             (display,))
            with pytest.raises(CheckViolation), db.transaction() as conn:
                conn.execute("UPDATE frame_setup_said SET lines='[]'")
            with db.transaction() as conn:
                conn.execute("DELETE FROM frames WHERE id='f'")
                assert conn.execute("SELECT 1 FROM frame_setup_said").fetchall() == []
        finally:
            db.close()
