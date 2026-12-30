"""The one worker kind: one procrastinate App, ONE Worker over every queue (design §10.3,
decision 0034 S3a).

One worker row beats for the whole runtime (it was one per queue). A `Worker`'s concurrency spans
all of its queues (procrastinate worker.py:34-51), so the queues share one `concurrency`: a burst
on one queue can take every slot. Each job type's `lock`/`queueing_lock` still bounds its own
parallelism. Every boot check runs in `__init__`, so a wiring mistake fails at worker start,
before any job is claimed.

procrastinate never retries in place (`retry=None`; the runtime retries by re-publishing). A
delivery whose outcome is `transient` or `terminal` raises `RecordedFailure` so procrastinate
ends that row `failed`; `ok` and an early copy (None) end it `succeeded`.

**A loop that ends while not stopping is a failure** (`until_stopped`). procrastinate ends a
worker NORMALLY when its LISTEN, heartbeat or periodic side task fails (worker.py
`_monitor_side_tasks`), so a returned loop would leave its queue dead in a healthy-looking
process. Raising instead makes the process exit non-zero and be restarted.

**A completion write that cannot be persisted stops the runtime.** If procrastinate's
`finish_job` fails, the row stays `doing` under a LIVE worker: rescue (dead workers only) never
sees it and its lock blocks the key forever. `_CompletionGuard` retries the write
(`COMPLETION_RETRY_DELAYS`); if it still fails, `run()` raises `completion_not_recorded`. The
process exits, its worker row is unregistered (or its heartbeat lapses), and rescue re-publishes
the row exactly like any dead worker's. A write refused because the row is already closed (rescue
closed it while this delivery ran; `procrastinate_finish_job_v1` accepts only `todo`/`doing`) is
not a failure: the row holds no lock any more, rescue already re-published the job, and the
result is dropped. Only a row still open (or an unreadable one) stops the runtime.

**The end of the runtime, asked for or not, never waits for a run that is alone.** A conversion may
take minutes, longer than a deploy waits before it kills the process, and a killed worker counts
against the job (`central/infra/turn.py`). So the end cancels it and re-publishes it at the same
turn; every other job finishes first.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any, Final, Protocol

import procrastinate
from procrastinate import sql
from procrastinate.manager import JobManager

from central.infra.execution import JobExecutor, Redelivery
from central.infra.job_queue import (
    async_connector,
    build_app,
    redeliver_async,
)
from central.infra.outcomes import JobOutcomes, OutcomeStatus
from central.infra.transactions import PgTransactions
from central.infra.turn import Turn
from central.kernel.handling import Handler
from central.kernel.job_types import CATALOG
from central.kernel.jobs import Job
from central.kernel.ports import AssetRecords
from contracts.time import Clock

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS: Final = 10.0
STALLED_WORKER_SECONDS: Final = 30.0


def worker_running_in(conn: Any) -> bool:
    """Whether any Procrastinate worker beat within STALLED_WORKER_SECONDS by the database's own
    clock (`last_heartbeat >= now() - STALLED_WORKER_SECONDS`), the rule rescue uses to call a
    worker dead. Central's bus task runs in the worker process beside the job loops, and that
    process exits when any of them ends (media/worker.py `_run_workers`), so a beating worker
    means a running bus task. A plain read; no lock."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM procrastinate_workers WHERE last_heartbeat >= "
        "now() - make_interval(secs => %s)) AS running", (STALLED_WORKER_SECONDS,)
    ).fetchone()["running"]
# Pauses between completion-write attempts: a blip is absorbed well inside one heartbeat.
COMPLETION_RETRY_DELAYS: Final = (0.5, 1.0, 2.0)
WORKER_EXITED: Final = "worker_exited"
COMPLETION_NOT_RECORDED: Final = "completion_not_recorded"
HEARTBEAT_NOT_RECORDED: Final = "heartbeat_not_recorded"


