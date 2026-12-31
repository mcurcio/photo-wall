import logging
import re
import threading
import time

from fastapi.testclient import TestClient

from central import app as central_app
from central.coordination import Advance, StepFailure
from central.scheduler import Scheduler, scheduler_failure
from contracts.time import ManualClock

ADMIN = "health-test-operator-" + "x" * 32


class FakeDatabase:
    def __init__(self, healthy=True):
        self.available = healthy

    def migrate(self):
        pass

    def transaction(self):  # handed to the (faked) retentions, never opened
        raise AssertionError("the fake database opens no transaction")

    def healthy(self):
        if isinstance(self.available, Exception):
            raise self.available
        return self.available


class FakeMedia:
    def __init__(self):
        self.fail = False

    def request_measurements(self, _requests):
        if self.fail:
            raise RuntimeError("private worker failure")
        return 0


class FakeCoordinator:
    """The coordinator's tick as the Scheduler sees it: an `Advance`, its planning step failing
    (with the sanitized reason the real one records) while `fail_planning` is set."""

    def __init__(self):
        self.media = FakeMedia()
        self.status = NoStatus()
        self.fail_planning = False
        self.calls = 0
        self.first_tick = threading.Event()
        self.blocked = threading.Event()
        self.block_first = False
        self.block_after_first = False
        self.release = threading.Event()
        self.wake_at = None   # the Advance's own: None rests the loop SCHEDULER_IDLE_SECONDS

    def advance(self):
        self.calls += 1
        self.first_tick.set()
        if self.block_first or (self.block_after_first and self.calls > 1):
            self.blocked.set()
            self.release.wait(10)
        if self.fail_planning:
            try:
                raise RuntimeError("private coordination failure")
            except RuntimeError as exc:
                failure = StepFailure(step="planning", reason=scheduler_failure(exc))
            return Advance(projection=None, failures=(failure,))
        projection = type("Projection", (), {"acquisitions": (), "measurements": ()})()
        return Advance(projection=projection, failures=(), wake_at=self.wake_at)


class NoRetention:
    def prune(self):
        return 0

    def record(self):   # the daylight model's step (decision 0041 §6)
        return 0


class NoStatus:
    """The `status` step (central/infra/frame_status_store.py `PgFrameStatus`) with no database
    behind it: it keeps nothing, or fails while `fail` is set."""

    fail = False

    def record(self):
        if self.fail:
            raise RuntimeError("private status failure")
        return 0


def app_with(fake_db, fake_coordinator, clock, monkeypatch, *, enabled):
    monkeypatch.setattr(central_app, "Coordinator", lambda *_args, **_kwargs: fake_coordinator)
    monkeypatch.setattr(
        central_app,
        "MediaRepository",
        lambda *_args, **_kwargs: fake_coordinator.media,
    )
    monkeypatch.setattr(central_app, "NodeRecordRetention", lambda *_args, **_kwargs: NoRetention())
    monkeypatch.setattr(central_app, "WallActionRetention", lambda *_args, **_kwargs: NoRetention())
    monkeypatch.setattr(central_app, "ProblemRetention", lambda *_args, **_kwargs: NoRetention())
    monkeypatch.setattr(central_app, "DaylightModel", lambda *_args, **_kwargs: NoRetention())
    monkeypatch.setattr(central_app, "PgFrameStatus", lambda *_args, **_kwargs: fake_coordinator.status)
    return central_app.create_app(fake_db, clock, ADMIN, run_scheduler=enabled)


