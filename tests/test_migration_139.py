"""139 (the problem codes a Frame's word does not say any more, decision 0038) over rows kept at the schema
before it, in raw SQL: each retired code becomes no code, and nothing else of any row changes. Central then
reads every row and keeps on counting from its since.

Mutation probe: without the WHERE the row whose code stands loses it.
"""
from __future__ import annotations

import pytest
from support.migrations import migrate_before

from central.db import Database, DatabaseTransactionClock
from central.frame_status.model import ProblemCode, StatusWord
from central.infra.frame_status_store import PgFrameStatusLog
from central.infra.transactions import PgTransaction

pytestmark = pytest.mark.db

RETIRED = ("pi-not-heard", "pi-throttled", "pi-storage-low", "pi-clock-in-doubt", "software-renderer",
           "app-resource-exhausted")
STANDS = "app-absent"


def _rows(conn) -> dict[str, dict]:
    return {row["frame_id"]: dict(row) for row in conn.execute("SELECT * FROM frame_status").fetchall()}


def test_139_clears_each_retired_code_and_central_reads_every_row(database_provisioner):
    assert not set(RETIRED) & {code.value for code in ProblemCode}
    with database_provisioner.empty() as conninfo:
        db = Database(conninfo, application_name="photo-wall-test")
        try:
            migrate_before(db, "139")
            with db.transaction() as conn:
                for code in (*RETIRED, STANDS, None):
                    frame = code or "good"
                    conn.execute("INSERT INTO frames(id, surface_id, x_mm, y_mm, calibration, name, lighting, created_at, "
                                 "created_by, changed_at, changed_by) VALUES (%s, 'wall', 0, 0, '{}', %s, '{}', 1, "
                                 "'console', 1, 'console')", (frame, frame))
                    conn.execute("INSERT INTO frame_status(frame_id, word, because, problem, since, created_at, created_by, "
                                 "changed_at, changed_by) VALUES (%s, 'cant-tell', 'dark', %s, 7, 8, 'scheduler', 9, "
                                 "'scheduler')", (frame, code))
                before = _rows(conn)
            db.migrate()
            with db.transaction() as conn:
                assert _rows(conn) == {frame: {**row, "problem": None if frame in RETIRED else row["problem"]}
                                       for frame, row in before.items()}
                kept = PgFrameStatusLog(DatabaseTransactionClock()).kept_in(PgTransaction(conn))
            assert set(kept) == set(before) and {each.since for each in kept.values()} == {7}
            assert {each.key.word for each in kept.values()} == {StatusWord.CANT_TELL}
            assert kept[STANDS].key.problem is ProblemCode.APP_ABSENT
        finally:
            db.close()
