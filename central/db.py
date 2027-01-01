"""PostgreSQL transaction boundary and forward-only, checksum-verified migrations."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Any, Literal, Protocol

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, TooManyRequests

from contracts.time import Clock

MEDIA_LOCK = 734118325
MIGRATION_LOCK = 734118321
MIGRATIONS = Path(__file__).with_name("migrations")

REQUEST_LOCK_TIMEOUT = "5s"
REQUEST_STATEMENT_TIMEOUT = "10s"
"""A request's limits: every `transaction()` gives up a lock after 5 s and cancels a statement after
10 s, so a stalled commit answers 503 `lock_busy` instead of holding the pool. They are the pool's
connections' own settings, given once when each connects (`request_options`), not two `SET LOCAL`s
in every transaction (2026-12-15: two of a one-row lookup's five statements). Nothing sets them for a
session, so a pooled connection keeps them; a transaction that needs others sets its own `SET LOCAL`
(a migration does)."""


def request_options(dsn: str) -> str:
    """The connection's `options` with the request limits added to any `dsn` already gives."""
    given = conninfo_to_dict(dsn).get("options") or ""
    limits = f"-c lock_timeout={REQUEST_LOCK_TIMEOUT} -c statement_timeout={REQUEST_STATEMENT_TIMEOUT}"
    return f"{given} {limits}".strip()

MIGRATION_LOCK_TIMEOUT = "15min"
"""A migration run is not a request: it runs at start, before Central serves, and one statement may
copy a whole table (migration 119's bus record took past 10 s at production's size, so under a
request's limits the whole chain rolled back and Central could not start). Its statements have no
time limit, and it waits this long for a lock: the web process and the worker both migrate at
start, and the second waits on the migration lock for as long as the first migrates."""

PoolName = Literal[
    "photo-wall-web",              # central/app.py: Central's API process
    "photo-wall-bus",              # central/node_bus_wiring.py: the worker's bus task
    "photo-wall-worker",           # media/worker.py build_repository: the worker's own pool
    "photo-wall-jobs",             # central/infra/runtime.py JobRuntime
    "photo-wall-media-jobs",       # media/task_queue.py create_worker_app
    "photo-wall-queue-ops",        # central/infra/queue_ops.py QueueRescue
    "photo-wall-publisher",        # central/infra/publisher.py
    "photo-wall-media-defer",      # central/media_queue.py ProcrastinateMediaQueue
    "photo-wall-schema",           # central/media_queue.py: the schema-install lock connection
    "photo-wall-lock-waits",       # central/lock_waits.py: naming a lock's holders
    "photo-wall-player-state",     # LISTEN, central/app.py: the Player sockets' wakes
    "photo-wall-player-identity",  # LISTEN, central/app.py: the kept Player identities' drops
    "photo-wall-own-shows",        # LISTEN, central/node_bus_wiring.py: the own shows' sender
    "photo-wall-node-watches",     # LISTEN, central/app.py: the enrolled set the web process watches
    "photo-wall-scheduler",        # LISTEN, central/app.py: the scheduler's wakes
    "photo-wall-home",             # LISTEN, central/app.py: Home's changes (decision 0039)
    "photo-wall-output-documents", # LISTEN, central/infra/display_store.py
    "photo-wall-room-lights",      # LISTEN, central/node_bus_wiring.py
    "photo-wall-fleet-wakes",      # LISTEN, central/node_bus_wiring.py: equipment and releases
    "photo-wall-outcome-feed",     # LISTEN, central/infra/outcome_feed.py
    "photo-wall-demo",             # scripts/demo_wall.py
    "photo-wall-test",             # tests only
]
"""Every pool's and connection's `application_name`, so a pg_stat_activity sample or a
pg_stat_statements row names its source (decision 0034). The one home of the names."""


def with_application_name(dsn: str, name: PoolName) -> str:
    """`dsn` with `application_name` set to `name` (psycopg.conninfo.make_conninfo), every other
    parameter kept; a name already in `dsn` is replaced. The one way any pool or connection is
    named."""
    return make_conninfo(dsn, application_name=name)


class TransactionClock(Protocol):
    """The time of a fact written or compared by more than one process (console DDD G11).

    Read on the caller's held connection, never on one of its own: there is no
    connection-free form, so a read inside a transaction cannot take a second pooled
    connection. Clocks compare only to themselves (R10), so every process that
    writes or compares such a time uses the same one.
    """

    def now_in(self, conn: Any) -> float: ...


class DatabaseTransactionClock:
    """PostgreSQL's clock, read on the held connection: Central and every worker process.

    `clock_timestamp()` is the statement's own time, not the transaction's start
    (`now()`), so a long transaction neither stamps nor compares a stale time. It is
    a plain SELECT, valid inside a REPEATABLE READ READ ONLY transaction.
    """

    __slots__ = ()

    def now_in(self, conn: Any) -> float:
        return float(conn.execute(
            "SELECT EXTRACT(EPOCH FROM clock_timestamp()) AS now").fetchone()["now"])


class ProcessTransactionClock:
    """A process clock behind the same port: tests (ManualClock) only, never composed in production."""

    __slots__ = ("clock",)

    def __init__(self, clock: Clock):
        self.clock = clock

    def now_in(self, conn: Any) -> float:
        if conn is None:
            raise TypeError("now_in requires the held connection")
        return self.clock.utc()


class Database:
    """One process's PostgreSQL pool and transaction boundary.

    Its waiting queue is bounded and the pool recovers by itself once the database is back,
    whatever the outage's length. psycopg_pool takes a timed-out waiter out of its queue only
    when a connection is added or returned, so during an outage the queue keeps every timed-out
    waiter (and the traceback its error holds). `max_waiting` bounds that queue; past it a
    request is refused (`TooManyRequests`) before psycopg_pool would ask the pool to grow. So
    `transaction` turns a refusal into the event that grows the pool: it calls the pool's own
    `check()`, which starts a growth attempt when none runs. Once the database answers, that
    connection is handed down the queue, every timed-out waiter is dropped, and requests run
    again. Before 2026-10-28 a refusal grew nothing: an outage longer than `reconnect_timeout`
    left the queue full of timed-out waiters and the pool empty, and Central needed a restart.
    `reconnect_timeout` is psycopg_pool's own setting (how long one growth attempt retries
    before it gives up); only tests lower it.
    """

    def __init__(self, dsn: str, *, application_name: PoolName, pool_size: int = 10,
                 reconnect_timeout: float = 300.0):
        """The pool connects with `with_application_name(dsn, application_name)`. `self.dsn` stays
        the unnamed `dsn`, so a caller deriving its own connection from it names that connection
        itself. No default: a pool cannot be built unnamed."""
        if type(pool_size) is not int or not 1 <= pool_size <= 100:
            raise ValueError("pool_size must be between 1 and 100")
        self.dsn = dsn
        self._pool = ConnectionPool(
            with_application_name(dsn, application_name),
            kwargs={"row_factory": dict_row, "connect_timeout": 5, "options": request_options(dsn)},
            min_size=0,
            max_size=pool_size,
            timeout=5,
            max_waiting=pool_size * 2,
            reconnect_timeout=reconnect_timeout,
            open=False,
            name=application_name,
        )
        self._pool_lock = Lock()
        self._pool_open = False

    def open(self) -> None:
        if self._pool_open:
            return
        with self._pool_lock:
            if not self._pool_open:
                self._pool.open(wait=True, timeout=5)
                self._pool_open = True

    def close(self) -> None:
        with self._pool_lock:
            if self._pool_open:
                self._pool.close(timeout=5)
                self._pool_open = False

    @contextmanager
    def transaction(self):
        self.open()
        with ExitStack() as held:
            try:
                conn = held.enter_context(self._pool.connection(timeout=5))
            except TooManyRequests:
                self._pool.check()   # the refusal grows the pool when nothing else is
                raise
            # BEGIN now, as the two SET LOCALs once did: a caller's own `conn.transaction()` is then
            # a savepoint inside this transaction, never a transaction of its own that commits at
            # its end (and Procrastinate's defer on this connection is one such caller).
            held.enter_context(conn.transaction())
            yield conn

    @contextmanager
    def read_snapshot(self):
        """One READ ONLY, REPEATABLE READ transaction: every statement reads the same committed
        state and none takes a lock. `SET TRANSACTION` is the transaction's first statement."""
        with self.transaction() as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield conn

    def pool_stats(self) -> dict[str, int]:
        """Return the pool's numeric counters without exposing its connection string."""

        return {key: value for key, value in self._pool.get_stats().items()
                if isinstance(key, str) and type(value) is int}

    @staticmethod
    def _migration_limits(conn) -> None:
        conn.execute("SET LOCAL statement_timeout = 0")
        conn.execute(f"SET LOCAL lock_timeout = '{MIGRATION_LOCK_TIMEOUT}'")

    def migrate(self) -> None:
        with self.transaction() as conn:
            self._migration_limits(conn)
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_LOCK,))
            conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                name TEXT PRIMARY KEY, sha256 TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
            for path in sorted(MIGRATIONS.glob("*.sql")):
                sql = path.read_text()
                digest = sha256(sql.encode()).hexdigest()
                old = conn.execute(
                    "SELECT sha256 FROM schema_migrations WHERE name=%s", (path.name,)
                ).fetchone()
                if old:
                    if old["sha256"] != digest:
                        raise RuntimeError(f"migration checksum changed: {path.name}")
                    continue
                self._migration_limits(conn)   # a migration's own SET LOCAL ends with it (113 sets 10 s)
                conn.execute(sql)
                conn.execute("INSERT INTO schema_migrations(name,sha256) VALUES(%s,%s)",
                             (path.name, digest))

    def healthy(self) -> bool:
        with self.transaction() as conn:
            return conn.execute("SELECT 1 AS ok").fetchone()["ok"] == 1
