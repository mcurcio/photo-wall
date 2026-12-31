"""Runtime boot and loops (no DB), and the worker-side retry and completion effects (PostgreSQL)."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import procrastinate
import pytest
from fakes.transactions import FakeTransactions
from runtime_fakes import (
    FetchSealedEnvironmentStub,
    PrefetchStub,
    apply_procrastinate_schema,
    catalog_stubs,
)

from central.infra import runtime as runtime_module
from central.infra.asset_records import PgAssetRecords
from central.infra.execution import Redelivery
from central.infra.job_queue import build_app, defer, task_name
from central.infra.outcomes import JobOutcomes
from central.infra.queue_ops import QueueRescue
from central.infra.runtime import JobRuntime, RecordedFailure
from central.infra.transactions import PgTransactions, pg_connection
from central.infra.turn import Turn
from central.kernel.handling import TransientFailure
from central.kernel.job_types import SyncReleases
from central.kernel.jobs import Delivery, Job, QueueName, job_keys
from contracts.time import ManualClock, SystemClock

DSN = "postgresql://unused.invalid/none"
BOTH = 4   # the one worker's jobs at once, over every queue


def make(handlers=None, concurrency=None, **kwargs):
    return JobRuntime(DSN, catalog_stubs() if handlers is None else handlers,
                      BOTH if concurrency is None else concurrency,
                      transactions=FakeTransactions(), assets=PgAssetRecords(ManualClock(0.0)),
                      clock=ManualClock(0.0), **kwargs)


# -- boot checks (no DB) ---------------------------------------------------------------------------


def test_boot_accepts_the_full_catalog():
    make()


def test_boot_refuses_a_missing_handler():
    with pytest.raises(ValueError, match="no handler"):
        make([h for h in catalog_stubs() if not isinstance(h, PrefetchStub)])


def test_boot_refuses_a_duplicate_handler():
    with pytest.raises(ValueError, match="two handlers"):
        make([*catalog_stubs(), FetchSealedEnvironmentStub()])


@pytest.mark.parametrize("concurrency", [
    {QueueName.FETCH: 1},
    0,
    -1,
    True,
    2.0,
])
def test_boot_refuses_a_concurrency_that_is_not_a_positive_whole_number(concurrency):
    with pytest.raises(ValueError, match="concurrency"):
        make(concurrency=concurrency)


# -- loops (no DB: procrastinate's worker entry point is faked) -----------------------------------


def fake_app(runtime, monkeypatch):
    log, started = [], []

    async def run_worker_async(**kwargs):
        started.append(kwargs)
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            log.append(("stopped", tuple(kwargs["queues"])))
            raise

    async def open_async():
        log.append("open")

    async def close_async():
        log.append("close")

    monkeypatch.setattr(runtime._app, "run_worker_async", run_worker_async)
    monkeypatch.setattr(runtime._app, "open_async", open_async)
    monkeypatch.setattr(runtime._app, "close_async", close_async)
    return log, started


ALL_QUEUES = ("photo-wall-fetch", "photo-wall-transcode", "photo-wall-upkeep")


def test_run_starts_one_worker_over_every_queue_and_stop_is_graceful_and_idempotent(monkeypatch):
    """S3a: one worker (one heartbeat row) over every queue, sharing one concurrency."""
    starts = []

    async def at_start():
        starts.append(len(started))

    runtime = make(on_start=(at_start,))
    log, started = fake_app(runtime, monkeypatch)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        while len(started) < 1:
            await asyncio.sleep(0)
        runtime.stop()
        runtime.stop()
        await asyncio.wait_for(running, 1)

    asyncio.run(scenario())
    assert [(tuple(s["queues"]), s["concurrency"]) for s in started] == [(ALL_QUEUES, 4)]
    assert starts == [0]                     # on_start ran once, before the worker
    (kwargs,) = started
    assert kwargs["install_signal_handlers"] is False
    assert kwargs["update_heartbeat_interval"] == 10
    assert kwargs["stalled_worker_timeout"] == 30
    assert log == ["open", ("stopped", ALL_QUEUES), "close"]
    runtime.stop()  # after run returned: still a no-op


def test_stop_before_run_means_run_returns_at_once(monkeypatch):
    runtime = make()
    _, started = fake_app(runtime, monkeypatch)
    runtime.stop()
    asyncio.run(asyncio.wait_for(runtime.run(), 1))
    assert started == []


def test_stop_from_another_thread(monkeypatch):
    runtime = make()
    _, started = fake_app(runtime, monkeypatch)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        while len(started) < 1:
            await asyncio.sleep(0)
        await asyncio.to_thread(runtime.stop)
        await asyncio.wait_for(running, 1)

    asyncio.run(scenario())


def test_a_loop_that_returns_while_not_stopping_fails_the_runtime(monkeypatch):
    # procrastinate ends a worker NORMALLY when its LISTEN/heartbeat/periodic side task fails.
    runtime = make()
    log, started = fake_app(runtime, monkeypatch)

    async def run_worker_async(**kwargs):
        started.append(kwargs)
        # the side task failed: procrastinate stopped this worker "cleanly"

    monkeypatch.setattr(runtime._app, "run_worker_async", run_worker_async)
    with pytest.raises(ExceptionGroup) as caught:
        asyncio.run(asyncio.wait_for(runtime.run(), 1))
    assert [str(e) for e in caught.value.exceptions] == [runtime_module.WORKER_EXITED]
    assert log == ["open", "close"]


class Closeable:
    def __init__(self):
        self.closed = 0

    async def aclose(self):
        self.closed += 1


def test_run_closes_what_the_runtime_owns_on_stop_and_on_failure(monkeypatch):
    pool = Closeable()
    runtime = make(owned=(pool,))
    _, started = fake_app(runtime, monkeypatch)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        while len(started) < 1:
            await asyncio.sleep(0)
        runtime.stop()
        await asyncio.wait_for(running, 1)

    asyncio.run(scenario())
    assert pool.closed == 1

    failing = Closeable()
    broken = make(owned=(failing,))

    async def fails(**kwargs):
        raise RuntimeError("boom")

    fake_app(broken, monkeypatch)
    monkeypatch.setattr(broken._app, "run_worker_async", fails)
    with pytest.raises(ExceptionGroup):
        asyncio.run(broken.run())
    assert failing.closed == 1


def test_a_cancellation_during_the_pool_open_still_closes_the_pool(monkeypatch):
    # Otherwise the half-opened pool keeps reconnecting and the process can never exit.
    runtime = make()
    log, _ = fake_app(runtime, monkeypatch)

    async def open_async():
        log.append("opening")
        await asyncio.Event().wait()

    monkeypatch.setattr(runtime._app, "open_async", open_async)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        while "opening" not in log:
            await asyncio.sleep(0)
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(scenario())
    assert log == ["opening", "close"]


class FlakyFinish:
    """Stands in for procrastinate's completion write: fails `failures` times, then succeeds."""

    def __init__(self, failures):
        self.failures, self.calls = failures, 0

    async def __call__(self, **kwargs):
        self.calls += 1
        if self.calls <= self.failures:
            raise procrastinate.exceptions.ConnectorException("db blip")


