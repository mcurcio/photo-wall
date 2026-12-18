"""The composition helper, the worker root's one signal handler, and migration 022.

The wiring cases need no database: nothing in `central.content_wiring` connects at build time.
The 022 case needs PostgreSQL (`PHOTO_WALL_TEST_DATABASE_URL`) and skips without it.
"""

from __future__ import annotations

import asyncio
import importlib
import os
import signal
from pathlib import Path

import pytest
from runtime_fakes import PrepareMediaStub, apply_procrastinate_schema

from central.content_wiring import (
    WAITER_SLOTS,
    WORKER_CONCURRENCY,
    ContentServices,
    build_content_services,
    build_job_runtime,
)
from central.fleet.pi_reboot import NoHubReboot
from central.fleet.player_restart import NoHubPlayerRestart
from central.infra.node_state_mirror import NodeStateMirror
from central.infra.outcome_feed import OutcomeFeed
from central.infra.queue_ops import QueueRescue
from central.infra.runtime import JobRuntime
from contracts.time import ManualClock

DSN = "postgresql://unused.invalid/none"
ENV = {
    "PHOTO_WALL_RELEASE_REPO": "example/photo-wall",
    "PHOTO_WALL_RELEASE_TOKEN": "token-value",
}
MIGRATION_022 = (Path(__file__).parents[1] / "central" / "migrations"
                 / "022_retire_release_queue.sql")


class NoLibrary:
    """The injected thumbnail origin: wiring never calls it at build time."""

    async def thumbnail(self, asset_id, into):
        raise AssertionError("not called at build time")


class StubDatabase:
    """Only what the wiring reads at build time; any query would fail loudly."""

    dsn = DSN

    def healthy(self) -> bool:
        return True

    def transaction(self):
        raise AssertionError("the wiring must not touch the database at build time")


def test_build_job_runtime_passes_every_boot_check(tmp_path):
    # JobRuntime.__init__ raises unless every CATALOG type has exactly one handler and the
    # concurrency is a positive whole number.
    runtime = build_job_runtime(StubDatabase(), ManualClock(0.0), cache_root=tmp_path, env=ENV,
                                thumbnails=NoLibrary(), media_maker=PrepareMediaStub(), reboot=NoHubReboot(),
                                player_restart=NoHubPlayerRestart())
    assert isinstance(runtime, JobRuntime)
    assert WORKER_CONCURRENCY == 6   # one worker over every queue: today's 2 per queue, summed


def test_the_job_runtime_owns_and_closes_its_queue_ops_pool(tmp_path):
    # No caller-held pool: `run()` closes it when the runtime ends (JobRuntime tests prove when).
    runtime = build_job_runtime(StubDatabase(), ManualClock(0.0), cache_root=tmp_path, env=ENV,
                                thumbnails=NoLibrary(), media_maker=PrepareMediaStub(), reboot=NoHubReboot(),
                                player_restart=NoHubPlayerRestart())
    assert [type(owned) for owned in runtime._owned] == [QueueRescue]
    (start,) = runtime._on_start                       # the rescue at the worker's start
    assert start.__self__ is runtime._owned[0] and start.__name__ == "rescue_at_start"


def test_build_content_services_owns_one_feed_and_binds_no_handler(tmp_path):
    services = build_content_services(StubDatabase(), ManualClock(0.0), cache_root=tmp_path)
    assert isinstance(services, ContentServices)
    assert isinstance(services.feed, OutcomeFeed)
    assert services.probe.ready() is True
    assert WAITER_SLOTS == 32


def test_cold_thumbnails_wait_two_seconds_in_four_slots_of_their_own(tmp_path):
    """Console DDD §40: a fifth concurrent cold tile is busy at once, and while four wait the
    shared reader (Players' bases, packages) keeps every one of its slots."""
    from datetime import timedelta

    from central.assets.reader import Unavailable
    from central.content_wiring import THUMBNAIL_WAIT
    from central.kernel.job_types import FetchLibraryThumbnail
    from central.kernel.ports import Candidates
    from central.kernel.publishing import Pending

    services = build_content_services(StubDatabase(), ManualClock(0.0), cache_root=tmp_path)
    reader = services.thumbnail_reader
    assert THUMBNAIL_WAIT == timedelta(seconds=2) and reader._wait_timeout == THUMBNAIL_WAIT
    candidates = Candidates(jobs=(FetchLibraryThumbnail(asset_id="asset-" + "a" * 64),),
                            pinned=True)

    async def main():
        release = asyncio.Event()

        class Handle:
            async def wait(self, *, timeout):
                await release.wait()
                return Pending()

        async def publish(job):
            return Handle()

        reader._open_first = lambda jobs: None  # always cold
        reader._publish_request = publish
        waiting = [asyncio.create_task(reader.read(candidates)) for _ in range(4)]
        async with asyncio.timeout(5):
            while reader._slots.in_use < 4:
                await asyncio.sleep(0.005)
        fifth = await asyncio.wait_for(reader.read(candidates), 0.5)
        assert fifth == Unavailable("busy", 5)
        assert services.reader._slots.in_use == 0
        release.set()
        assert await asyncio.gather(*waiting) == [Unavailable("timeout", 5)] * 4

    asyncio.run(main())


def test_without_servability_no_thumbnail_resolves(tmp_path):
    services = build_content_services(StubDatabase(), ManualClock(0.0), cache_root=tmp_path)
    assert asyncio.run(services.thumbnails.resolve("asset-" + "a" * 64)) is None


def test_the_worker_module_imports_without_the_release_queue():
    module = importlib.import_module("media.worker")
    assert not hasattr(module, "worker_queues")
    assert not hasattr(module, "register_app_release_tasks")


