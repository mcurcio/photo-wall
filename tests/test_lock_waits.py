"""A lock that times out is a retryable refusal, and its holder is named in the log (issue #127).

Through the real app: an operator's move of a Frame (`PATCH /v1/operator/frames/{id}`, an equipment
write that takes Coordination then Runtime) whose Coordination lock another backend holds waits out
its `lock_timeout` and is answered 503 `lock_busy` with `Retry-After`, never a raw 500.
"""

import logging
import re
import threading
import time
from types import SimpleNamespace

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient
from support.database import waiting_backends
from test_registry import ADMIN

from central.app import create_app
from central.db import MEDIA_LOCK
from central.lock_waits import lock_holders_in, mount_lock_refusal
from central.transaction_locks import COORDINATION_LOCK, acquire_runtime_locks


def _wait_for_a_waiter(dsn):
    with psycopg.connect(dsn, autocommit=True) as look:
        for _ in range(100):
            if waiting_backends(look):
                return
            time.sleep(0.05)
    raise AssertionError("no backend waits for the Coordination lock")


def _move_a_frame(client):
    """An equipment write: Coordination and Runtime are taken before the Frame is read."""
    return client.patch("/v1/operator/frames/lobby", json={"x_mm": 10},
                        headers={"Authorization": "Bearer " + ADMIN})


def test_a_lock_timeout_is_a_retryable_refusal_naming_its_holder(registry, caplog):
    """Mutation probe: move the Frame without taking the locks -> it answers 404 (no Frame), not
    503."""
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    dsn = registry.db.dsn
    with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as holder:
        acquire_runtime_locks(holder)   # held in an open transaction
        holder_pid = holder.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]

        def queued():   # a second request already waiting, as on 2026-10-20 (382 of them)
            with psycopg.connect(dsn) as waiter:
                waiter.execute("SET lock_timeout='30s'")
                acquire_runtime_locks(waiter)

        waiter = threading.Thread(target=queued)
        waiter.start()
        try:
            _wait_for_a_waiter(dsn)
            with psycopg.connect(dsn, autocommit=True, row_factory=psycopg.rows.dict_row) as look:
                # pg_locks is cluster-wide: other tests' holders may be listed too.
                assert holder_pid in [h.pid for h in lock_holders_in(look)]
            caplog.set_level(logging.WARNING, logger="central.lock_waits")
            with TestClient(app, raise_server_exceptions=False) as client:
                answer = _move_a_frame(client)
        finally:
            holder.rollback()
            waiter.join(timeout=30)
    assert answer.status_code == 503, answer.text
    assert answer.json() == {"error": "lock_busy"}
    assert answer.headers["retry-after"] == "1"
    assert f"pid={holder_pid}" in caplog.text


def test_a_lone_timeout_still_names_the_holder(registry, caplog):
    """The request that timed out has rolled back before the handler reads pg_locks, so it is no
    longer a waiter: with no other request waiting, the Coordination lock's holder is still named.
    Mutation probe: name only holders some backend still waits for -> "none still held"."""
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
    with psycopg.connect(registry.db.dsn, row_factory=psycopg.rows.dict_row) as holder:
        acquire_runtime_locks(holder)
        holder_pid = holder.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        caplog.set_level(logging.WARNING, logger="central.lock_waits")
        try:
            with TestClient(app, raise_server_exceptions=False) as client:
                answer = _move_a_frame(client)
        finally:
            holder.rollback()
    assert answer.status_code == 503, answer.text
    # An idle holder waits for its client, and on no other backend. Mutation probe: drop
    # `waiting_for` or `blocked_by` from the logged line -> not found.
    assert re.search(rf"pid={holder_pid} .* waiting_for=Client:ClientRead blocked_by=\[\] ",
                     caplog.text), caplog.text


def test_a_holder_that_waits_for_nothing_has_no_wait_event():
    """A holder running on the CPU has no wait event: PostgreSQL leaves `wait_event_type` null, and
    the holder reads `wait_event=None`, never "None:None". Mutation probe: format the pair
    whatever its type -> "None:None"."""
    row = {"pid": 7, "application_name": None, "transaction_seconds": 1.5, "state": "active",
           "wait_event_type": None, "wait_event": None, "blocked_by": None, "query": None}
    conn = SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchall=lambda: [row]))
    (holder,) = lock_holders_in(conn)
    assert (holder.wait_event, holder.blocked_by, holder.application, holder.query) == (None, (), "", "")


