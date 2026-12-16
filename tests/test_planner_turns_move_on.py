"""A Frame moves on to a new photo each turn while its Scene has photos ready (the bench of
2026-12-13, errata E-LM-F-11 second round: after a Save and apply now the successor Run showed one
photo four turns running, 400 s, on a Scene of 10 photos with shuffle and no repeat).

Through Central's real planning pass over real SQL, at the scheduler's own pace: a pass runs at the
coordinator's `wake_at` (at most `SCHEDULER_IDLE_SECONDS` apart) and when a commit wakes the
scheduler (central/scheduler.py), never more often, and each offered layer that has started is
reported presented, as a Player does. The Run starts with 2 of its Scene's 10 photos prepared; each
photo a pass asks for is made `MADE_AFTER` seconds later, through the store the media worker records
it with, and a pass runs then only if that commit woke the scheduler.

Mutation probes: offer a stand-in however far its slot is (central/planner.py `_settle_slot`) -> a
turn after the copies are made repeats a photo the Run showed; hold a stand-in back however near
its slot is -> a turn of the Run is left without a photo while its copies never come; send no wake from a made copy
(central/infra/asset_records.py `record_produced`) or a measurement
(central/infra/key_content_store.py `record_measured`) -> no wake heard. The picked tier's turns
are held by tests/test_planner_order.py `test_the_picked_tier_takes_turns_least_recently_picked_first`.
"""
from __future__ import annotations

import hashlib
import math
import time

import psycopg
import pytest
from fastapi.testclient import TestClient
from support.frame_media import seed_variant
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from test_coordination import setup_players
from test_registry import ADMIN

from central.app import create_app
from central.coordination import Coordinator
from central.db import ProcessTransactionClock
from central.infra.key_content_store import PgKeyContent
from central.infra.planning_wakes import PLANNING_INPUTS_CHANNEL
from central.infra.player_state_wakes import PLAYER_STATE_CHANNEL
from central.infra.shown_history_store import PgShownHistory
from central.runtime import Contribution, Scene
from central.scheduler import SCHEDULER_IDLE_SECONDS
from central.show_now import frame_targets

pytestmark = pytest.mark.db

MADE_AFTER = 10      # seconds from a pass asking for a copy to the copy being made (the bench's)
TURN = 100
RUN_FOR = 700        # seven turns of a Scene of ten photos: none needs to repeat


def _scene(scene_id: str, source: str, turn: float, revision: int = 1) -> Scene:
    return Scene(scene_id=scene_id, revision=revision, loop=True, cycle_seconds=turn, contributions=(
        Contribution(target="frame:frame-0", kind="media", source_refs=(f"{source}:1",)),))


def _make(registry, photos) -> None:
    for item in photos:
        seed_variant(registry, item.asset_id, hashlib.sha256(item.asset_id.encode()).hexdigest())


def _wall(registry):
    """One Frame; the Default Scene on its own ready Source; Scene "b1" on 10 measured photos of
    which 2 are prepared. Answers the coordinator, b1's photo ids and its unmade photos by id."""
    setup_players(registry, count=1)
    bench = [photo(f"bench-{n}", taken_at=900 - n, width=2160, height=3840) for n in range(4)]
    mine = [photo(f"b1-{n}", taken_at=800 - n, width=2160, height=3840) for n in range(10)]
    seed_pool(registry, "bench:1", bench)
    seed_pool(registry, "b1:1", mine)
    measure_all(registry, [*bench, *mine])
    _make(registry, bench + mine[:2])
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.runtime.command("set_scene", _scene("bench", "bench", 120), by="console")
    coordinator.runtime.command("set_scene", _scene("b1", "b1", 120), by="console")
    coordinator.runtime.command("set_default_scene", "bench", registry.clock.utc(), by="console")
    coordinator.advance()
    return coordinator, {item.asset_id for item in mine}, {item.asset_id: item for item in mine[2:]}


