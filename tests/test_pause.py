"""Pause ("Freeze the photo", decision 0036 Q4, As built: slice 3) through Central: each Frame holds
its photo, under a successor id with the same content, until the pause's end, Carry on, or a Show
now started on it after the pause; Power still wins; retention drops what ended over a day ago.

Mutation probes (each undone by reversing the edit): ignore `ended_at` in `pause_until` -> Carry on
holds on; pass `()` as `show_now_starts` -> the Show now leaves the pause in force; skip the judgement
of each Frame -> a paused Frame is paused again; move the retention's cut a day ahead instead of back ->
today's actions go too; leave the step out of create_app's retentions -> the scheduler's pass keeps
the old rows.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
from support.node_statements import black_port, frame_report, frames_say, port_says
from test_frame_status_store import SERIAL, _frame, _playing_wall, _status
from test_skip_never_show import BY, CYCLE, now_of, wall

from central.app import create_app
from central.db import DatabaseTransactionClock
from central.frame_status.model import OverrideKind, StatusWord
from central.infra.power_store import PgPower
from central.infra.wall_action_store import ACTIONS_KEPT_SECONDS, PgWallActions, WallActionRetention
from central.runtime import Contribution, Scene
from central.wall_actions.policy import successor_id
from central.wall_actions.ports import WallActionRefused
from contracts.layers import PortReason

pytestmark = pytest.mark.db


def test_pause_holds_until_carry_on(registry):
    coordinator, actions, _ = wall(registry)
    shown = now_of(registry, actions, "frame-0").photo
    view = actions.pause(("frame-0",), uuid4(), 3600, by=BY)
    assert (view.frame_ids, view.by, view.until) == (("frame-0",), BY, view.started_at + 3600)
    assert actions.pause(("frame-0",), view.pause_id, 3600, by=BY).duplicate
    coordinator.advance()
    held = now_of(registry, actions, "frame-0")
    assert held.photo.assignment_id == successor_id(shown.assignment_id, str(view.pause_id))
    assert (held.photo.asset_id, held.photo.end) == (shown.asset_id, view.until)
    assert held.pause is not None and held.pause.pause_id == view.pause_id
    registry.clock.advance(3 * CYCLE)          # past every turn the Scene planned beneath it
    coordinator.advance()
    assert now_of(registry, actions, "frame-0").photo == held.photo
    assert now_of(registry, actions, "frame-1").photo.asset_id != shown.asset_id
    carried = actions.carry_on(view.pause_id, by=BY)
    assert carried.until == registry.clock.utc()
    with pytest.raises(WallActionRefused) as refused:
        actions.carry_on(view.pause_id, by=BY)
    assert refused.value.code == "not_paused"
    coordinator.advance()
    after = now_of(registry, actions, "frame-0")
    assert after.pause is None and after.photo.assignment_id != held.photo.assignment_id
    assert after.photo.start == registry.clock.utc()


def test_show_now_ends_a_pause(registry):
    coordinator, actions, _ = wall(registry)
    view = actions.pause(("frame-0",), uuid4(), 3600, by=BY)
    coordinator.advance()
    held = now_of(registry, actions, "frame-0").photo
    registry.clock.advance(10)
    coordinator.runtime.command("set_scene", Scene(scene_id="now", loop=True, cycle_seconds=CYCLE, contributions=(
        Contribution(target="frame:frame-0", kind="media", source_refs=("library:1",)),)), by="console")
    coordinator.runtime.command("activate", "now", "show-now-1", registry.clock.utc(), by="console", priority=1)
    coordinator.advance()
    after = now_of(registry, actions, "frame-0")
    assert after.pause is None and after.photo.assignment_id != held.assignment_id
    with registry.db.read_snapshot() as conn:
        assert actions.pauses_in(conn, registry.clock.utc()) == ()
    with pytest.raises(WallActionRefused):
        actions.carry_on(view.pause_id, by=BY)


def test_pause_of_a_paused_frame_is_refused_for_all(registry):
    _, actions, _ = wall(registry)
    actions.pause(("frame-1",), uuid4(), 600, by=BY)
    with pytest.raises(WallActionRefused) as refused:
        actions.pause(("frame-0", "frame-1"), uuid4(), 600, by=BY)
    assert (refused.value.code, refused.value.frame_id) == ("paused", "frame-1")
    with pytest.raises(WallActionRefused) as refused:
        actions.skip("frame-1", uuid4(), "skip", by=BY)
    assert refused.value.code == "paused"
    with registry.db.read_snapshot() as conn:
        rows = conn.execute("SELECT frame_ids FROM frame_pauses").fetchall()
        assert [row["frame_ids"] for row in rows] == [["frame-1"]]
        assert "frame-0" not in {frame for pause in actions.pauses_in(conn, registry.clock.utc())
                                 for frame in pause.frame_ids}
    with pytest.raises(WallActionRefused) as refused:
        actions.pause(("frame-0",), uuid4(), 30, by=BY)
    assert refused.value.code == "pause_length"


def test_paused_frame_reads_showing_and_resting_under_night_off(registry):
    _playing_wall(registry)
    from support.frame_media import seed_variant
    from support.measured_photos import measure_all
    from support.photo_pools import photo, seed_pool

    from central.coordination import Coordinator
    pool = [photo(f"p{index}", taken_at=registry.clock.utc() - index, width=3840, height=2160) for index in range(3)]
    seed_pool(registry, "library:1", pool)
    measure_all(registry, pool)
    for index, item in enumerate(pool):
        seed_variant(registry, item.asset_id, f"{index:064x}")
    Coordinator(registry.db, registry.clock).advance()
    actions = PgWallActions(registry.db, registry.clock)
    view = actions.pause(("hall",), uuid4(), 3600, by=BY)
    frames_say(registry, SERIAL, frame_report("hall"))
    home = _status(registry).home()
    assert _frame(home, "hall").word is StatusWord.SHOWING
    (pause,) = [each for each in home.overrides if each.kind is OverrideKind.PAUSE]
    assert (pause.id, pause.frame_ids, pause.by, pause.until) == (str(view.pause_id), ("hall",), BY, view.until)
    PgPower(registry.db, times=DatabaseTransactionClock()).all_off(uuid4(), by="console")
    port_says(registry, SERIAL, black_port(why_nothing=PortReason.OFF_ON_PURPOSE, picture_due_since=None,
                                           nothing_since=None))      # its screen went off as asked
    home = _status(registry).home()
    assert _frame(home, "hall").word is StatusWord.RESTING
    assert [each.kind for each in home.overrides][:2] == [OverrideKind.POWER_HOLD, OverrideKind.PAUSE]
    place = next(place for wall_view in home.walls for place in wall_view.frames if place.frame_id == "hall")
    assert place.can == ("carry-on",)
    assert place.photo is not None and place.photo.asset_id in {item.asset_id for item in pool}
    assert place.photo.assignment_id.startswith("assignment-") and not place.photo.presented


def test_retention_drops_ended_actions(registry):
    coordinator, actions, _ = wall(registry)
    old_skip = actions.skip("frame-0", uuid4(), "skip", by=BY)
    old_pause = actions.pause(("frame-1",), uuid4(), 60, by=BY)
    registry.clock.advance(ACTIONS_KEPT_SECONDS + 120)
    coordinator.advance()
    new_skip = actions.skip("frame-0", uuid4(), "skip", by=BY)
    new_pause = actions.pause(("frame-1",), uuid4(), 60, by=BY)
    pruned = WallActionRetention(registry.db.transaction, registry.clock, batch_rows=1).prune()
    assert pruned == {"frame_skips": 1, "frame_pauses": 1}
    with registry.db.read_snapshot() as conn:
        assert [row["skip_id"] for row in conn.execute("SELECT skip_id FROM frame_skips").fetchall()] == [
            new_skip.skip_id]
        assert [row["pause_id"] for row in conn.execute("SELECT pause_id FROM frame_pauses").fetchall()] == [
            new_pause.pause_id]
    assert old_skip.skip_id != new_skip.skip_id and old_pause.pause_id != new_pause.pause_id


def test_the_schedulers_retention_pass_runs_it(registry):
    """Central's scheduler runs the wall actions' retention as its own step (`wall-action-retention`,
    every RETENTION_EVERY, off the tick): a skip and a pause that ended over a day ago are gone after
    its pass, today's stay."""
    coordinator, actions, _ = wall(registry)
    old_skip = actions.skip("frame-0", uuid4(), "skip", by=BY)
    actions.pause(("frame-1",), uuid4(), 60, by=BY)
    registry.clock.advance(ACTIONS_KEPT_SECONDS + 120)
    coordinator.advance()
    new_skip = actions.skip("frame-0", uuid4(), "skip", by=BY)
    scheduler = create_app(registry.db, registry.clock, "test-operator-" + "x" * 40,
                           run_scheduler=False).state.scheduler
    step = scheduler.retentions["wall-action-retention"]
    step.__self__.batch_rows = 1           # whole batches (batched_retention.py): one row is one batch here
    scheduler.retain()
    assert scheduler.health().steps["wall-action-retention"].status == "ok"
    with registry.db.read_snapshot() as conn:
        assert [row["skip_id"] for row in conn.execute("SELECT skip_id FROM frame_skips").fetchall()] == [
            new_skip.skip_id]
        assert conn.execute("SELECT count(*) AS n FROM frame_pauses").fetchone()["n"] == 0
    assert old_skip.skip_id != new_skip.skip_id


