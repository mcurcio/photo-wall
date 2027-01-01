"""174 (a Frame's setup as a toolbox, decision 0066) over matches kept at the schema before it, in raw SQL: what
was matched stays and is read by today's code, what is asked no more goes, and a sitting under way ends."""
from __future__ import annotations

from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb
from support.migrations import migrate_before

from central.db import Database
from central.frame_setup.model import SEEN

pytestmark = pytest.mark.db

ROOM = {"kind": "room", "cards": [{"card": 1, "drive": [9000, 8000, 7000], "across_mm": 0.0, "up_mm": 100.0}],
        "closeness": "close", "lights": [], "light": None, "low": False, "coloured": True, "direction": None, "sun": None}


def _look(kind: str, answer: str, paper: str | None = None) -> dict:
    return {"kind": kind, "answer": answer, "paper": paper}


def _state(reason: str) -> dict:
    return {"kind": "state", "reason": reason, "matched_lux": None, "black": None, "glass": None, "tone": None,
            "matrix": None, "lights": []}


BEFORE = [
    _state("first"), _look("plainest", "cannot"), {"kind": "black", "first": 3, "signal_range": "full"},
    _look("own-light", "followed"), {"kind": "greys", "answer": "none", "points": []}, ROOM, _look("steady", "yes"),
    _look("print", "right", "canvas"), _look("print", "blacks-glow", "canvas"), _state("deeper")]


def test_174_keeps_every_match_and_reads_it_with_todays_words(database_provisioner):
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "174")
            display = uuid4()
            with db.transaction() as conn:
                conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, created_at, "
                             "created_by, changed_at, changed_by) VALUES ('f', 'wall', 0, 0, '{}', 'F', '{}', 1, "
                             "'console', 1, 'console')")
                conn.execute("INSERT INTO displays(id, maker, product, name, serial, matched_lux, panel_black, created_at, created_by, changed_at, changed_by) "
                             "VALUES (%s, 'SAM', 1, 'TV', '1', 300, 0.1, 1, 'console', 1, 'console')", (display,))
                for at, seen in enumerate(BEFORE):
                    conn.execute("INSERT INTO setup_matches(match_id, frame_id, display_id, kind, display_state, seen, at, "
                                 "created_by) VALUES (%s, 'f', %s, %s, 0, %s, %s, 'console')",
                                 (uuid4(), display, seen["kind"], Jsonb(seen), at))
                conn.execute("INSERT INTO frame_setup_sittings(frame_id, sitting_id, display_id, sitting, sequence, lease_until, "
                             "ask, asked_at, lamps_at, created_at, created_by, changed_at, changed_by) VALUES "
                             "('f', %s, %s, '{\"part\": \"room\"}', 1, 9e9, 1, 1, 1, 1, 'console', 1, 'console')",
                             (uuid4(), display))
            db.migrate()
            with db.transaction() as conn:
                rows = conn.execute("SELECT at, kind, seen::text AS seen, tool FROM setup_matches WHERE withdrawn_at IS NULL "
                                    "ORDER BY at").fetchall()
                gone = conn.execute("SELECT at, kind, withdrawn_by FROM setup_matches WHERE withdrawn_at IS NOT NULL ORDER BY at").fetchall()
                assert conn.execute("SELECT 1 FROM frame_setup_sittings").fetchall() == []
            seen = {int(row["at"]): SEEN.validate_json(row["seen"]) for row in rows}
            assert sorted(seen) == [0, 1, 2, 4, 5, 6, 8, 9]
            assert [(int(row["at"]), row["kind"], row["withdrawn_by"]) for row in gone] == [
                (3, "own-light", "central"), (7, "print", "central")], "the two looks asked no more are withdrawn, and kept"
            assert all(row["kind"] == seen[int(row["at"])].kind and row["tool"] is None for row in rows)
            assert seen[1].answer == "unsure" and (seen[8].kind, seen[8].answer) == ("glass", "yes")
            assert seen[9].reason == "light" and seen[5].cards[0].drive == (9000, 8000, 7000)
        finally:
            db.close()