class _Scheduler:
    """The scheduler's pace over one coordinator: `drive` runs passes at `wake_at` and on a wake
    heard on the scheduler's channels, makes each asked-for copy `MADE_AFTER` seconds after it was
    asked, reports each started layer presented, and keeps, for each turn (its start and Run), the
    photo the last pass before it offered."""

    def __init__(self, registry, coordinator, unmade, made_after: float = MADE_AFTER) -> None:
        self.registry, self.coordinator, self.unmade = registry, coordinator, dict(unmade)
        self.made_after = made_after     # math.inf: no copy asked for is ever made
        self.asked: dict[str, float] = {}
        self.woken = 0           # passes a made copy's commit started
        self.turns: dict[tuple[float, str], str] = {}      # (start, run id) -> photo
        self.offered: dict[tuple[float, str], str] = {}    # (start, run id) -> assignment id
        self.wake_at = registry.clock.utc()
        self.listen = psycopg.connect(registry.db.dsn, autocommit=True)
        for channel in (PLAYER_STATE_CHANNEL, PLANNING_INPUTS_CHANNEL):
            self.listen.execute(f"LISTEN {channel}")

    def _woken(self) -> bool:
        return any(True for _ in self.listen.notifies(timeout=0.2, stop_after=1))

    def _presented(self, now: float) -> None:
        with self.registry.db.transaction() as conn:
            for (start, _), assignment_id in self.offered.items():
                if start <= now:
                    PgShownHistory().record_presented_in(conn, assignment_id, start, by="player")

    def pass_(self) -> None:
        now = self.registry.clock.utc()
        self._presented(now)
        advance = self.coordinator.advance()
        assert advance.failures == (), advance.failures
        for need in advance.projection.acquisitions:
            self.asked.setdefault(need.asset_id, now)
        for player in advance.projection.players:
            for layer in player.layers:
                if layer.variant is None:
                    continue
                turn = (layer.start, layer.run_id)
                if layer.start > now or turn not in self.turns:
                    self.turns[turn] = layer.variant.asset_id
                    self.offered[turn] = layer.assignment_id
        self.wake_at = min(advance.wake_at if advance.wake_at is not None else math.inf,
                           now + SCHEDULER_IDLE_SECONDS)
        list(self.listen.notifies(timeout=0.05))        # this pass's own commits

    def drive(self, until: float) -> None:
        while (now := self.registry.clock.utc()) < until:
            made_at = min((at + self.made_after for asset, at in self.asked.items()
                           if asset in self.unmade), default=math.inf)
            step = min(self.wake_at, made_at, until)
            self.registry.clock.advance(max(step - now, 0))
            if step == made_at:
                due = [asset for asset, at in self.asked.items()
                       if asset in self.unmade and at + self.made_after <= step]
                _make(self.registry, [self.unmade.pop(asset) for asset in due])
                if self._woken():
                    self.woken += 1
                    self.pass_()
            if step >= self.wake_at:
                self.pass_()

    def close(self) -> None:
        self.listen.close()


def _turns_of_the_run(scheduler: _Scheduler, started: float, until: float,
                      mine: set[str]) -> list[tuple[float, str]]:
    """The turns before `until` of the Run whose first turn starts at or after `started`, each with
    its photo."""
    run_id = min(turn for turn in scheduler.turns if turn[0] >= started)[1]
    return sorted((start, asset) for (start, run), asset in scheduler.turns.items()
                  if run == run_id and asset in mine and start < until)


def _every_turn_shows(turns: list[tuple[float, str]], started: float, until: float,
                      turn: float) -> None:
    """Rule 4, a Frame always has content: every turn of the Run, from its start to `until`, was
    offered one of its photos."""
    expected = [started + n * turn for n in range(math.ceil((until - started) / turn))]
    assert [start for start, _ in turns] == expected, turns


@pytest.mark.parametrize("save_and_apply_now", [False, True])
def test_a_frame_moves_on_to_a_new_photo_each_turn(registry, save_and_apply_now):
    coordinator, mine, unmade = _wall(registry)
    scheduler = _Scheduler(registry, coordinator, unmade)
    try:
        registry.clock.advance(5)
        started = registry.clock.utc()
        coordinator.runtime.command("activate", "b1", "show-now-1", started, by="console",
                                    frames=frame_targets(("frame-0",)))
        scheduler.pass_()
        if save_and_apply_now:      # the Run that plays from here is the replaced one's successor
            scheduler.drive(started + 5)
            started = registry.clock.utc()
            coordinator.runtime.command("save_scene_and_apply_now", _scene("b1", "b1", TURN, revision=2),
                                        started, by="console")
            scheduler.pass_()
        scheduler.drive(started + RUN_FOR)
    finally:
        scheduler.close()
    turns = _turns_of_the_run(scheduler, started, started + RUN_FOR, mine)
    assert scheduler.woken > 0      # a made copy is planned when it lands, not at the next step
    _every_turn_shows(turns, started, started + RUN_FOR, TURN if save_and_apply_now else 120)
    # No photo stays on the Frame longer than one turn.
    assert all(first[1] != second[1] for first, second in zip(turns, turns[1:])), turns
    # Every turn starting after the first copies are made shows a photo the Run has not shown yet.
    made = min(scheduler.asked.values()) + MADE_AFTER
    seen = [asset for start, asset in turns if start < made]
    for start, asset in turns:
        if start >= made:
            assert asset not in seen, (start, asset, turns)
            seen.append(asset)


