"""Show now over the Default Scene through Central's real planning pass (decision 0036, As built:
slice 3): the bench of 2026-12-12 saw a Show now of a Scene on its own Source take the Frame from
the Default Scene and draw the Default Scene's photos. Every photo the Show now's Run takes is its
own Scene's; the Frames not chosen keep the Default Scene's; at its end the Default Scene comes back."""
from __future__ import annotations

import hashlib
from uuid import uuid4

import pytest
from support.frame_media import seed_variant
from support.measured_photos import measure_all
from support.photo_pools import photo, seed_pool
from test_coordination import setup_players
from test_skip_never_show import BY, now_of

from central.coordination import Coordinator
from central.infra.wall_action_store import PgWallActions
from central.runtime import Contribution, Scene
from central.show_now import frame_targets

pytestmark = pytest.mark.db

CYCLE = 60


def _pool(registry, name: str, count: int) -> set[str]:
    photos = [photo(f"{name}-{index}", taken_at=registry.clock.utc() - index, width=2160, height=3840)
              for index in range(count)]
    seed_pool(registry, f"{name}:1", photos)
    measure_all(registry, photos)
    for item in photos:
        seed_variant(registry, item.asset_id, hashlib.sha256(item.asset_id.encode()).hexdigest())
    return {item.asset_id for item in photos}


@pytest.mark.parametrize("after_carry_on", [None, 5, 45, 200])
def test_show_now_over_the_default_scene_draws_its_own_scenes_photos(registry, after_carry_on):
    """`after_carry_on`: the bench's order, a skip and a pause ended by Carry on that many seconds
    before the Show now (inside the pause's length), or none."""
    setup_players(registry, count=2)
    bench, mine = _pool(registry, "bench", 6), _pool(registry, "now", 2)
    coordinator = Coordinator(registry.db, registry.clock)
    for scene_id in ("bench", "now"):
        coordinator.runtime.command("set_scene", Scene(
            scene_id=scene_id, loop=True, cycle_seconds=CYCLE, contributions=tuple(
                Contribution(target=f"frame:frame-{index}", kind="media", source_refs=(f"{scene_id}:1",))
                for index in range(2))), by="console")
    coordinator.runtime.command("set_default_scene", "bench", registry.clock.utc(), by="console")
    coordinator.advance()
    actions = PgWallActions(registry.db, registry.clock)
    assert now_of(registry, actions, "frame-0").photo.asset_id in bench

    if after_carry_on is not None:
        registry.clock.advance(3)
        actions.skip("frame-0", uuid4(), "skip", by=BY)
        coordinator.advance()
        registry.clock.advance(7)
        pause = actions.pause(("frame-0",), uuid4(), 600, by=BY)
        coordinator.advance()
        registry.clock.advance(48)
        actions.carry_on(pause.pause_id, by=BY)
        coordinator.advance()
        registry.clock.advance(after_carry_on)
        coordinator.advance()
    registry.clock.advance(5)
    started = registry.clock.utc()
    coordinator.runtime.command("activate", "now", "show-now-1", started, by="console",
                                frames=frame_targets(("frame-0",)), ends_at=started + 120)
    coordinator.advance()
    for _ in range(3):          # each turn of the Show now: its own Scene's photo on frame-0 alone
        assert now_of(registry, actions, "frame-0").photo.asset_id in mine
        assert now_of(registry, actions, "frame-1").photo.asset_id in bench
        registry.clock.advance(CYCLE / 2)
        coordinator.advance()
    registry.clock.advance(started + 121 - registry.clock.utc())
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id in bench