class RowStatus:
    """Stands in for the connector's status read: a status, None (no row) or an exception."""

    def __init__(self, status):
        self.status = status

    async def execute_query_one_async(self, query, **kwargs):
        if self.status is None:
            raise procrastinate.exceptions.NoResult
        if isinstance(self.status, Exception):
            raise self.status
        return {"status": self.status}


def guard(monkeypatch, failures, row_status="doing"):
    monkeypatch.setattr(runtime_module, "COMPLETION_RETRY_DELAYS", (0, 0, 0))
    lost = []
    manager = runtime_module._CompletionGuard(RowStatus(row_status), lost.append)
    finish = FlakyFinish(failures)
    monkeypatch.setattr(manager, "finish_job_by_id_async", finish)
    job = SimpleNamespace(id=5)
    return manager, finish, lost, job


def test_a_completion_write_blip_is_retried(monkeypatch):
    manager, finish, lost, job = guard(monkeypatch, failures=2)
    asyncio.run(manager.finish_job(job, "succeeded", False))
    assert finish.calls == 3 and lost == []


def test_a_completion_that_cannot_be_written_stops_the_runtime(monkeypatch):
    manager, finish, lost, job = guard(monkeypatch, failures=99)
    with pytest.raises(procrastinate.exceptions.ConnectorException):
        asyncio.run(manager.finish_job(job, "succeeded", False))
    assert finish.calls == 4 and lost == [runtime_module.COMPLETION_NOT_RECORDED]