def test_a_holder_s_age_is_its_transaction_s_age_now(registry):
    """A holder's `transaction_seconds` is read on PostgreSQL's clock now (`clock_timestamp()`),
    never at the start of the reading transaction: read in a transaction older than the holder's,
    the age is still not negative. The bench of 2026-12-13 logged -0.3 s. Mutation probe:
    `now() - xact_start` -> a negative age."""
    dsn = registry.db.dsn
    with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as look:
        look.execute("SELECT 1")                    # the reading transaction begins here
        time.sleep(0.3)
        with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as holder:
            acquire_runtime_locks(holder)
            holder_pid = holder.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
            (found,) = [h for h in lock_holders_in(look) if h.pid == holder_pid]
            holder.rollback()
        look.rollback()
    assert found.transaction_seconds is not None and found.transaction_seconds >= 0


def test_a_coordination_holder_waiting_on_the_media_lock_names_who_it_waits_for(registry, caplog):
    """A Coordination holder that waits for the media lock is logged with its own wait and the
    pids it waits on, and the media lock's holder is named among Central's locks even once nobody
    else waits: the transaction that kept Coordination busy is never hidden. Mutation probe: drop
    MEDIA_LOCK from the named locks -> the media holder is not listed once its waiter is gone."""
    dsn = registry.db.dsn
    with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as media:
        media.execute("SELECT pg_advisory_xact_lock(%s)", (MEDIA_LOCK,))
        media_pid = media.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
        pids = {}

        def coordination_then_media():
            with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as planner:
                pids["planner"] = planner.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
                planner.execute("SET lock_timeout='30s'")
                planner.execute("SELECT pg_advisory_xact_lock(%s)", (COORDINATION_LOCK,))
                planner.execute("SELECT pg_advisory_xact_lock(%s)", (MEDIA_LOCK,))
                planner.rollback()

        planner = threading.Thread(target=coordination_then_media)
        planner.start()
        try:
            _wait_for_a_waiter(dsn)
            with psycopg.connect(dsn, autocommit=True, row_factory=psycopg.rows.dict_row) as look:
                holders = {h.pid: h for h in lock_holders_in(look)}
            # A request that times out behind the planner logs whom the planner waits on.
            caplog.set_level(logging.WARNING, logger="central.lock_waits")
            app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=False)
            with TestClient(app, raise_server_exceptions=False) as client:
                answer = _move_a_frame(client)
        finally:
            media.rollback()
            planner.join(timeout=30)
        with psycopg.connect(dsn, row_factory=psycopg.rows.dict_row) as alone:
            alone.execute("SELECT pg_advisory_xact_lock(%s)", (MEDIA_LOCK,))
            alone_pid = alone.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]
            with psycopg.connect(dsn, autocommit=True, row_factory=psycopg.rows.dict_row) as look:
                named = [h.pid for h in lock_holders_in(look)]
            alone.rollback()
    waiting = holders[pids["planner"]]
    assert (waiting.wait_event, waiting.blocked_by) == ("Lock:advisory", (media_pid,))
    assert answer.status_code == 503, answer.text
    # Mutation probe: drop `waiting_for` or `blocked_by` from the logged line -> not found.
    assert re.search(rf"pid={pids['planner']} .* waiting_for=Lock:advisory blocked_by=\[{media_pid}\] ",
                     caplog.text), caplog.text
    assert holders[media_pid].blocked_by == ()
    assert alone_pid in named


def test_a_failed_read_of_the_holders_still_answers_lock_busy(caplog):
    """Reading the holders is best effort: a database that cannot be reached is logged and the
    refusal still goes out. Mutation probe: let `_log_holders` raise -> a 500."""
    app = FastAPI()
    mount_lock_refusal(app, SimpleNamespace(dsn="postgresql://nobody@127.0.0.1:1/none"))

    @app.get("/busy")
    def busy():
        raise psycopg.errors.LockNotAvailable("lock timeout")

    caplog.set_level(logging.WARNING, logger="central.lock_waits")
    with TestClient(app, raise_server_exceptions=False) as client:
        answer = client.get("/busy")
    assert (answer.status_code, answer.json(), answer.headers["retry-after"]) == (503, {"error": "lock_busy"}, "1")
    assert "could not read the lock holders" in caplog.text
