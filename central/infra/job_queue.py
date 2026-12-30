"""The ONLY mapping between kernel jobs and procrastinate.

A job type becomes one procrastinate task named `TASK_PREFIX + job_name`, on its delivery's queue
and priority, with `retry=None`: procrastinate never retries in place, because the runtime
retries by re-publishing (design §10.1). The locks come from `job_keys` and the job's type;
callers never write them. `queueing_lock` (one pending copy) is taken by every job.
`lock` (one running copy) is taken only by asset fetches, where it saves a second download, and by
a delivery that runs alone: that one takes its type's lane (`Delivery.lane`) instead, so
procrastinate runs one of them at a time and the others wait as `todo` rows that hold no slot.
Every other job may overlap itself, so a stalled rescue never blocks the next tick (idempotent
jobs §6). The key itself is still the `job_outcomes` key and the NOTIFY payload. A periodic job
type is additionally registered with `app.periodic`, carrying the constant locks of its
field-less job, so a tick and an on-demand publish merge (PB9).

Task kwargs are the job's `model_dump(mode="json")` plus the turn (`central/infra/turn.py`) under
`ATTEMPT_KWARG`, `ALONE_KWARG` and `DEATHS_KWARG`.
procrastinate passes kwargs through verbatim (worker.py:301), and pydantic forbids fields that
start with `_`, so the turn can never collide with a job field. A periodic tick adds a
`timestamp` kwarg, which `decode` drops (the kernel reserves that field name).

`async_connector` is the ONLY way to build an async procrastinate connector (ruff TID251 bans
`procrastinate.PsycopgConnector` everywhere else).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Final

import procrastinate
import psycopg_pool
from procrastinate.exceptions import AlreadyEnqueued

from central.db import PoolName, with_application_name
from central.infra.turn import Turn
from central.kernel.jobs import PERIODIC_CADENCES, Job, job_keys, registered_job_type

TASK_PREFIX: Final = "photo_wall."
ATTEMPT_KWARG: Final = "_attempt"
ALONE_KWARG: Final = "_alone"
DEATHS_KWARG: Final = "_deaths"
_TIMESTAMP_KWARG: Final = "timestamp"  # added by procrastinate's periodic deferrer

TaskBody = Callable[[Job[Any], Turn], Awaitable[None]]


def task_name(job_type: type[Job[Any]]) -> str:
    return TASK_PREFIX + job_type.job_name


def job_kwargs(job: Job[Any], turn: Turn) -> dict[str, Any]:
    """The task kwargs of one delivery of `job`; `alone` and `deaths` only when set."""
    job_keys(job)  # TypeError for an unregistered job type
    lane = {ALONE_KWARG: turn.alone, DEATHS_KWARG: turn.deaths}
    return {**job.model_dump(mode="json"), ATTEMPT_KWARG: turn.attempt,
            **{name: value for name, value in lane.items() if value}}


def decode(task_name: str, kwargs: Mapping[str, Any]) -> tuple[Job[Any], Turn]:
    """The job and turn a task row carries; `KeyError` for a task that is not ours."""
    if not task_name.startswith(TASK_PREFIX):
        raise KeyError(task_name)
    job_type = registered_job_type(task_name[len(TASK_PREFIX):])
    fields = dict(kwargs)
    fields.pop(_TIMESTAMP_KWARG, None)
    turn = Turn(attempt=fields.pop(ATTEMPT_KWARG, 0), alone=fields.pop(ALONE_KWARG, False),
                deaths=fields.pop(DEATHS_KWARG, 0))
    return job_type.model_validate(fields), turn


def periodic_cron(every: timedelta) -> str:
    """A six-field croniter expression with SECONDS LAST (the `media/task_queue.py` convention).

    croniter reads a sixth field as seconds; a seconds-first expression would silently mean a
    different schedule, so the trailing `0` pins each fire to second 0.
    """
    if every not in PERIODIC_CADENCES:
        raise ValueError("invalid_every")
    minutes = int(every.total_seconds()) // 60
    if minutes < 60:
        return f"*/{minutes} * * * * 0"
    hours = minutes // 60
    if hours < 24:
        return f"0 */{hours} * * * 0"
    return "0 0 * * * 0"


def _pool_without_check(**pool_args: Any) -> psycopg_pool.AsyncConnectionPool:
    # procrastinate 3.9.0 passes `check=AsyncConnectionPool.check_connection` to every async pool
    # (psycopg_connector.py `_create_pool`). psycopg_pool 3.3.1 runs that check under
    # `except CLIENT_EXCEPTIONS`, which includes `asyncio.CancelledError` (pool_async.py
    # `_getconn_with_check_loop`): a cancel landing during the check is swallowed and getconn
    # retries, so a cancelled loop-forever side task (heartbeat, periodic deferrer, abort poll)
    # never finishes and the worker hangs on SIGTERM. Cost: a connection broken while idle (a
    # PostgreSQL restart) now fails its next use instead of being replaced silently.
    return psycopg_pool.AsyncConnectionPool(**{**pool_args, "check": None})


def async_connector(dsn: str, *, application_name: PoolName,
                    **pool_args: Any) -> procrastinate.PsycopgConnector:
    """An async procrastinate connector whose pool a cancel always stops (no getconn check),
    connecting as `application_name` (`with_application_name`)."""
    return procrastinate.PsycopgConnector(conninfo=with_application_name(dsn, application_name),
                                          pool_factory=_pool_without_check, **pool_args)


def _publish_only(job_type: type[Job[Any]]) -> TaskBody:
    async def refuse(job: Job[Any], turn: Turn) -> None:
        raise RuntimeError(f"publish-only app cannot run {job_type.job_name}")

    return refuse


def _lock(job: Job[Any], turn: Turn) -> str | None:
    """The one-running-copy lock: the lane's for a delivery that runs alone, else an asset fetch's
    key, None for every other job type."""
    lane = type(job).delivery.lane
    if turn.alone and lane is not None:
        return "lane:" + lane
    return job_keys(job).lock if type(job).asset_kind is not None else None


def _priority(job_type: type[Job[Any]], turn: Turn) -> int:
    """A job whose worker died goes ahead of its lane: it may be a photo that only ran beside the
    culprit, and must not wait behind every conversion."""
    return job_type.delivery.priority + (1 if turn.deaths else 0)


def _register(app: procrastinate.App, job_type: type[Job[Any]], body: TaskBody) -> None:
    name = task_name(job_type)
    delivery = job_type.delivery

    async def run(context: Any, **kwargs: Any) -> None:
        await body(*decode(context.job.task_name, kwargs))

    run.__name__ = run.__qualname__ = name
    task = app.task(name=name, queue=delivery.queue.value, priority=delivery.priority,
                    retry=None, pass_context=True)(run)
    if delivery.every is not None:
        tick = job_type()
        app.periodic(cron=periodic_cron(delivery.every), periodic_id=job_type.job_name,
                     lock=_lock(tick, Turn()), queueing_lock=job_keys(tick).queueing_lock)(task)


def build_app(connector: procrastinate.BaseConnector, job_types: Sequence[type[Job[Any]]],
              body: TaskBody | None) -> procrastinate.App:
    """One task per job type; `body` None builds a publish-only app whose tasks refuse to run."""
    if len(set(job_types)) != len(job_types):
        raise ValueError("duplicate_job_type")
    app = procrastinate.App(connector=connector)
    for job_type in job_types:
        registered_job_type(job_type.job_name)  # KeyError for an unregistered type
        _register(app, job_type, body if body is not None else _publish_only(job_type))
    return app


def _deferrer(app: procrastinate.App, job: Job[Any], turn: Turn, *, connection: Any,
              schedule_at: datetime | None) -> Any:
    # allow_unknown=False: a type this app was not built with must never land on the
    # procrastinate "default" queue.
    return app.configure_task(task_name(type(job)), allow_unknown=False, lock=_lock(job, turn),
                              priority=_priority(type(job), turn),
                              queueing_lock=job_keys(job).queueing_lock, connection=connection,
                              schedule_at=schedule_at)


def defer(app: procrastinate.App, job: Job[Any], turn: Turn, *, connection: Any,
          schedule_at: datetime | None = None) -> bool:
    """Insert one delivery through the caller's connection; True inserted, False merged.

    The insert runs in a SAVEPOINT (`connection.transaction()`, the `media_queue.py` pattern) and
    `AlreadyEnqueued` is caught OUTSIDE it, so a merge rolls back only the savepoint and never
    aborts the caller's transaction.
    """
    kwargs = job_kwargs(job, turn)
    deferrer = _deferrer(app, job, turn, connection=connection, schedule_at=schedule_at)
    try:
        with connection.transaction():
            deferrer.defer(**kwargs)
    except AlreadyEnqueued:
        return False
    return True


_PENDING_SQL: Final = ("SELECT task_name, args, status FROM procrastinate_jobs WHERE queueing_lock = %s "
                       "AND task_name = %s AND status IN ('todo', 'doing') ORDER BY id")


def pending_in(connection: Any, job: Job[Any]) -> tuple[tuple[Job[Any], str], ...]:
    """The copies of `job`'s type under its queueing lock not yet finished, oldest first, each
    with its status ('todo': the one pending copy; 'doing': running), as `connection` sees them."""
    rows = connection.execute(_PENDING_SQL, (job_keys(job).queueing_lock, task_name(type(job)))).fetchall()
    return tuple((decode(row["task_name"], row["args"])[0], str(row["status"])) for row in rows)


async def defer_async(app: procrastinate.App, job: Job[Any], turn: Turn, *,
                      schedule_at: datetime | None = None) -> bool:
    """Insert one delivery through the app's own (opened) async pool; True inserted, False merged."""
    kwargs = job_kwargs(job, turn)
    deferrer = _deferrer(app, job, turn, connection=None, schedule_at=schedule_at)
    try:
        await deferrer.defer_async(**kwargs)
    except AlreadyEnqueued:
        return False
    return True