def test_a_stand_in_is_offered_once_its_turn_is_near_when_its_photo_never_comes(registry):
    """The copies asked for never arrive (the media worker is down): each turn of the Run is still
    offered, a stand-in from the Scene's two prepared photos, once it starts within the stand-in
    lead, so the Frame is never left without content while it waits. Mutation probe: hold a
    stand-in back however near its slot is (central/planner.py `_settle_slot`) -> the turns after
    the first two are unfilled."""
    coordinator, mine, unmade = _wall(registry)
    scheduler = _Scheduler(registry, coordinator, unmade, made_after=math.inf)
    try:
        registry.clock.advance(5)
        started = registry.clock.utc()
        coordinator.runtime.command("activate", "b1", "show-now-1", started, by="console",
                                    frames=frame_targets(("frame-0",)))
        scheduler.pass_()
        scheduler.drive(started + RUN_FOR)
    finally:
        scheduler.close()
    assert scheduler.unmade, "no copy asked for is made in this test"
    turns = _turns_of_the_run(scheduler, started, started + RUN_FOR, mine)
    _every_turn_shows(turns, started, started + RUN_FOR, 120)
    assert {asset for _, asset in turns} <= mine - set(scheduler.unmade), turns


def test_a_measured_photo_and_a_failed_measurement_wake_the_scheduler(registry):
    """A measurement's commit wakes the scheduler as a made copy's does: a pass may now judge and
    place the photo; so does a failed one, whose slot no longer waits for it. Mutation probes: drop
    the NOTIFY from `record_measured` or from `record_failed` -> nothing heard."""
    measured = photo("measured", taken_at=900, width=2160, height=3840)
    failed = photo("failed", taken_at=901, width=2160, height=3840)
    seed_pool(registry, "album:1", [measured, failed])
    with psycopg.connect(registry.db.dsn, autocommit=True) as listen:
        listen.execute(f"LISTEN {PLANNING_INPUTS_CHANNEL}")
        measure_all(registry, [measured])
        assert any(True for _ in listen.notifies(timeout=2, stop_after=1)), "a measurement"
        list(listen.notifies(timeout=0.2))
        PgKeyContent(registry.db, times=ProcessTransactionClock(registry.clock)).record_failed(
            failed.asset_id, "decode")
        assert any(True for _ in listen.notifies(timeout=2, stop_after=1)), "a failed measurement"


def test_the_apps_scheduler_ticks_when_a_photo_is_measured(registry):
    """Through the app's own scheduler loop (central/app.py, the real LISTEN and rests): a planning
    input's commit starts a tick at once, not at the loop's next rest, a minute away. Mutation
    probe: drop `PLANNING_INPUTS_CHANNEL` from the app's `scheduler_wakes` -> no tick."""
    item = photo("measured", taken_at=900, width=2160, height=3840)
    seed_pool(registry, "album:1", [item])
    app = create_app(registry.db, registry.clock, ADMIN, run_scheduler=True)
    ticked: list[float] = []
    tick = app.state.scheduler.tick

    def counted() -> float:
        answer = tick()
        ticked.append(time.monotonic())
        return answer
    app.state.scheduler.tick = counted

    def until(holds, seconds: float, what: str) -> None:
        deadline = time.monotonic() + seconds
        while not holds():
            assert time.monotonic() < deadline, what
            time.sleep(.02)
    with TestClient(app):
        until(lambda: ticked and time.monotonic() - ticked[-1] >= 2.5, 20, "the loop rests")
        ticks = len(ticked)
        measure_all(registry, [item])
        until(lambda: len(ticked) > ticks, 5, "the measurement's commit starts a tick")