class RecordedFailure(Exception):
    """The outcome is already committed; this only ends the procrastinate row `failed`."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class AsyncCloseable(Protocol):
    async def aclose(self) -> None: ...


async def until_stopped(loop: Awaitable[None], stopping: Callable[[], bool]) -> None:
    """Await a loop that must run until asked to stop; returning while not stopping raises."""
    await loop
    if not stopping():
        raise RuntimeError(WORKER_EXITED)


class _CompletionGuard(JobManager):
    """procrastinate's `JobManager`, whose completion write retries and then fails the runtime."""

    def __init__(self, connector: procrastinate.BaseConnector,
                 on_lost: Callable[[str], None]) -> None:
        super().__init__(connector)
        self._on_lost = on_lost

    async def finish_job(self, job: Any, status: Any, delete_job: bool) -> None:
        for delay in (*COMPLETION_RETRY_DELAYS, None):
            try:
                await super().finish_job(job, status, delete_job)
                return
            except Exception:
                if await self._closed_elsewhere(job):
                    logger.warning("job %s: its row was already closed (rescued); dropping the "
                                   "completion", job.id)
                    return
                if delay is None:
                    logger.exception("job %s: completion not recorded; stopping the runtime",
                                     job.id)
                    self._on_lost(COMPLETION_NOT_RECORDED)
                    raise
                logger.warning("job %s: completion write failed; retrying", job.id,
                               exc_info=True)
                await asyncio.sleep(delay)

    async def fetch_job(self, queues: Any, worker_id: int) -> Any:
        """The next job; none when another worker took its lock at the same moment: a merge can
        move an older row to the head of a lane while that worker takes the old head. This one
        looks again at its next poll."""
        try:
            return await super().fetch_job(queues, worker_id)
        except procrastinate.exceptions.UniqueViolation:
            logger.info("another worker took the lock first", exc_info=True)
            return None

    async def update_heartbeat(self, worker_id: int) -> None:
        """A failed beat stops the runtime, so that a run that is alone is not waited for:
        procrastinate's worker would wait for it with no beat, and rescue would call it dead."""
        try:
            await super().update_heartbeat(worker_id)
        except Exception:
            self._on_lost(HEARTBEAT_NOT_RECORDED)
            raise

    async def _closed_elsewhere(self, job: Any) -> bool:
        """True iff the row is gone or no longer `todo`/`doing`; False when it cannot be read."""
        try:
            row = await self.connector.execute_query_one_async(
                query=sql.queries["get_job_status"], job_id=job.id)
        except procrastinate.exceptions.NoResult:
            return True
        except Exception:
            return False  # the database itself is failing: a genuine failure
        return row["status"] not in ("todo", "doing")


