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


def _pool(registry, name: str, count: int, *, ready: bool = True) -> list:
    """A Source `name` whose pool holds `count` photos; `ready`: measured and prepared (else
    newly uploaded, neither)."""
    photos = [photo(f"{name}-{index}", taken_at=registry.clock.utc() - index, width=2160, height=3840)
              for index in range(count)]
    seed_pool(registry, f"{name}:1", photos)
    if ready:
        _make_ready(registry, photos)
    return photos


def _make_ready(registry, photos) -> None:
    measure_all(registry, photos)
    for item in photos:
        seed_variant(registry, item.asset_id, hashlib.sha256(item.asset_id.encode()).hexdigest())


def _ids(photos) -> set[str]:
    return {item.asset_id for item in photos}


def _two_scenes_over_the_default(registry, cycle: float = CYCLE) -> Coordinator:
    """Scenes 'bench' (the Default Scene) and 'now' on two Frames, each on its own Source, of
    `cycle` seconds a turn; planned and offered once."""
    coordinator = Coordinator(registry.db, registry.clock)
    for scene_id in ("bench", "now"):
        coordinator.runtime.command("set_scene", Scene(
            scene_id=scene_id, loop=True, cycle_seconds=cycle, contributions=tuple(
                Contribution(target=f"frame:frame-{index}", kind="media", source_refs=(f"{scene_id}:1",))
                for index in range(2))), by="console")
    coordinator.runtime.command("set_default_scene", "bench", registry.clock.utc(), by="console")
    coordinator.advance()
    return coordinator


def _selected(registry, scene_id: str) -> set[str]:
    with registry.db.read_snapshot() as conn:
        return {row["asset_id"] for row in conn.execute(
            "SELECT asset_id FROM photo_selections WHERE scene_id=%s", (scene_id,)).fetchall()}


@pytest.mark.parametrize("after_carry_on", [None, 5, 45, 200])
def test_show_now_over_the_default_scene_draws_its_own_scenes_photos(registry, after_carry_on):
    """`after_carry_on`: the bench's order, a skip and a pause ended by Carry on that many seconds
    before the Show now (inside the pause's length), or none."""
    setup_players(registry, count=2)
    bench, mine = _ids(_pool(registry, "bench", 6)), _ids(_pool(registry, "now", 2))
    coordinator = _two_scenes_over_the_default(registry)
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
                                frames=frame_targets(("frame-0",)), ends_at=started + 100)
    coordinator.advance()
    for _ in range(3):          # each turn of the Show now: its own Scene's photo on frame-0 alone
        assert now_of(registry, actions, "frame-0").photo.asset_id in mine
        assert now_of(registry, actions, "frame-1").photo.asset_id in bench
        registry.clock.advance(CYCLE / 2)
        coordinator.advance()
    registry.clock.advance(started + 101 - registry.clock.utc())
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id in bench


def test_show_now_ends_at_the_end_it_was_given_not_at_its_turn_s_cut(registry):
    """The bench of 2026-12-12 (errata E-LM-F-11): a Show now of 60 s on a Scene of 120 s turns ran
    120 s while Home's takeover said "until" the 60 s. The end the Run serves is the end it keeps:
    its turn is planned and offered ending at its end, and the Default Scene is back on frame-0 just
    after it. Mutation probe: end the body at the turn's cut (central/runtime.py `_process`,
    `body_done_at = cycle_end`, and `_view` over the whole turn) -> the Show now's photo until 120 s."""
    setup_players(registry, count=2)
    bench, mine = _ids(_pool(registry, "bench", 6)), _ids(_pool(registry, "now", 2))
    coordinator = _two_scenes_over_the_default(registry, cycle=120)
    actions = PgWallActions(registry.db, registry.clock)
    registry.clock.advance(5)
    started = registry.clock.utc()
    coordinator.runtime.command("activate", "now", "show-now-1", started, by="console",
                                frames=frame_targets(("frame-0",)), ends_at=started + 60)
    coordinator.advance()
    run = next(run for run in coordinator.runtime.read().advance(started).runs
               if run.activation_id == "show-now-1")
    assert run.ends_at == started + 60
    showing = now_of(registry, actions, "frame-0").photo
    assert (showing.asset_id in mine, showing.end) == (True, started + 60)
    registry.clock.advance(30)
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id in mine
    registry.clock.advance(31)
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo.asset_id in bench
    ended = next(run for run in coordinator.runtime.read().advance(registry.clock.utc()).runs
                 if run.activation_id == "show-now-1")
    assert ended.ended_at == started + 60


def test_show_now_never_draws_another_scenes_photo_while_its_own_are_unready(registry):
    """The test Pi's bench of 2026-12-12 (errata E-HA-F-5): a Show now of a Scene whose album was
    newly uploaded (photos neither measured nor prepared) took the Frame and drew the Default
    Scene's photos for its whole Run, recorded under its own Scene: step 5's repeat took the
    Frame's previous photo, the Default Scene's, and the first pass offered it as a lock. While its
    own photos are not ready the Run takes none of another Scene's; once they are, it draws them.

    Mutation probe: let `_take_again` (central/wall_plan/assignment.py) take a photo outside the
    slot's pool -> the Run's selections hold Bench photos."""
    setup_players(registry, count=2)
    bench = _ids(_pool(registry, "bench", 6))
    unready = _pool(registry, "now", 2, ready=False)
    mine = _ids(unready)
    coordinator = _two_scenes_over_the_default(registry)
    actions = PgWallActions(registry.db, registry.clock)
    assert now_of(registry, actions, "frame-0").photo.asset_id in bench

    registry.clock.advance(5)
    started = registry.clock.utc()
    coordinator.runtime.command("activate", "now", "show-now-1", started, by="console",
                                frames=frame_targets(("frame-0",)), ends_at=started + 120)
    coordinator.advance()
    assert _selected(registry, "now") <= mine
    assert now_of(registry, actions, "frame-1").photo.asset_id in bench

    _make_ready(registry, unready)
    registry.clock.advance(1)
    coordinator.advance()
    assert _selected(registry, "now") <= mine
    registry.clock.advance(CYCLE / 2)
    coordinator.advance()
    assert _selected(registry, "now") <= mine
    assert now_of(registry, actions, "frame-0").photo.asset_id in mine