def test_never_show_of_a_paused_photo_ends_its_pause_and_skips_it(registry):
    """A photo a pause holds, put on the Never show list: the pause ends and the photo is skipped on
    that Frame (decision 0036: the listing takes it off the wall now).
    Mutation probe: leave the pause in `_off_the_wall` -> the Frame stays paused and is not skipped."""
    coordinator, actions, _ = wall(registry)
    view = actions.pause(("frame-0",), uuid4(), 3600, by=BY)
    coordinator.advance()
    held = now_of(registry, actions, "frame-0")
    assert held.pause is not None
    added = actions.never_show(held.photo.asset_id, uuid4(), by=BY)
    assert "frame-0" in added.skipped_on
    with pytest.raises(WallActionRefused) as refused:
        actions.carry_on(view.pause_id, by=BY)
    assert refused.value.code == "not_paused"
    coordinator.advance()
    after = now_of(registry, actions, "frame-0")
    assert after.pause is None and after.photo.asset_id != held.photo.asset_id


def test_a_double_tap_answered_after_the_frame_paused_is_the_first_skip(registry):
    """The second press of a double tap reaches Central once the Frame is paused: it is the first skip
    again (`duplicate`), never a refusal.
    Mutation probe: answer the refusal without `_repeat_of` -> refused `paused`."""
    _, actions, _ = wall(registry)
    request = uuid4()
    first = actions.skip("frame-0", request, "skip", by=BY)
    actions.pause(("frame-0",), uuid4(), 3600, by=BY)
    again = actions.skip("frame-0", request, "skip", by=BY)
    assert (again.skip_id, again.skipped, again.duplicate) == (first.skip_id, first.skipped, True)
