"""A job's heavy runs take their type's lane one at a time, and a job that kills its worker twice
is not run again (decision 0045), over real PostgreSQL and a real procrastinate worker."""

from __future__ import annotations

import asyncio
import time

import procrastinate
import pytest
from fakes.transactions import FakeTransactions
from runtime_fakes import apply_procrastinate_schema

from central.infra.asset_records import PgAssetRecords
from central.infra.execution import JobExecutor
from central.infra.job_queue import build_app, decode, defer, redeliver_async
from central.infra.outcomes import JobOutcomes
from central.infra.queue_ops import QueueRescue
from central.infra.runtime import JobRuntime
from central.infra.transactions import PgTransactions, pg_connection
from central.infra.turn import DEATHS_ALLOWED, WORKER_DIED, Turn
from central.kernel.handling import RunAlone
from central.kernel.jobs import Delivery, Job, QueueName, job_keys
from contracts.time import ManualClock, SystemClock


class Heavy(Job[None], name="test.lane_heavy",
            delivery=Delivery(queue=QueueName.TRANSCODE, lane="test_lane")):
    name: str


class Light(Job[None], name="test.lane_light", delivery=Delivery(queue=QueueName.TRANSCODE)):
    name: str


class HeavyHandler:
    def __init__(self, gate: asyncio.Event | None = None):
        self.running = self.most = self.asked = 0
        self.done: list[str] = []
        self.gate = gate or asyncio.Event()

    async def handle(self, job: Heavy) -> None:
        self.asked += 1
        raise RunAlone

    async def handle_alone(self, job: Heavy) -> None:
        self.running += 1
        self.most = max(self.most, self.running)
        try:
            await self.gate.wait()
            self.done.append(job.name)
        finally:
            self.running -= 1


class LightHandler:
    def __init__(self):
        self.done: list[str] = []

    async def handle(self, job: Light) -> None:
        self.done.append(job.name)


class Lane:
    def __init__(self, registry, *, slots=2):
        self.db, self.dsn = registry.db, registry.db.dsn
        apply_procrastinate_schema(self.dsn)
        self.transactions = PgTransactions(self.db)
        self.heavy, self.light = HeavyHandler(), LightHandler()
        self.runtime = JobRuntime(
            self.dsn, [self.heavy, self.light], slots, transactions=self.transactions,
            assets=PgAssetRecords(SystemClock()), clock=SystemClock(), catalog=(Heavy, Light))
        self.app = build_app(procrastinate.SyncPsycopgConnector(conninfo=self.dsn), (Heavy, Light), None)

    def publish(self, *jobs, turn=Turn()):
        with self.transactions.begin() as tx:
            return [defer(self.app, job, turn, connection=pg_connection(tx)) for job in jobs]

    def rows(self, status):
        with self.db.transaction() as conn:
            return [(*decode(row["task_name"], row["args"]), row["lock"]) for row in conn.execute(
                "SELECT task_name, args, lock FROM procrastinate_jobs WHERE status::text=%s ORDER BY id",
                (status,)).fetchall()]

    def outcome(self, job):
        with self.transactions.begin() as tx:
            return JobOutcomes().get(tx, job_keys(job).lock)

    def run(self, scenario):
        async def within():
            running = asyncio.create_task(self.runtime.run())
            try:
                await scenario()
            finally:
                self.runtime.stop()
                await asyncio.wait_for(running, 20)
        asyncio.run(within())


async def until(true, what):
    deadline = time.monotonic() + 20
    while not true():
        assert time.monotonic() < deadline, what
        await asyncio.sleep(.02)


@pytest.fixture
def lane(registry):
    return Lane(registry)


def test_heavy_runs_go_one_at_a_time_and_hold_no_slot_while_they_wait(lane):
    """Two slots and four heavy jobs: the light ones still all run. Mutation probe: keep the asset
    lock for a delivery that runs alone -> two heavy runs at once and the light ones wait."""
    lane.publish(*(Heavy(name=str(n)) for n in range(4)))
    lane.publish(*(Light(name=str(n)) for n in range(6)))

    async def scenario():
        await until(lambda: len(lane.light.done) == 6 and lane.heavy.running == 1
                    and lane.heavy.asked == 4, "the light jobs waited")
        lane.heavy.gate.set()
        await until(lambda: len(lane.heavy.done) == 4, "the lane stopped")
    lane.run(scenario)
    assert lane.heavy.most == 1 and lane.heavy.asked == 4
    assert lane.outcome(Heavy(name="0")).status == "ok"


