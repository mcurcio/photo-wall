"""An offer the Player has moved past leaves once it holds nothing of its own (central/coordination.py
`_drop_superseded`). The wall of 2026-12-23: a Show now of 62 s turns over a Default Scene of one-hour
turns kept every renewal's offer until the hour's layer ended, reached `max_offers`, and the Player,
offered nothing more, fell back to the Default Scene's photo while the Show now still ran."""
from __future__ import annotations

import hashlib
import logging

import pytest
from support.frame_media import seed_variant
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from test_coordination import setup_players

from central.coordination import CoordinationLimits, Coordinator
from central.runtime import Contribution, Scene
from contracts.models import Readiness

pytestmark = pytest.mark.db

HOUR, TURN, TICK = 3600, 62, 30


def _over_an_hour_long_turn(registry, limits: CoordinationLimits | None = None) -> tuple[Coordinator, str]:
    """Frame frame-0 showing "under" (the Default Scene, one photo an hour) with "over" (a Show
    now, a photo every 62 s) started on it."""
    player = setup_players(registry, count=1)[0]["player_id"]
    coordinator = Coordinator(registry.db, registry.clock, limits)
    for name, cycle in (("under", HOUR), ("over", TURN)):
        photos = [photo(f"{name}-{index}", taken_at=registry.clock.utc() - index, width=2160, height=3840)
                  for index in range(4)]
        seed_pool(registry, f"{name}:1", photos)
        measure_all(registry, photos)
        for item in photos:
            seed_variant(registry, item.asset_id, hashlib.sha256(item.asset_id.encode()).hexdigest())
        coordinator.runtime.command("set_scene", Scene(
            scene_id=name, loop=True, cycle_seconds=cycle, contributions=(
                Contribution(target="frame:frame-0", kind="media", source_refs=(f"{name}:1",)),)), by="console")
    now = registry.clock.utc()
    coordinator.runtime.command("set_default_scene", "under", now, by="console")
    coordinator.runtime.command("activate", "over", "show-now", now, by="console")
    coordinator.advance()
    return coordinator, player


def _acknowledge(coordinator, player: str, sequence: int):
    """The Player's readiness for the plan it is offered now; that plan."""
    plan = coordinator.delivery(player, 1)["plan"]
    now = coordinator.clock.utc()
    soon = tuple(layer.assignment_id for layer in plan.layers if layer.start <= now + 5 and layer.end > now)
    assert coordinator.readiness(player, Readiness(
        plan_id=plan.plan_id, revision=plan.revision, authority_epoch=1, sequence=sequence, secured=soon,
        prepared=soon, clock_uncertainty=.01, capacity_ok=True, observed_at=now, lost_grants=()))
    return plan


def _stored(registry) -> list[int]:
    with registry.db.transaction() as conn:
        return [row["revision"] for row in conn.execute(
            "SELECT revision FROM plan_offers ORDER BY revision").fetchall()]


def test_short_turns_over_an_hour_long_turn_are_offered_the_whole_hour(registry):
    """Mutation probe: no `_drop_superseded` -> the limit is reached and, 56 minutes in, no 62 s photo."""
    coordinator, player = _over_an_hour_long_turn(registry)
    most = 0
    for tick in range(1, HOUR // TICK):
        registry.clock.advance(TICK)
        coordinator.advance()
        now = registry.clock.utc()
        plan = _acknowledge(coordinator, player, tick)
        assert any(layer.start <= now < layer.end and layer.end - layer.start <= TURN + 5
                   for layer in plan.layers), f"no 62 s photo {tick * TICK} s in"
        most = max(most, len(_stored(registry)))
    assert most < 20


def test_offers_the_player_never_acknowledged_stay_and_reach_the_limit(registry, caplog):
    """Mutation probe: drop whatever the readiness -> the limit is never reached."""
    coordinator, _ = _over_an_hour_long_turn(registry, CoordinationLimits(max_offers=20))
    with caplog.at_level(logging.WARNING, logger="central.coordination"):
        for _ in range(40):
            registry.clock.advance(TICK)
            coordinator.advance()
    assert _stored(registry) == list(range(1, 21))
    assert "offer_backpressure" in caplog.text


def test_a_player_back_from_an_outage_is_offered_a_plan_by_the_next_tick(registry):
    """Its unacknowledged offers reached the limit; it acknowledges the newest. The tick that hears so
    plans before settle drops the others, so it asks for another at once, and that one offers."""
    coordinator, player = _over_an_hour_long_turn(registry, CoordinationLimits(max_offers=20))
    for _ in range(40):
        registry.clock.advance(TICK)
        held = coordinator.advance()
        assert held.wake_at > registry.clock.utc()      # nothing to drop: no tick every second
    _acknowledge(coordinator, player, 1)
    assert coordinator.advance().wake_at <= registry.clock.utc()
    assert _stored(registry) == [20]
    assert coordinator.advance().wake_at > registry.clock.utc()
    assert _stored(registry) == [20, 21]


def test_a_player_left_out_by_a_failure_is_tried_again_at_once_and_only_once(registry, monkeypatch):
    coordinator, _ = _over_an_hour_long_turn(registry)
    offer = coordinator._offer

    def fails(*_args) -> None:
        raise RuntimeError("a lock timed out")
    monkeypatch.setattr(coordinator, "_offer", fails)
    registry.clock.advance(2 * TURN)
    assert coordinator.advance().wake_at <= registry.clock.utc()
    assert coordinator.advance().wake_at > registry.clock.utc()     # it lasts: no plan every second
    monkeypatch.setattr(coordinator, "_offer", offer)
    coordinator.advance()
    assert _stored(registry) == [1, 2]


def test_an_offer_holding_a_layer_no_later_offer_has_stays(registry):
    """The Default Scene's Run is cancelled, so later plans leave its hour-long layer out; an offer still
    holds it, for the Player may hold its bytes. Mutation probe: drop without comparing layers ->
    no stored offer has it."""
    coordinator, player = _over_an_hour_long_turn(registry)
    first = _acknowledge(coordinator, player, 1)
    under = next(layer for layer in first.layers if layer.end - layer.start > TURN + 5)
    coordinator.runtime.command("set_default_scene", None, registry.clock.utc(), by="console")
    coordinator.runtime.command("cancel", under.run_id, registry.clock.utc(), by="console")
    for tick in range(2, 40):
        registry.clock.advance(TICK)
        coordinator.advance()
        latest = _acknowledge(coordinator, player, tick)
    assert under.assignment_id not in {layer.assignment_id for layer in latest.layers}
    with registry.db.transaction() as conn:
        assert conn.execute("SELECT 1 FROM plan_offers WHERE manifest::text LIKE %s",
                            (f"%{under.assignment_id}%",)).fetchone()