def wait_for(client, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get("/healthz")
        if predicate(response):
            return response
        time.sleep(.05)
    return response


DISABLED = {"enabled": False, "running": False, "status": "disabled", "last_tick": None}


def test_disabled_scheduler_preserves_database_health_semantics(monkeypatch):
    app = app_with(FakeDatabase(), FakeCoordinator(), ManualClock(1000), monkeypatch, enabled=False)
    with TestClient(app) as client:
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert response.json()["scheduler"] == DISABLED


def test_database_failure_is_unavailable_even_when_scheduler_is_disabled(monkeypatch):
    app = app_with(FakeDatabase(RuntimeError("database secret")), FakeCoordinator(),
                   ManualClock(1000), monkeypatch, enabled=False)
    with TestClient(app) as client:
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json() == {
            "status": "unavailable", "database": False, "protocol": 1, "scheduler": DISABLED,
            "problems": {"status": "disabled"}}


def test_a_failing_step_is_degraded_not_unavailable_and_recovers(monkeypatch, caplog):
    """The outage of 2026-10-27: planning failed every tick, /healthz answered 503, and the
    deploy's new pod never became ready. A step that fails while the loop ticks is 200
    "degraded", the step's facet failing with its sanitized reason (type and where, never the
    message), logged once when it starts failing and once when it recovers. Mutation probe:
    restore `healthy = database and scheduler["status"] == "ok"` (this is 503)."""
    caplog.set_level(logging.INFO, logger="central.scheduler")
    coordinator = FakeCoordinator()
    coordinator.fail_planning = True
    app = app_with(FakeDatabase(), coordinator, ManualClock(1000), monkeypatch, enabled=True)
    with TestClient(app) as client:
        assert coordinator.first_tick.wait(2)
        failed = wait_for(client, lambda response:
                          response.json()["scheduler"]["status"] == "degraded")
        assert failed.status_code == 200
        assert failed.json()["status"] == "degraded"
        planning = failed.json()["scheduler"]["steps"]["planning"]
        assert planning["status"] == "failing" and planning["since"] == 1000
        assert re.fullmatch(r"RuntimeError at \S+\.py:\d+", planning["reason"])
        assert failed.json()["scheduler"]["steps"]["runtime"]["status"] == "ok"
        deadline = time.monotonic() + 5
        while coordinator.calls < 3 and time.monotonic() < deadline:
            time.sleep(.05)
        assert coordinator.calls >= 3
        logged = [record.getMessage() for record in caplog.records
                  if record.name == "central.scheduler" and "failing" in record.getMessage()]
        assert len(logged) == 1 and logged[0].startswith("scheduler step planning failing: ")
        assert "private coordination failure" not in caplog.text
        coordinator.fail_planning = False
        recovered = wait_for(client, lambda response: response.json()["status"] == "ok")
        assert recovered.status_code == 200
        assert recovered.json()["scheduler"]["status"] == "ok"
        assert recovered.json()["scheduler"]["last_tick"] == 1000
        assert recovered.json()["scheduler"]["steps"]["planning"] == {
            "status": "ok", "since": None, "reason": None}
        assert "last_tick_monotonic" not in recovered.json()["scheduler"]
        assert any("scheduler step planning recovered" in record.getMessage()
                   for record in caplog.records)


def test_a_database_failure_is_unavailable_while_the_scheduler_ticks(monkeypatch):
    database = FakeDatabase()
    coordinator = FakeCoordinator()
    app = app_with(database, coordinator, ManualClock(1000), monkeypatch, enabled=True)
    with TestClient(app) as client:
        assert wait_for(client, lambda response: response.status_code == 200).json()["status"] == "ok"
        database.available = False
        response = client.get("/healthz")
        assert response.status_code == 503
        assert response.json()["status"] == "unavailable"


def test_measurement_request_failure_is_its_own_facet_and_clears(monkeypatch):
    coordinator = FakeCoordinator()
    coordinator.media.fail = True
    app = app_with(FakeDatabase(), coordinator, ManualClock(1000), monkeypatch, enabled=True)
    with TestClient(app) as client:
        assert coordinator.first_tick.wait(2)
        # Retention runs after the first tick, on its own (`run_scheduler`): wait for its facet
        # too, or the tick's failure can be read before the retention step has run.
        failed = wait_for(client, lambda response:
                          response.json()["scheduler"]["status"] == "degraded"
                          and "node-retention" in response.json()["scheduler"]["steps"])
        assert failed.status_code == 200
        steps = failed.json()["scheduler"]["steps"]
        assert steps["measurement"]["status"] == "failing"
        assert {name: step["status"] for name, step in steps.items() if name != "measurement"} == {
            "planning": "ok", "runtime": "ok", "settle": "ok", "status": "ok",
            "node-retention": "ok", "problem-retention": "ok", "wall-action-retention": "ok", "daylight-model": "ok"}
        coordinator.media.fail = False
        assert wait_for(client, lambda response: response.json()["status"] == "ok").status_code == 200


def test_scheduler_staleness_uses_monotonic_time_not_utc_steps(monkeypatch):
    clock = ManualClock(1000)
    coordinator = FakeCoordinator()
    coordinator.block_after_first = True
    coordinator.wake_at = 0   # the next tick is due at once: the second one blocks
    app = app_with(FakeDatabase(), coordinator, clock, monkeypatch, enabled=True)
    with TestClient(app) as client:
        try:
            assert coordinator.blocked.wait(3)
            assert client.get("/healthz").status_code == 200
            clock.step_utc(10_000)
            assert client.get("/healthz").status_code == 200
            clock.advance(central_app.SCHEDULER_MAX_AGE + 2)   # past its due tick's allowance
            stale = client.get("/healthz")
            assert stale.status_code == 503
            assert stale.json()["scheduler"]["status"] == "stale"
        finally:
            coordinator.release.set()
    # A client used without its lifespan context observes the stopped app.
    response = TestClient(app).get("/healthz")
    assert response.status_code == 503
    assert response.json()["scheduler"]["status"] == "stopped"


def test_startup_waits_for_first_complete_tick(monkeypatch):
    coordinator = FakeCoordinator()
    coordinator.block_first = True
    app = app_with(FakeDatabase(), coordinator, ManualClock(1000), monkeypatch, enabled=True)
    with TestClient(app) as client:
        try:
            assert coordinator.blocked.wait(2)
            response = client.get("/healthz")
            assert response.status_code == 503
            assert response.json()["scheduler"]["status"] == "starting"
        finally:
            coordinator.release.set()
        assert wait_for(client, lambda response: response.status_code == 200).json()["status"] == "ok"


def test_plan_horizon_and_renewal_come_from_the_environment_over_deployment_defaults(monkeypatch):
    """A deployment plans 300 s ahead renewed every 30 s; the wall demo shortens both."""
    limits = []

    def coordinator(_db, _clock, coordination_limits, **_kwargs):
        limits.append(coordination_limits)
        return FakeCoordinator()

    monkeypatch.setattr(central_app, "Coordinator", coordinator)
    monkeypatch.setattr(central_app, "MediaRepository", lambda *_args, **_kwargs: FakeMedia())
    for environment in ({}, {"PHOTO_WALL_HORIZON_SECONDS": "15", "PHOTO_WALL_RENEWAL_SECONDS": "10"}):
        for name in ("PHOTO_WALL_HORIZON_SECONDS", "PHOTO_WALL_RENEWAL_SECONDS"):
            monkeypatch.delenv(name, raising=False)
        for name, value in environment.items():
            monkeypatch.setenv(name, value)
        central_app.create_app(FakeDatabase(), ManualClock(1000), ADMIN, run_scheduler=False)
    assert [(item.horizon_seconds, item.renewal_seconds) for item in limits] == [(300, 30), (15, 10)]


def test_a_failing_step_never_skips_a_later_one():
    """The scheduler's steps are each their own, and they are exactly the coordinator's three,
    measurement and the retentions: a settle step that fails still lets the measurement requests
    run, and only its facet fails. Mutation probes: run the steps in one try (measurement never
    runs); add a step to the tick (the step list differs)."""
    class SettleFails(FakeCoordinator):
        def advance(self):
            advance = super().advance()
            try:
                raise RuntimeError("private settle failure")
            except RuntimeError as exc:
                failure = StepFailure(step="settle", reason=scheduler_failure(exc))
            return Advance(projection=advance.projection, failures=(failure,))

    coordinator = SettleFails()
    measured = []
    scheduler = Scheduler(coordinator, measured.append, ManualClock(1000), status=lambda: 0,
                          retentions={"node-retention": lambda: 0})
    scheduler.tick()
    scheduler.retain()
    health = scheduler.health()
    assert coordinator.calls == 1 and measured == [()]
    assert {name: step.status for name, step in health.steps.items()} == {
        "runtime": "ok", "planning": "ok", "settle": "failing", "status": "ok", "measurement": "ok",
        "node-retention": "ok"}
    assert "private" not in health.steps["settle"].reason
    assert health.last_tick_monotonic is not None


def test_a_coordinator_that_raises_fails_its_three_steps_and_skips_measurement():
    """`Coordinator.advance` handles its own steps; one that raises past them (it should not)
    fails runtime, planning and settle together, and measurement, which needs the plan, is
    skipped, never left reading ok. Mutation probe: let `_coordinate` re-raise (the tick
    stops) or drop the `_skipped` branch (measurement keeps its last ok)."""
    class Broken:
        def advance(self):
            raise RuntimeError("private coordinator failure")

    clock = ManualClock(1000)
    scheduler = Scheduler(FakeCoordinator(), lambda _requests: 0, clock, status=lambda: 0,
                          retentions={"node-retention": lambda: 0})
    scheduler.tick()
    scheduler.retain()
    scheduler.coordinator = Broken()
    clock.advance(5)
    scheduler.tick()
    health = scheduler.health()
    assert {name: step.status for name, step in health.steps.items()} == {
        "runtime": "failing", "planning": "failing", "settle": "failing", "status": "ok",
        "measurement": "skipped", "node-retention": "ok"}
    assert all("private" not in health.steps[name].reason
               for name in ("runtime", "planning", "settle"))
    assert health.steps["measurement"].last_success == 1000
    assert health.last_tick_monotonic is not None


def test_a_step_failing_tick_after_tick_keeps_its_first_since():
    """A facet's `since` is when its run of failures began, not its latest failure. Mutation
    probe: stamp `since` with the clock on every failure (the second tick moves it)."""
    coordinator = FakeCoordinator()
    coordinator.fail_planning = True
    clock = ManualClock(1000)
    scheduler = Scheduler(coordinator, lambda _requests: 0, clock, status=lambda: 0,
                          retentions={"node-retention": lambda: 0})
    scheduler.tick()
    clock.advance(30)
    scheduler.tick()
    planning = scheduler.health().steps["planning"]
    assert (planning.status, planning.since) == ("failing", 1000)
    assert scheduler.health().steps["measurement"].since == 1000


def test_the_status_step_runs_after_settle_whatever_failed_before_it_with_its_own_facet():
    """Decision 0036: every Frame's status is composed each tick, after the coordinator's steps and
    before measurement, also when planning failed (a Frame's word does not wait for a plan); its
    failure is its own facet, fails no other step and makes the tick try again soon. Mutation
    probes: run status only when planning ran through (`ran` stays ["coordinate"]); run it inside
    the coordinator's try (settle reads failing with it)."""
    ran: list[str] = []

    class Ordered(FakeCoordinator):
        def advance(self):
            ran.append("coordinate")
            return super().advance()

    coordinator = Ordered()
    status = NoStatus()
    clock = ManualClock(1000)

    def record():
        ran.append("status")
        return status.record()

    scheduler = Scheduler(coordinator, lambda _requests: ran.append("measurement"), clock, status=record,
                          retentions={})
    assert scheduler.tick() == 1000 + 60 and ran == ["coordinate", "status", "measurement"]
    coordinator.fail_planning = True
    del ran[:]
    scheduler.tick()
    assert ran == ["coordinate", "status"]
    assert {name: step.status for name, step in scheduler.health().steps.items()} == {
        "runtime": "ok", "planning": "failing", "settle": "ok", "status": "ok", "measurement": "skipped"}
    coordinator.fail_planning, status.fail = False, True
    clock.advance(5)
    assert scheduler.tick() == 1005 + 1
    steps = scheduler.health().steps
    assert {name: step.status for name, step in steps.items()} == {
        "runtime": "ok", "planning": "ok", "settle": "ok", "status": "failing", "measurement": "ok"}
    assert steps["status"].since == 1005 and "private" not in steps["status"].reason