_CARRY_TURN: Final = (
    "UPDATE procrastinate_jobs SET args = args || jsonb_build_object("
    f"'{ATTEMPT_KWARG}', greatest(coalesce((args ->> '{ATTEMPT_KWARG}')::int, 0), %(attempt)s::int), "
    f"'{ALONE_KWARG}', coalesce((args ->> '{ALONE_KWARG}')::boolean, false) OR %(alone)s::boolean, "
    f"'{DEATHS_KWARG}', greatest(coalesce((args ->> '{DEATHS_KWARG}')::int, 0), %(deaths)s::int)), "
    "priority = greatest(priority, %(priority)s::int), "
    # A copy that waits for a later time must not stand in the lane until then.
    "lock = CASE WHEN %(alone)s::boolean THEN %(lock)s ELSE lock END, "
    "scheduled_at = CASE WHEN %(alone)s::boolean THEN NULL ELSE scheduled_at END "
    "WHERE status = 'todo' AND queueing_lock = %(queueing_lock)s AND task_name = %(task_name)s RETURNING id")
_REDELIVER_TRIES: Final = 3


async def redeliver_async(app: procrastinate.App, job: Job[Any], turn: Turn, *,
                          schedule_at: datetime | None = None) -> bool:
    """Another delivery of `job` after one of its own: True inserted, False merged into the key's
    pending (`todo`) copy, which then carries at least this turn.

    A merge must not reset the backoff, lose the lane or forget a dead worker: the pending copy may
    be a request's `Turn()`. A pending copy that a worker takes between the insert and the merge
    leaves room for a new one, so the insert is tried again.
    """
    for _ in range(_REDELIVER_TRIES):
        if await defer_async(app, job, turn, schedule_at=schedule_at):
            return True
        if await app.connector.execute_query_all_async(
                _CARRY_TURN, attempt=turn.attempt, alone=turn.alone, deaths=turn.deaths,
                lock=_lock(job, turn), priority=_priority(type(job), turn),
                queueing_lock=job_keys(job).queueing_lock, task_name=task_name(type(job))):
            return False
    raise RuntimeError("redelivery_raced")