@pytest.mark.parametrize("row_status", [
    procrastinate.exceptions.ConnectorException("db down"),  # the status is unreadable too
    "todo",
])
def test_a_completion_that_cannot_be_written_to_an_open_or_unreadable_row_stops(monkeypatch,
                                                                                 row_status):
    manager, finish, lost, job = guard(monkeypatch, failures=99, row_status=row_status)
    with pytest.raises(procrastinate.exceptions.ConnectorException):
        asyncio.run(manager.finish_job(job, "succeeded", False))
    assert lost == [runtime_module.COMPLETION_NOT_RECORDED]


@pytest.mark.parametrize("row_status", ["failed", "succeeded", "cancelled", None])
def test_a_completion_refused_because_the_row_was_already_closed_is_dropped(monkeypatch,
                                                                            row_status):
    # Rescue closed the row while this delivery ran (finish_job_v1 accepts only todo/doing):
    # nothing is lost, so the worker (and its media loop) keeps running.
    manager, finish, lost, job = guard(monkeypatch, failures=99, row_status=row_status)
    asyncio.run(manager.finish_job(job, "succeeded", False))
    assert finish.calls == 1 and lost == []


def test_a_lost_completion_ends_run_with_an_error(monkeypatch):
    runtime = make()
    log, started = fake_app(runtime, monkeypatch)
    assert isinstance(runtime._app.job_manager, runtime_module._CompletionGuard)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        while len(started) < 1:
            await asyncio.sleep(0)
        runtime._worker_lost(runtime_module.COMPLETION_NOT_RECORDED)
        await asyncio.wait_for(running, 1)

    with pytest.raises(RuntimeError, match="completion_not_recorded"):
        asyncio.run(scenario())
    assert log == ["open", ("stopped", ALL_QUEUES), "close"]


def test_body_raises_recorded_failure_only_for_failed_outcomes(monkeypatch):
    runtime = make()
    results = iter(["ok", None, "transient", "terminal"])

    async def execute(job, turn):
        return next(results)

    monkeypatch.setattr(runtime._executor, "execute", execute)

    async def scenario():
        await runtime._body(SyncReleases(), Turn())
        await runtime._body(SyncReleases(), Turn())
        for status in ("transient", "terminal"):
            with pytest.raises(RecordedFailure, match=status):
                await runtime._body(SyncReleases(), Turn())

    asyncio.run(scenario())


def test_redelivery_defers_the_next_attempt_at_the_window_end(monkeypatch):
    runtime = make()
    calls = []

    async def redeliver_async(app, job, turn, *, schedule_at=None):
        calls.append((app, job, turn, schedule_at))
        return True

    monkeypatch.setattr(runtime_module, "redeliver_async", redeliver_async)
    asyncio.run(runtime._redeliver(Redelivery(SyncReleases(), Turn(2), 1_800_000_000.5)))
    assert calls == [(runtime._app, SyncReleases(), Turn(2),
                      datetime.fromtimestamp(1_800_000_000.5, UTC))]


def test_the_task_body_is_wired_to_the_executor(monkeypatch):
    runtime = make()
    seen = []

    async def execute(job, turn):
        seen.append((job, turn))
        return "ok"

    monkeypatch.setattr(runtime._executor, "execute", execute)
    name = task_name(SyncReleases)

    class Context:
        class job:
            task_name = name

    asyncio.run(runtime._app.tasks[name](Context(), timestamp=1))
    assert seen == [(SyncReleases(), Turn())]


# -- the worker-side retry effect (PostgreSQL) ----------------------------------------------------


class Flaky(Job[None], name="test.runtime_flaky",
            delivery=Delivery(queue=QueueName.UPKEEP,
                              retry=(timedelta(milliseconds=1), timedelta(milliseconds=1)))):
    pass


class FlakyHandler:
    def __init__(self):
        self.calls = 0

    async def handle(self, job: Flaky) -> None:
        self.calls += 1
        if self.calls <= 2:
            raise TransientFailure("flaky")