class JobRuntime:
    """Runs every handler for every queue of its catalog in this process.

    `owned` are resources the handlers use (the queue-ops pool); `run()` closes them on exit.
    `on_start` run once the app is open and before the worker claims a job (the rescue at a
    worker's start); each must not raise.
    """

    def __init__(self, dsn: str, handlers: Sequence[Handler[Any, Any]], concurrency: int, *,
                 transactions: PgTransactions, assets: AssetRecords, clock: Clock,
                 catalog: Sequence[type[Job[Any]]] = CATALOG,
                 owned: Sequence[AsyncCloseable] = (),
                 on_start: Sequence[Callable[[], Awaitable[None]]] = ()) -> None:
        """One Procrastinate worker over every queue of `catalog`, `concurrency` jobs at once."""
        self._executor = JobExecutor(handlers, transactions=transactions, outcomes=JobOutcomes(),
                                     assets=assets, clock=clock, redeliver=self._redeliver,
                                     catalog=catalog)
        if type(concurrency) is not int or concurrency < 1:
            raise ValueError("concurrency must be at least 1")
        self._concurrency = concurrency
        self._queues = sorted(queue.value for queue in self._executor.queues)
        self._on_start = tuple(on_start)
        self._app = build_app(async_connector(dsn, application_name="photo-wall-jobs"), catalog,
                              self._body)
        # The worker reads `app.job_manager` at every call (procrastinate worker.py), so the
        # guard sees every completion write.
        self._app.job_manager = _CompletionGuard(self._app.connector, self._worker_lost)
        self._owned = tuple(owned)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loops: list[asyncio.Task[None]] = []
        self._alone: set[asyncio.Task[Any]] = set()  # the runs a stop cancels
        self._halting = False
        self._stopping = False
        self._lost: str | None = None

    async def run(self) -> None:
        """Run until `stop()`; a loop that fails or ends stops the others and `run` raises."""
        if self._stopping:
            return
        self._loop = asyncio.get_running_loop()
        try:
            # Not `async with open_async()`: a cancellation DURING the open (e.g. the worker's
            # other loop failed at boot) would skip the close and leave the pool reconnecting
            # forever, so the process could never exit.
            await self._app.open_async()
            for start in self._on_start:
                await start()
            async with asyncio.TaskGroup() as group:
                self._loops = [
                    group.create_task(until_stopped(self._app.run_worker_async(
                        queues=self._queues, concurrency=self._concurrency,
                        name="photo-wall-jobs",
                        install_signal_handlers=False,
                        update_heartbeat_interval=HEARTBEAT_SECONDS,
                        stalled_worker_timeout=STALLED_WORKER_SECONDS,
                    ), lambda: self._stopping), name="worker jobs"),
                    group.create_task(self._while_running(), name="worker stop"),
                ]
                if self._stopping:  # stop() raced the start
                    self._cancel_loops()
        finally:
            self._loops = []
            self._loop = None
            await self._app.close_async()  # idempotent; also closes a half-opened pool
            for resource in self._owned:
                await resource.aclose()
        if self._lost is not None:
            raise RuntimeError(self._lost)

    def stop(self) -> None:
        """Gracefully stop every loop: running jobs finish first, but one that runs alone is
        cancelled and re-published. Idempotent; any thread."""
        self._stopping = True
        loop = self._loop
        if loop is None:
            return
        with contextlib.suppress(RuntimeError):  # the loop already closed
            loop.call_soon_threadsafe(self._cancel_loops)

    def _worker_lost(self, reason: str) -> None:
        """Called on the runtime's loop by `_CompletionGuard`: stop gracefully, then raise."""
        self._lost = reason
        if self._loop is not None:
            self._loop.call_soon(self._cancel_loops)

    def _cancel_loops(self) -> None:
        # Cancelling `run_worker_async` makes procrastinate's Worker.run stop gracefully: it
        # stops fetching, waits for running jobs, unregisters, then re-raises (worker.py run).
        for task in self._loops:
            task.cancel()
        self._cancel_alone()

    def _cancel_alone(self) -> None:
        self._halting = True
        for task in self._alone:
            task.cancel()

    async def _while_running(self) -> None:
        """Ends with the loops, however they end: a cancelled `run()` or a failed loop too must
        not wait for a run that is alone."""
        try:
            await asyncio.Event().wait()
        finally:
            self._cancel_alone()

    async def _body(self, job: Job[Any], turn: Turn) -> None:
        status = await (self._run_alone(job, turn) if turn.alone
                        else self._executor.execute(job, turn))
        if status in ("transient", "terminal"):
            raise RecordedFailure(status)

    async def _run_alone(self, job: Job[Any], turn: Turn) -> OutcomeStatus | None:
        """`execute`, cancelled by a stop and then re-published at the same turn."""
        run = asyncio.create_task(self._executor.execute(job, turn))
        self._alone.add(run)
        if self._halting:  # fetched as the stop came
            run.cancel()
        try:
            return await run
        except asyncio.CancelledError:
            if not self._halting:
                raise
            await self._redeliver(Redelivery(job, turn, None))
            return None
        finally:
            self._alone.discard(run)

    async def _redeliver(self, redelivery: Redelivery) -> None:
        """The insert retries like a completion write: without it the job would end with no copy
        and no outcome. A repeat of one that did land only merges into it."""
        at = redelivery.not_before
        for delay in (*COMPLETION_RETRY_DELAYS, None):
            try:
                await redeliver_async(
                    self._app, redelivery.job, redelivery.turn,
                    schedule_at=None if at is None else datetime.fromtimestamp(at, UTC))
                return
            except Exception:
                if delay is None:
                    raise
                logger.warning("a redelivery failed; retrying", exc_info=True)
                await asyncio.sleep(delay)
