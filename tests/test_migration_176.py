"""176 (what a light's change does to a match, decision 0048) ends a tool that was open across the upgrade, keeps every
match, and takes one of two choices a Frame, in raw SQL over the schema before it."""
from __future__ import annotations

from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation
from psycopg.types.json import Jsonb
from support.migrations import migrate_before

from central.db import Database
from central.frame_setup.model import SEEN

pytestmark = pytest.mark.db


def test_176_ends_an_open_tool_keeps_every_match_and_has_no_choice_yet(database_provisioner):
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "176")
            display = uuid4()
            with db.transaction() as conn:
                conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, created_at, "
                             "created_by, changed_at, changed_by) VALUES ('f', 'wall', 0, 0, '{}', 'F', '{}', 1, "
                             "'console', 1, 'console')")
                conn.execute("INSERT INTO displays(id, maker, product, name, serial, matched_lux, panel_black, created_at, created_by, changed_at, changed_by) "
                             "VALUES (%s, 'SAM', 1, 'TV', '1', 300, 0.1, 1, 'console', 1, 'console')", (display,))
                conn.execute("INSERT INTO setup_matches(match_id, frame_id, display_id, kind, display_state, seen, at, created_by) "
                             "VALUES (%s, 'f', %s, 'steady', 0, %s, 1, 'console')",
                             (uuid4(), display, Jsonb({"kind": "steady", "answer": "yes"})))
                conn.execute("INSERT INTO frame_setup_sittings(frame_id, sitting_id, display_id, sitting, sequence, lease_until, "
                             "ask, asked_at, lamps_at, created_at, created_by, changed_at, changed_by) VALUES "
                             "('f', %s, %s, '{\"tool\": \"whites\", \"row\": 2}', 1, 9e9, 1, 1, 1, 1, 'console', 1, 'console')",
                             (uuid4(), display))
            db.migrate()
            with db.transaction() as conn:
                assert conn.execute("SELECT 1 FROM frame_setup_sittings").fetchall() == []
                [kept] = conn.execute("SELECT kind, withdrawn_at, seen::text AS seen FROM setup_matches").fetchall()
                assert (kept["kind"], kept["withdrawn_at"]) == ("steady", None)
                assert SEEN.validate_json(kept["seen"]).answer == "yes", "still read as what was seen"
                assert conn.execute("SELECT 1 FROM frame_setup_choices").fetchall() == []
            with pytest.raises(CheckViolation), db.transaction() as conn:
                conn.execute("INSERT INTO frame_setup_choices VALUES ('f', 'never', 1, 'console', 1, 'console')")
        finally:
            db.close()