def test_transient_failures_retry_by_republishing_never_in_place(registry):
    dsn = registry.db.dsn
    apply_procrastinate_schema(dsn)
    transactions, handler = PgTransactions(registry.db), FlakyHandler()
    runtime = JobRuntime(dsn, [handler], 1, transactions=transactions,
                         assets=PgAssetRecords(SystemClock()), clock=SystemClock(), catalog=(Flaky,))
    publisher_app = build_app(procrastinate.SyncPsycopgConnector(conninfo=dsn), (Flaky,), None)
    with transactions.begin() as tx:
        assert defer(publisher_app, Flaky(), Turn(0), connection=pg_connection(tx))

    def snapshot():
        with registry.db.transaction() as conn:
            todo = conn.execute("SELECT count(*) AS n FROM procrastinate_jobs "
                                "WHERE status = 'todo'").fetchone()["n"]
        with transactions.begin() as tx:
            return todo, JobOutcomes().get(tx, job_keys(Flaky()).lock)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        max_todo, deadline = 0, time.monotonic() + 30
        try:
            while time.monotonic() < deadline:
                todo, outcome = await asyncio.to_thread(snapshot)
                max_todo = max(max_todo, todo)
                if outcome is not None and outcome.status == "ok":
                    return max_todo, outcome
                await asyncio.sleep(0.02)
            raise AssertionError("the job never succeeded")
        finally:
            runtime.stop()
            await asyncio.wait_for(running, 30)

    max_todo, outcome = asyncio.run(scenario())
    assert max_todo <= 1
    assert handler.calls == 3
    with registry.db.transaction() as conn:
        rows = conn.execute("SELECT status::text AS status, attempts, args FROM procrastinate_jobs "
                            "ORDER BY id").fetchall()
        in_place = conn.execute("SELECT count(*) AS n FROM procrastinate_events "
                                "WHERE type = 'deferred_for_retry'").fetchone()["n"]
    assert [(r["status"], r["attempts"], r["args"]["_attempt"]) for r in rows] == [
        ("failed", 1, 0), ("failed", 1, 1), ("succeeded", 1, 2)]
    assert in_place == 0  # procrastinate's in-place retry_job was never used


class Quick(Job[None], name="test.runtime_quick", delivery=Delivery(queue=QueueName.UPKEEP)):
    pass


class QuickHandler:
    async def handle(self, job: Quick) -> None:
        return None


def pg_runtime(registry, handler, job_type):
    dsn = registry.db.dsn
    apply_procrastinate_schema(dsn)
    transactions = PgTransactions(registry.db)
    runtime = JobRuntime(dsn, [handler], 1, transactions=transactions,
                         assets=PgAssetRecords(SystemClock()), clock=SystemClock(), catalog=(job_type,))
    publisher_app = build_app(procrastinate.SyncPsycopgConnector(conninfo=dsn), (job_type,), None)
    return runtime, transactions, publisher_app


def test_a_lost_completion_write_leaves_a_row_rescue_can_reach(registry, monkeypatch):
    # Before: the row stayed `doing` under a LIVE worker, which rescue never looks at, and its
    # lock blocked the key forever. Now the runtime stops, unregisters, and rescue sees the row.
    monkeypatch.setattr(runtime_module, "COMPLETION_RETRY_DELAYS", (0, 0, 0))
    runtime, transactions, publisher_app = pg_runtime(registry, QuickHandler(), Quick)

    async def refuse(**kwargs):
        raise procrastinate.exceptions.ConnectorException("db blip")

    monkeypatch.setattr(runtime._app.job_manager, "finish_job_by_id_async", refuse)
    with transactions.begin() as tx:
        assert defer(publisher_app, Quick(), Turn(0), connection=pg_connection(tx))
    with pytest.raises(RuntimeError, match="completion_not_recorded"):
        asyncio.run(asyncio.wait_for(runtime.run(), 30))

    async def stalled():
        rescue = QueueRescue(registry.db.dsn, job_types=(Quick,))
        try:
            return await rescue.stalled()
        finally:
            await rescue.aclose()

    assert [(s.job, s.turn) for s in asyncio.run(stalled())] == [(Quick(), Turn())]


class ClosedMidRunHandler:
    """Closes its own row as rescue does (re-publish, then close as failed) while it runs."""

    def __init__(self, db):
        self.db, self.calls = db, 0

    async def handle(self, job: Quick) -> None:
        self.calls += 1

        def close_own_row():
            with self.db.transaction() as conn:
                conn.execute("UPDATE procrastinate_jobs SET status = 'failed' "
                             "WHERE status = 'doing'")

        await asyncio.to_thread(close_own_row)


