"""The wall actions through the real Planner (decision 0036, As built: slice 3): a layer Central
offered never changes under its id; a Skip, a pause or a listing withdraws it and what replaces it
carries `central/wall_actions/policy.py` `successor_id`, the same at every pass."""

from __future__ import annotations

from uuid import UUID

from support.frame_outputs import frame_outputs_of
from support.position import LIGHTING
from test_planner_wall_assignment import (
    POOL,
    PROFILES,
    UNCERTAINTY,
    FrameSetup,
    layers,
    photo,
    scene,
)

from central.catalog import SourcePool
from central.planner import Projection, assignment_id, project
from central.runtime import Contribution, Scene
from central.wall_actions.model import HeldLayer, NeverListed, Pause, Skip, WallActions
from central.wall_actions.policy import successor_id
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.order import PhotoShowing, PoolLines, WallHistory
from contracts.models import Layer, OutputBinding

FRAMES = {"a": FrameSetup("wide"), "b": FrameSetup("wide")}
PHOTOS = [photo(f"p{index}", "wide", captured=index) for index in range(8)]
SKIP_ID = UUID("00000000-0000-4000-8000-000000000001")
PAUSE_ID = UUID("00000000-0000-4000-8000-000000000002")
BY = "person:op_abcdefghijklmnop"
ENTRY_ID = UUID("00000000-0000-4000-8000-000000000003")


def plan(instance, frames, photos, *, now: float = 0, locks=(), history: WallHistory = WallHistory(),
         actions: WallActions = WallActions(), authored=()) -> Projection:
    """`test_planner_wall_assignment.plan` with the wall actions in force."""
    return project(
        instance, now,
        bindings_by_player={"player": tuple(OutputBinding(
            output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
            for frame in frames)},
        lines=PoolLines({POOL: SourcePool(source_ref=POOL, ready=True, candidates=tuple(photos))}),
        authored_candidates={candidate.asset_id: candidate for candidate in authored},
        locked_assignments={layer.assignment_id: layer for layer in locks},
        history=history, horizon_seconds=300, plan_seconds=3600, max_clock_uncertainty=UNCERTAINTY,
        settings=FitSettings(), actions=actions,
        frame_outputs=frame_outputs_of({frame: (PROFILES[setup.shape].width_px, PROFILES[setup.shape].height_px)
                                        for frame, setup in frames.items()}, inches=24))


def history_of(projection: Projection) -> WallHistory:
    """What coordination records for an offered projection: each new layer's photo."""
    by_id = {layer.assignment_id: layer for layer in layers(projection)}
    return WallHistory(selected=tuple(
        PhotoShowing(assignment_id=s.assignment_id, asset_id=s.asset_id, frame_id=by_id[s.assignment_id].frame_id,
                     scene_id=s.scene_id, pass_number=s.pass_number, start=by_id[s.assignment_id].start,
                     end=by_id[s.assignment_id].end, fade_in=0, after_end="leave_as_is")
        for s in projection.selections if s.asset_id is not None and s.scene_id is not None))


def on(projection: Projection, frame: str, at: float) -> Layer:
    return next(layer for layer in layers(projection)
                if layer.frame_id == frame and layer.start <= at < layer.end)


def photo_of(projection: Projection, history: WallHistory, layer: Layer) -> str:
    found = {s.assignment_id: s.asset_id for s in history.selected}
    found.update({p.assignment_id: p.asset_id for p in projection.plan if p.asset_id})
    return found[layer.assignment_id]


def skip(projection: Projection, history: WallHistory, at: float, **extra) -> Skip:
    shown = on(projection, "a", at)
    return Skip(skip_id=SKIP_ID, frame_id="a", kind=extra.pop("kind", "skip"), at=at,
                skipped=shown.assignment_id, avoid=photo_of(projection, history, shown), by=BY,
                **extra)


def merged(first: WallHistory, second: WallHistory) -> WallHistory:
    return WallHistory(selected=first.selected + second.selected)


def test_successor_id_is_new_and_stable():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    action = skip(first, history, 10)
    actions = WallActions(skips=(action,))
    second = plan(instance, FRAMES, PHOTOS, now=10, locks=layers(first), history=history, actions=actions)
    expected = successor_id(action.skipped, str(SKIP_ID))
    successor = on(second, "a", 10)
    assert successor.assignment_id == expected
    assert expected != action.skipped
    assert expected not in {assignment_id(i) for v in instance.timeline(0, 4000).views for i in v.contributions}
    assert (successor.start, successor.end) == (10, 60)
    assert not successor.awaits_grant
    assert action.skipped not in {layer.assignment_id for layer in layers(second)}
    # The next pass, the successor offered: the same id and the same content.
    history = merged(history, history_of(second))
    third = plan(instance, FRAMES, PHOTOS, now=11, locks=layers(first) + layers(second), history=history,
                 actions=actions)
    assert on(third, "a", 11) == successor
    assert "lock_outside_projection" not in {d.code for d in third.diagnostics}


def test_skip_avoids_its_photo_and_holds_it_off_other_frames():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    action = skip(first, history, 10)
    second = plan(instance, FRAMES, PHOTOS, now=10, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)))
    successor = on(second, "a", 10)
    assert photo_of(second, history, successor) != action.avoid
    for entry in second.plan:
        if entry.asset_id == action.avoid and entry.frame_id == "b":
            assert entry.start >= successor.end, entry


