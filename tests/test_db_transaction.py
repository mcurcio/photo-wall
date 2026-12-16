"""`Database.transaction()` on the test database (central/db.py): one transaction from its start, bound
by the request limits, with no statement of its own before the caller's.

Mutation probes: drop the `conn.transaction()` that opens it -> a caller's inner `conn.transaction()`
commits on its own and outlives the rollback; drop `request_options` from the pool -> the limits are
the server's defaults.
"""
from __future__ import annotations

import pytest

from central.db import REQUEST_LOCK_TIMEOUT, REQUEST_STATEMENT_TIMEOUT, Database, request_options


def test_request_options_add_the_limits_to_what_the_dsn_gives():
    assert request_options("postgresql://h/db") == "-c lock_timeout=5s -c statement_timeout=10s"
    assert request_options("postgresql://h/db?options=-c%20search_path%3Dx") == (
        "-c search_path=x -c lock_timeout=5s -c statement_timeout=10s")


@pytest.fixture
def db(database_provisioner):
    with database_provisioner.migrated() as conninfo:
        database = Database(conninfo, application_name="photo-wall-test")
        try:
            yield database
        finally:
            database.close()


def test_a_callers_inner_transaction_is_a_savepoint_that_the_rollback_undoes(db):
    with db.transaction() as conn:
        conn.execute("CREATE TABLE inner_kept (id INT)")
    with pytest.raises(RuntimeError, match="caller"), db.transaction() as conn:
        with conn.transaction():
            conn.execute("INSERT INTO inner_kept VALUES (1)")
        raise RuntimeError("caller")
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM inner_kept").fetchone()["n"] == 0


def test_every_transaction_is_bound_by_the_request_limits(db):
    with db.transaction() as conn:
        assert conn.execute("SHOW lock_timeout").fetchone()["lock_timeout"] == REQUEST_LOCK_TIMEOUT
        assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == REQUEST_STATEMENT_TIMEOUT


def test_a_snapshot_read_is_repeatable_read_and_read_only(db):
    with db.read_snapshot() as conn:
        assert conn.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"] == "repeatable read"
        assert conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