def test_a_stop_cancels_a_run_that_is_alone_and_publishes_it_again_unblamed(lane):
    """Mutation probe: wait for it as for any job -> the stop hangs until the process is killed."""
    lane.publish(Heavy(name="long"))

    async def scenario():
        await until(lambda: lane.heavy.running == 1, "it never ran")
    started = time.monotonic()
    lane.run(scenario)
    assert time.monotonic() - started < 15
    assert [row[:2] for row in lane.rows("todo")] == [(Heavy(name="long"), Turn(alone=True))]
    assert lane.rows("doing") == [] and lane.outcome(Heavy(name="long")) is None


def rescue(lane):
    async def once():
        admin = QueueRescue(lane.dsn, job_types=(Heavy, Light))
        try:
            return await admin.rescue()
        finally:
            await admin.aclose()
    return asyncio.run(once())


def die(lane):
    """The next job is taken by a worker that is never heard again."""
    with lane.db.transaction() as conn:
        worker = conn.execute("INSERT INTO procrastinate_workers (last_heartbeat) VALUES "
                              "(now() - interval '1 hour') RETURNING id").fetchone()["id"]
        assert conn.execute("SELECT id FROM procrastinate_fetch_job_v2(%s, %s)",
                            ([QueueName.TRANSCODE.value], worker)).fetchone()["id"]


def test_a_job_that_kills_its_worker_is_tried_once_more_alone_and_then_fails(lane):
    """Mutation probes: re-publish at the same turn (as before) -> it is re-queued for ever; count
    no death for a run that was not alone -> a third run."""
    job = Heavy(name="deadly")
    lane.publish(job)
    die(lane)
    assert rescue(lane) == 1
    assert lane.rows("todo") == [(job, Turn(alone=True, deaths=1), "lane:test_lane")]
    die(lane)
    assert rescue(lane) == 1

    async def scenario():
        await until(lambda: lane.outcome(job) is not None, "no outcome")
    lane.run(scenario)
    assert (lane.outcome(job).status, lane.outcome(job).reason) == ("terminal", WORKER_DIED)
    assert lane.heavy.asked == lane.heavy.most == 0  # never run by this worker
    assert lane.rows("todo") == []


def test_a_job_of_a_type_with_no_lane_is_republished_as_it_was(lane):
    lane.publish(Light(name="bystander"), turn=Turn(2))
    die(lane)
    assert rescue(lane) == 1
    assert lane.rows("todo") == [(Light(name="bystander"), Turn(2), None)]


def test_a_hand_over_that_merges_into_a_waiting_copy_takes_that_copy_to_the_lane(lane):
    """A request made while the check ran left a plain copy: without the carry each copy would
    hand over to the next for ever, and a death would be forgotten."""
    job = Heavy(name="twice")
    lane.publish(job, turn=Turn(1))

    async def hand_over(turn):
        async with lane.runtime._app.open_async():
            return await redeliver_async(lane.runtime._app, job, turn)
    assert asyncio.run(hand_over(Turn(alone=True, deaths=1))) is False
    assert lane.rows("todo") == [(job, Turn(1, alone=True, deaths=1), "lane:test_lane")]
    assert asyncio.run(hand_over(Turn(2))) is False
    assert lane.rows("todo") == [(job, Turn(2, alone=True, deaths=1), "lane:test_lane")]


def test_turns():
    assert Turn(1, alone=True, deaths=1).retry() == Turn(2, deaths=1)  # a wait never holds the lane
    assert Turn(1).after_death(lane=False) == Turn(1)
    assert Turn(1).after_death(lane=True).after_death(lane=True).deaths == DEATHS_ALLOWED
    for bad in (dict(attempt=-1), dict(attempt=True), dict(alone=1), dict(deaths=-1)):
        with pytest.raises(ValueError):
            Turn(**bad)


def test_a_lane_and_a_handler_that_runs_alone_go_together():
    class NoLane:
        async def handle(self, job: Heavy) -> None:
            return None

    with pytest.raises(TypeError, match="go together"):
        JobExecutor([NoLane()], transactions=FakeTransactions(), outcomes=JobOutcomes(),
                    assets=PgAssetRecords(ManualClock(0.0)), clock=ManualClock(0.0),
                    redeliver=None, catalog=(Heavy,))
    with pytest.raises(ValueError, match="invalid_lane"):
        Delivery(queue=QueueName.FETCH, lane="Bad Lane")