class FakeMediaApp:
    def __init__(self) -> None:
        self.kwargs: dict | None = None
        self.stopped_gracefully = False

    async def run_worker_async(self, **kwargs) -> None:
        self.kwargs = kwargs
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.stopped_gracefully = True  # procrastinate: finish running jobs, then re-raise
            raise


class FakeRuntime:
    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self.stops = 0

    async def run(self) -> None:
        await self._stop.wait()

    def stop(self) -> None:
        self.stops += 1
        self._stop.set()


def test_one_sigterm_stops_both_loops_and_the_worker_returns_normally():
    from media.worker import _media_queue, _run_workers

    app, runtime = FakeMediaApp(), FakeRuntime()

    async def main() -> None:
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, os.kill, os.getpid(), signal.SIGTERM)
        media = _media_queue(app, {"media_worker": object()})
        await asyncio.wait_for(_run_workers(media, runtime, None), 5)
        # the handler is removed again: SIGTERM is back to the default disposition
        assert signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, None)

    asyncio.run(main())
    assert runtime.stops == 1
    assert app.stopped_gracefully
    assert app.kwargs is not None
    assert app.kwargs["queues"] == ["photo-wall-media"]
    assert app.kwargs["install_signal_handlers"] is False


def test_a_failing_loop_stops_the_other():
    from media.worker import _media_queue, _run_workers

    class Broken(FakeRuntime):
        async def run(self) -> None:
            raise RuntimeError("boom")

    app = FakeMediaApp()

    async def main() -> None:
        await _run_workers(_media_queue(app, {}), Broken(), None)

    with pytest.raises(ExceptionGroup):
        asyncio.run(main())
    assert app.stopped_gracefully


def test_a_failing_node_bus_ends_the_worker_with_its_failure():
    from media.worker import _media_queue, _run_workers

    class BrokenBus:
        mirror = NodeStateMirror()

        async def run(self, stop: asyncio.Event) -> None:
            raise RuntimeError("hub_store_failed")

    app = FakeMediaApp()

    async def main() -> None:
        await _run_workers(_media_queue(app, {}), FakeRuntime(), BrokenBus())

    with pytest.raises(ExceptionGroup) as caught:
        asyncio.run(asyncio.wait_for(main(), 5))
    assert [str(e) for e in caught.value.exceptions] == ["hub_store_failed"]
    assert app.stopped_gracefully


class Returns(FakeRuntime):
    async def run(self) -> None:
        return None  # e.g. procrastinate ended a worker whose LISTEN connection failed


async def _returns() -> None:
    return None


@pytest.mark.parametrize("which", ["media", "jobs"])
def test_a_loop_that_returns_while_not_stopping_fails_the_worker(which):
    from media.worker import _media_queue, _run_workers

    app = FakeMediaApp()

    async def main() -> None:
        if which == "media":
            await _run_workers(_returns(), FakeRuntime(), None)
        else:
            await _run_workers(_media_queue(app, {}), Returns(), None)

    with pytest.raises(ExceptionGroup) as caught:
        asyncio.run(asyncio.wait_for(main(), 5))
    assert [str(e) for e in caught.value.exceptions] == ["worker_exited"]
    if which == "jobs":
        assert app.stopped_gracefully


def test_the_media_loop_maintains_once_at_boot_then_runs_its_queue():
    """The boot pass checks in (the healthcheck's guarantee) before the queue starts; media
    variants are the job runtime's, so the loop waits for no writer lock."""
    from media.worker import _media_loop

    order = []

    class Worker:
        async def maintain(self) -> None:
            order.append("maintain")

    async def queue() -> None:
        order.append("queue")

    asyncio.run(_media_loop(Worker(), queue))
    assert order == ["maintain", "queue"]


# -- migration 022 (PostgreSQL) --------------------------------------------------------------------


def test_022_cancels_pending_release_queue_tasks_only(registry):
    db = registry.db
    apply_procrastinate_schema(db.dsn)
    with db.transaction() as conn:
        for queue, status in (("photo-wall-app-release", "todo"),
                              ("photo-wall-app-release", "succeeded"),
                              ("photo-wall-media", "todo")):
            conn.execute(
                "INSERT INTO procrastinate_jobs (queue_name, task_name, args, status) "
                "VALUES (%s, 'legacy.task', '{}', %s)", (queue, status))
    with db.transaction() as conn:
        conn.execute(MIGRATION_022.read_text())
    with db.transaction() as conn:
        rows = conn.execute("SELECT queue_name, status::text AS status FROM procrastinate_jobs "
                            "ORDER BY id").fetchall()
        events = conn.execute("SELECT type::text AS type FROM procrastinate_events "
                              "WHERE type = 'cancelled'").fetchall()
    assert [(r["queue_name"], r["status"]) for r in rows] == [
        ("photo-wall-app-release", "cancelled"),
        ("photo-wall-app-release", "succeeded"),
        ("photo-wall-media", "todo"),
    ]
    assert len(events) == 1


def test_022_is_a_no_op_before_procrastinate_is_installed(empty_database):
    # db.migrate() runs 022 before any procrastinate schema exists (the test template installs
    # it after migrating, as Central's start does).
    from central.db import Database

    database = Database(empty_database, application_name="photo-wall-test")
    try:
        database.migrate()
        with database.transaction() as conn:
            assert conn.execute("SELECT to_regclass('procrastinate_jobs') IS NULL AS absent"
                                ).fetchone()["absent"]
            assert conn.execute("SELECT 1 FROM schema_migrations WHERE name = %s",
                                (MIGRATION_022.name,)).fetchone() is not None
    finally:
        database.close()