def test_a_skip_never_takes_its_photo_back_even_when_it_is_the_only_one():
    """One Frame, one photo: the line offers the skipped photo again; its successor leaves the turn
    unfilled rather than show it (a skip is never answered by the photo it skipped)."""
    alone, only = {"a": FrameSetup("wide")}, PHOTOS[:1]
    instance = scene(alone, cycle=60)
    first = plan(instance, alone, only)
    history = history_of(first)
    action = skip(first, history, 10)
    second = plan(instance, alone, only, now=10, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)))
    assert [entry for entry in second.plan if entry.asset_id == action.avoid and entry.start < 60] == []
    assert action.skipped not in {layer.assignment_id for layer in layers(second)}


def test_a_cut_with_less_than_half_a_turn_left_takes_the_next_turn_too():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    action = skip(first, history, 40)
    second = plan(instance, FRAMES, PHOTOS, now=40, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)))
    successor = on(second, "a", 40)
    assert (successor.start, successor.end) == (40, 120)
    assert not [layer for layer in layers(second) if layer.frame_id == "a" and layer.start == 60]


def test_previous_prefers_its_photo_when_free():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    shown = on(first, "a", 70)
    earlier = photo_of(first, history, on(first, "a", 10))
    action = Skip(skip_id=SKIP_ID, frame_id="a", kind="previous", at=70, skipped=shown.assignment_id,
                  avoid=photo_of(first, history, shown), prefer=earlier, by=BY)
    second = plan(instance, FRAMES, PHOTOS, now=70, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)))
    assert photo_of(second, history, on(second, "a", 70)) == earlier


def test_pause_holds_the_layer_under_its_successor_until_its_end():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    shown = on(first, "a", 10)
    asset = photo_of(first, history, shown)
    pause = Pause(pause_id=PAUSE_ID, frame_ids=("a",), started_at=10, ends_at=200, by=BY,
                  held=(HeldLayer(frame_id="a", asset_id=asset, layer=shown),))
    second = plan(instance, FRAMES, PHOTOS, now=10, locks=layers(first), history=history,
                  actions=WallActions(pauses=(pause,)))
    held = on(second, "a", 100)
    assert held.assignment_id == successor_id(shown.assignment_id, str(PAUSE_ID))
    assert (held.start, held.end, held.variant, held.crop) == (10, 200, shown.variant, shown.crop)
    # Nothing beneath it; the turn the pause ends in is cut from its end.
    assert [layer.start for layer in layers(second) if layer.frame_id == "a"][:2] == [10, 200]
    assert on(second, "a", 200).assignment_id != held.assignment_id
    # Frame b plays on; Carry on at 50 ends the hold: what follows takes the Frame from then.
    carried = pause.model_copy(update={"ended_at": 50})
    third = plan(instance, FRAMES, PHOTOS, now=50, locks=layers(first) + layers(second), history=history,
                 actions=WallActions(pauses=(carried,)))
    after = on(third, "a", 50)
    assert after.start == 50 and after.assignment_id != held.assignment_id
    assert held.assignment_id not in {layer.assignment_id for layer in layers(third)}


def test_show_now_ends_a_pause():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    shown = on(first, "a", 10)
    pause = Pause(pause_id=PAUSE_ID, frame_ids=("a",), started_at=10, ends_at=500, by=BY,
                  held=(HeldLayer(frame_id="a", asset_id=photo_of(first, history, shown), layer=shown),))
    held_id = successor_id(shown.assignment_id, str(PAUSE_ID))
    instance.set_scene(Scene(scene_id="other", cycle_seconds=60, loop=True, contributions=(
        Contribution(target="frame:a", source_refs=(POOL,)),)))
    instance.activate("other", "show-now-later", 30, priority=1)
    second = plan(instance, FRAMES, PHOTOS, now=31, locks=layers(first), history=history,
                  actions=WallActions(pauses=(pause,)))
    assert held_id not in {layer.assignment_id for layer in layers(second)}


def test_never_show_withdraws_an_unstarted_lock_and_never_places_the_photo():
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    later = on(first, "a", 70)
    listed = photo_of(first, history, later)
    actions = WallActions(never={listed: NeverListed(entry_id=ENTRY_ID, listed_at=5)})
    second = plan(instance, FRAMES, PHOTOS, now=5, locks=layers(first), history=history, actions=actions)
    assert later.assignment_id not in {layer.assignment_id for layer in layers(second)}
    replaced = on(second, "a", 70)
    assert replaced.assignment_id == successor_id(later.assignment_id, str(ENTRY_ID))
    assert listed not in {entry.asset_id for entry in second.plan if entry.start >= 60}