def test_a_completion_for_a_row_rescue_already_closed_keeps_the_runtime_running(registry,
                                                                                monkeypatch):
    # Before: the refused completion write stopped the whole worker process (media loop too).
    monkeypatch.setattr(runtime_module, "COMPLETION_RETRY_DELAYS", (0, 0, 0))
    handler = ClosedMidRunHandler(registry.db)
    runtime, transactions, publisher_app = pg_runtime(registry, handler, Quick)
    with transactions.begin() as tx:
        assert defer(publisher_app, Quick(), Turn(0), connection=pg_connection(tx))

    def outcome():
        with transactions.begin() as tx:
            return JobOutcomes().get(tx, job_keys(Quick()).lock)

    async def scenario():
        running = asyncio.create_task(runtime.run())
        deadline = time.monotonic() + 30
        while await asyncio.to_thread(outcome) is None:
            assert time.monotonic() < deadline, "the job never ran"
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.5)  # the refused completion write has been handled by now
        assert not running.done()
        runtime.stop()
        await asyncio.wait_for(running, 30)  # no completion_not_recorded

    asyncio.run(scenario())
    assert handler.calls == 1


def test_a_merged_redelivery_carries_its_attempt_into_the_pending_copy(registry):
    # A request published while a delivery runs leaves a pending copy at attempt 0; the
    # delivery's retry merges into it and must not reset the backoff.
    runtime, transactions, publisher_app = pg_runtime(registry, QuickHandler(), Quick)
    with transactions.begin() as tx:
        assert defer(publisher_app, Quick(), Turn(0), connection=pg_connection(tx))

    def attempts():
        with registry.db.transaction() as conn:
            return [r["args"]["_attempt"] for r in conn.execute(
                "SELECT args FROM procrastinate_jobs ORDER BY id").fetchall()]

    async def redeliver(attempt):
        async with runtime._app.open_async():
            await runtime._redeliver(Redelivery(Quick(), Turn(attempt), time.time() + 60))

    asyncio.run(redeliver(2))
    assert attempts() == [2]  # merged, attempt carried forward
    asyncio.run(redeliver(1))
    assert attempts() == [2]  # never lowered


class OnFetch(Job[None], name="test.runtime_on_fetch", delivery=Delivery(queue=QueueName.FETCH)):
    pass


class OnTranscode(Job[None], name="test.runtime_on_transcode",
                  delivery=Delivery(queue=QueueName.TRANSCODE)):
    pass


def _handler_of(job_type, ran):
    class One:
        async def handle(self, job) -> None:
            ran.append(job_type.job_name)

    One.handle.__annotations__["job"] = job_type
    return One()


def test_one_worker_row_runs_a_job_of_every_queue(registry):
    """S3a: JobRuntime registers ONE procrastinate worker row (it was one per queue) and still
    runs a job of each queue. Mutation probe: one worker per queue again (three rows)."""
    dsn = registry.db.dsn
    apply_procrastinate_schema(dsn)
    transactions, ran = PgTransactions(registry.db), []
    catalog = (Quick, OnFetch, OnTranscode)
    runtime = JobRuntime(dsn, [_handler_of(job_type, ran) for job_type in catalog], 3,
                         transactions=transactions, assets=PgAssetRecords(SystemClock()),
                         clock=SystemClock(), catalog=catalog)
    publisher_app = build_app(procrastinate.SyncPsycopgConnector(conninfo=dsn), catalog, None)
    with transactions.begin() as tx:
        for job_type in catalog:
            assert defer(publisher_app, job_type(), Turn(0), connection=pg_connection(tx))

    def workers():
        with registry.db.transaction() as conn:
            return conn.execute("SELECT count(*) AS n FROM procrastinate_workers").fetchone()["n"]

    async def scenario():
        running = asyncio.create_task(runtime.run())
        deadline = time.monotonic() + 20
        try:
            while len(ran) < len(catalog):
                assert time.monotonic() < deadline, f"only {ran} ran"
                await asyncio.sleep(0.02)
            return await asyncio.to_thread(workers)
        finally:
            runtime.stop()
            await asyncio.wait_for(running, 20)

    assert asyncio.run(scenario()) == 1
    assert sorted(ran) == sorted(job_type.job_name for job_type in catalog)
