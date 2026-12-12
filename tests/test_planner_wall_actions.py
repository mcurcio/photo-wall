"""The wall actions through the real Planner (decision 0036, As built: slice 3): a layer Central
offered never changes under its id; a Skip, a pause or a listing withdraws it and what replaces it
carries `central/wall_actions/policy.py` `successor_id`, the same at every pass."""

from __future__ import annotations

from uuid import UUID

from support.frame_outputs import frame_outputs_of
from support.house_time import UTC_HOUSE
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
from central.runtime import Contribution, Runtime, Scene
from central.show_now import frame_targets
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
         actions: WallActions = WallActions(), authored=(), lines=None) -> Projection:
    """`test_planner_wall_assignment.plan` with the wall actions in force."""
    return project(
        instance, now,
        bindings_by_player={"player": tuple(OutputBinding(
            output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
            for frame in frames)},
        lines=lines or PoolLines({POOL: SourcePool(source_ref=POOL, ready=True, candidates=tuple(photos))}),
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


def _two_scene_wall(frames: dict[str, FrameSetup]) -> Runtime:
    """The bench's wall: the Default Scene "bench" on its own Source on every Frame, and a Scene
    "now" on another Source started with Show now on Frame a alone (priority 0, over the Default)."""
    instance = Runtime(house=UTC_HOUSE)
    for scene_id, source in (("bench", "pool:bench"), ("now", "pool:now")):
        instance.set_scene(Scene(
            scene_id=scene_id, cycle_seconds=60, loop=True,
            contributions=tuple(Contribution(target=f"frame:{frame}", source_refs=(source,))
                                for frame in frames)))
    instance.set_default_scene("bench", 0)
    instance.activate("now", "show-now", 30, frames=frame_targets(("a",)), ends_at=150)
    return instance


def _two_pools(bench, mine) -> PoolLines:
    return PoolLines({"pool:bench": SourcePool(source_ref="pool:bench", ready=True, candidates=tuple(bench)),
                      "pool:now": SourcePool(source_ref="pool:now", ready=True, candidates=tuple(mine))})


def _project_two_scenes(instance: Runtime, now: float, lines, *, locks=(),
                        history: WallHistory = WallHistory(), actions: WallActions = WallActions(),
                        authored=()) -> Projection:
    return project(
        instance, now,
        bindings_by_player={"player": tuple(OutputBinding(
            output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
            for frame in FRAMES)},
        lines=lines, authored_candidates={candidate.asset_id: candidate for candidate in authored},
        locked_assignments={layer.assignment_id: layer for layer in locks}, history=history,
        horizon_seconds=300, plan_seconds=3600, max_clock_uncertainty=UNCERTAINTY, settings=FitSettings(),
        actions=actions,
        frame_outputs=frame_outputs_of({frame: (PROFILES[setup.shape].width_px, PROFILES[setup.shape].height_px)
                                        for frame, setup in FRAMES.items()}, inches=24))


def _scene_photos(projection: Projection, scene_id: str) -> set[str]:
    """The photos `scene_id`'s layers and selections name."""
    photo_of = {p.assignment_id: p.asset_id for p in projection.plan if p.asset_id}
    return ({s.asset_id for s in projection.selections if s.scene_id == scene_id and s.asset_id}
            | {photo_of[s.assignment_id] for s in projection.selections
               if s.scene_id == scene_id and s.assignment_id in photo_of})


def test_show_now_never_takes_another_scenes_photo_while_its_own_are_unready():
    """The test Pi's bench of 2026-12-12 (errata E-HA-F-5): a Show now of a Scene whose photos are
    neither measured nor prepared yet took the Frame's previous photo, the Default Scene's, into
    every one of its slots (step 5's repeat), and the first pass offered them as locks. Its slots
    take none of another Scene's photos: they wait unfilled, the Default Scene shows beneath, and
    its own photos are asked to be measured. Mutation probe: let `_take_again`
    (central/wall_plan/assignment.py) take a photo outside the slot's pool -> "now" names Bench
    photos."""
    bench = [photo(f"bench-{index}", "wide", captured=index) for index in range(6)]
    mine = [photo(f"now-{index}", "wide", captured=index, is_measured=False, prepared=False)
            for index in range(2)]
    projection = _project_two_scenes(_two_scene_wall(FRAMES), 30, _two_pools(bench, mine))
    assert _scene_photos(projection, "now") <= {each.asset_id for each in mine}
    assert {"now-0", "now-1"} <= {m.asset_id for m in projection.measurements}
    scene_of = {s.assignment_id: s.scene_id for s in projection.selections}
    beneath = max((layer for layer in layers(projection) if layer.frame_id == "a" and layer.start <= 31 < layer.end),
                  key=lambda layer: layer.priority)
    assert scene_of[beneath.assignment_id] == "bench"


def test_previous_never_takes_another_scenes_photo():
    """Previous on a Frame the Show now took names the photo before it, the Default Scene's: the
    Show now's slot takes the line's next of its own instead. Mutation probe: drop the pool check
    in `_take_again` -> Frame a shows the Bench photo."""
    bench = [photo(f"bench-{index}", "wide", captured=index) for index in range(6)]
    mine = [photo(f"now-{index}", "wide", captured=index) for index in range(3)]
    instance, lines = _two_scene_wall(FRAMES), _two_pools(bench, mine)
    first = _project_two_scenes(instance, 30, lines)
    history = history_of(first)
    shown = max((layer for layer in layers(first) if layer.frame_id == "a" and layer.start <= 40 < layer.end),
                key=lambda layer: layer.priority)
    action = Skip(skip_id=SKIP_ID, frame_id="a", kind="previous", at=40, skipped=shown.assignment_id,
                  avoid=photo_of(first, history, shown), prefer="bench-0", by=BY)
    second = _project_two_scenes(instance, 40, lines, locks=layers(first), history=history,
                                 actions=WallActions(skips=(action,)), authored=[bench[0]])
    top = max((layer for layer in layers(second) if layer.frame_id == "a" and layer.start <= 40 < layer.end),
              key=lambda layer: layer.priority)
    assert photo_of(second, history, top) in {each.asset_id for each in mine}


class _Unread(PoolLines):
    """A line read that never returns `unread`, as a large pool's top leaves out a photo already
    shown in this pass; the pool still holds it."""

    def __init__(self, pools, unread: str) -> None:
        super().__init__(pools)
        self.unread = unread

    def line(self, query):
        answer = super().line(query)
        return answer.model_copy(update={"members": tuple(
            member for member in answer.members if member.candidate.asset_id != self.unread)})


def test_previous_takes_its_photo_when_the_line_read_left_it_out():
    """Previous's photo is hydrated apart (coordination's authored read), and a line read of a large
    pool may not return it: its pool holds it, so the Frame shows it (`SceneLines.holding`).
    Mutation probe: skip `_preferred_held` -> the line's next."""
    instance = scene(FRAMES, cycle=60)
    first = plan(instance, FRAMES, PHOTOS)
    history = history_of(first)
    shown = on(first, "a", 70)
    earlier = photo_of(first, history, on(first, "a", 10))
    action = Skip(skip_id=SKIP_ID, frame_id="a", kind="previous", at=70, skipped=shown.assignment_id,
                  avoid=photo_of(first, history, shown), prefer=earlier, by=BY)
    lines = _Unread({POOL: SourcePool(source_ref=POOL, ready=True, candidates=tuple(PHOTOS))}, earlier)
    second = plan(instance, FRAMES, PHOTOS, now=70, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)), lines=lines,
                  authored=[next(each for each in PHOTOS if each.asset_id == earlier)])
    assert photo_of(second, history, on(second, "a", 70)) == earlier


def test_show_now_over_the_default_scene_takes_its_own_scenes_photos():
    """Bench, 2026-12-12: a Show now of a Scene on its own Source over the Frame the Default Scene
    plays on drew the Default Scene's photos. Every photo the Show now's layers take is its own
    Scene's, the Default Scene's go on on the Frames not chosen, and after its end the Default
    Scene's come back."""
    bench = [photo(f"bench-{index}", "wide", captured=index) for index in range(6)]
    mine = [photo(f"now-{index}", "wide", captured=index) for index in range(2)]
    projection = _project_two_scenes(_two_scene_wall(FRAMES), 30, _two_pools(bench, mine))
    scene_of = {s.assignment_id: s.scene_id for s in projection.selections}
    photo_of = {p.assignment_id: p.asset_id for p in projection.plan if p.asset_id}
    taken: dict[str, set[str]] = {}
    for layer in layers(projection):
        if layer.assignment_id in photo_of:
            taken.setdefault(scene_of[layer.assignment_id], set()).add(photo_of[layer.assignment_id])
    assert taken["now"] and taken["now"] <= {each.asset_id for each in mine}, taken
    assert taken["bench"] <= {each.asset_id for each in bench}, taken
    for at in (31, 91, 149):     # the Show now's layer is on top of Frame a until its end, then the Default's
        top = max((layer for layer in layers(projection) if layer.frame_id == "a" and layer.start <= at < layer.end),
                  key=lambda layer: layer.priority)
        assert scene_of[top.assignment_id] == "now" and photo_of[top.assignment_id] in {each.asset_id for each in mine}
    assert all(scene_of[layer.assignment_id] == "bench" for layer in layers(projection) if layer.frame_id == "b")


def test_a_show_now_soon_after_carry_on_is_not_cut_with_the_paused_turn():
    """A pause ended by Carry on cuts the turn it ended in, which may reach past its Run's next
    turn; a Show now started inside that reach is another Run's and shows from its start.
    Mutation probe: set aside every Run's showings up to the cut's end -> the Show now's layers are
    gone and the Default Scene's photo stays on Frame a."""
    bench = [photo(f"bench-{index}", "wide", captured=index) for index in range(6)]
    mine = [photo(f"now-{index}", "wide", captured=index) for index in range(2)]
    pools = PoolLines({"pool:bench": SourcePool(source_ref="pool:bench", ready=True, candidates=tuple(bench)),
                       "pool:now": SourcePool(source_ref="pool:now", ready=True, candidates=tuple(mine))})
    instance = Runtime(house=UTC_HOUSE)
    for scene_id, source in (("bench", "pool:bench"), ("now", "pool:now")):
        instance.set_scene(Scene(scene_id=scene_id, cycle_seconds=60, loop=True, contributions=tuple(
            Contribution(target=f"frame:{frame}", source_refs=(source,)) for frame in FRAMES)))
    instance.set_default_scene("bench", 0)

    def planned(now, **extra):
        return project(
            instance, now,
            bindings_by_player={"player": tuple(OutputBinding(
                output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
                for frame in FRAMES)},
            lines=pools, authored_candidates={}, horizon_seconds=300, plan_seconds=3600,
            max_clock_uncertainty=UNCERTAINTY, settings=FitSettings(),
            frame_outputs=frame_outputs_of({frame: (PROFILES[setup.shape].width_px, PROFILES[setup.shape].height_px)
                                            for frame, setup in FRAMES.items()}, inches=24),
            **{"locked_assignments": {}, "history": WallHistory(), "actions": WallActions(), **extra})

    first = planned(0)
    history = history_of(first)
    shown = on(first, "a", 10)
    carried = Pause(pause_id=PAUSE_ID, frame_ids=("a",), started_at=10, ends_at=610, ended_at=50, by=BY,
                    held=(HeldLayer(frame_id="a", asset_id=photo_of(first, history, shown), layer=shown),))
    instance.activate("now", "show-now", 55, frames=frame_targets(("a",)), ends_at=175)
    second = planned(55, locked_assignments={layer.assignment_id: layer for layer in layers(first)},
                     history=history, actions=WallActions(pauses=(carried,)))
    scene_of = {s.assignment_id: s.scene_id for s in second.selections}
    for at in (56, 116, 174):
        top = max((layer for layer in layers(second) if layer.frame_id == "a" and layer.start <= at < layer.end),
                  key=lambda layer: layer.priority)
        assert scene_of.get(top.assignment_id) == "now", at


# --- A skipped photo is held off its Frame's next turn too (the live map's bench, slice K) -------

ALONE = {"a": FrameSetup("wide")}
FOUR = [photo(f"x{index}", "wide", captured=index) for index in range(1, 5)]
FIRST_SKIP = UUID("00000000-0000-4000-8000-0000000000a1")
SECOND_SKIP = UUID("00000000-0000-4000-8000-0000000000a2")


def _two_skips(first_at: float, second_at: float, photos=FOUR):
    """The bench: one Frame, a shuffled pool, 28 s turns, the first pass offered (its locks reach
    300 s ahead); a Skip at `first_at`, offered, then a Skip of its successor at `second_at`. Answers
    the Runtime, the locks, the history, both skips and the pass after the second."""
    instance = scene(ALONE, cycle=28, order="shuffle", no_repeat_days=7)
    first = plan(instance, ALONE, photos)
    history = history_of(first)
    shown = on(first, "a", first_at)
    one = Skip(skip_id=FIRST_SKIP, frame_id="a", kind="skip", at=first_at, skipped=shown.assignment_id,
               avoid=photo_of(first, history, shown), by=BY)
    second = plan(instance, ALONE, photos, now=first_at, locks=layers(first), history=history,
                  actions=WallActions(skips=(one,)))
    history = merged(history, history_of(second))
    replacing = on(second, "a", first_at)
    two = Skip(skip_id=SECOND_SKIP, frame_id="a", kind="skip", at=second_at, skipped=replacing.assignment_id,
               avoid=photo_of(second, history, replacing), by=BY)
    locks = layers(first) + layers(second)
    third = plan(instance, ALONE, photos, now=second_at, locks=locks, history=history,
                 actions=WallActions(skips=(one, two)))
    return instance, locks, history, (one, two), third


def test_a_skipped_photo_is_not_the_frames_next_turn():
    """The bench of the live map: after Skip 2 skipped photo X4 (Skip 1's replacement), the next
    slot on that Frame showed X4 again 28 s later, because the first pass had offered that turn
    holding X4 and an offered layer was kept. The turn after Skip 2's successor shows another photo,
    and neither successor shows a photo skipped on the Frame since. Mutation probe: drop the next
    turn's avoid in `_apply_skips` -> X4 again."""
    _, locks, history, (one, two), third = _two_skips(23, 43)
    successor = on(third, "a", 43)
    following = on(third, "a", successor.end)
    offered = next(layer for layer in locks if layer.frame_id == "a" and layer.start == successor.end)
    assert photo_of(third, history, offered) == two.avoid      # the bench's precondition
    later = merged(history, history_of(third))
    assert photo_of(third, later, successor) not in {one.avoid, two.avoid}
    assert photo_of(third, later, following) not in {one.avoid, two.avoid}


def test_the_next_turns_lock_is_withdrawn_only_for_the_skipped_photo():
    """The next turn's offered layer holding the skipped photo, not started, is withdrawn and
    re-planned under `successor_id(its id, the skip's)`, the same at the next pass after it starts;
    one holding another photo is kept under its own id. Mutation probe: withdraw the next turn's
    lock whatever it holds -> the second case's layer is renamed."""
    instance, locks, history, (one, two), third = _two_skips(23, 43)
    successor = on(third, "a", 43)
    offered = next(layer for layer in locks if layer.frame_id == "a" and layer.start == successor.end)
    renamed = successor_id(offered.assignment_id, str(SECOND_SKIP))
    ids = {layer.assignment_id for layer in layers(third)}
    assert renamed in ids and offered.assignment_id not in ids
    replaced = on(third, "a", successor.end)
    assert replaced.assignment_id == renamed
    # The next pass, once that turn has started: the same id and the same content.
    later = merged(history, history_of(third))
    fourth = plan(instance, ALONE, FOUR, now=successor.end + 1, locks=locks + layers(third), history=later,
                  actions=WallActions(skips=(one, two)))
    assert on(fourth, "a", successor.end + 1) == replaced
    assert "lock_outside_projection" not in {d.code for d in fourth.diagnostics}
    # Its lock holds another photo: kept as offered.
    _, locks, history, _, kept = _two_skips(5, 8)
    successor = on(kept, "a", 8)
    offered = next(layer for layer in locks if layer.frame_id == "a" and layer.start == successor.end)
    assert photo_of(kept, history, offered) not in {one.avoid, two.avoid}
    assert on(kept, "a", successor.end) == offered


def test_a_one_photo_scene_keeps_showing_after_a_skip():
    """One photo: the skip's own turn is left unfilled (a skip is never answered by the photo it
    skipped), and the turn after it still shows that photo rather than leave the Frame blank: the
    next turn avoids it only while another photo can be taken. Mutation probe: make the next turn's
    avoid refuse the fallback too -> that turn is unfilled."""
    only = FOUR[:1]
    instance = scene(ALONE, cycle=28, order="shuffle", no_repeat_days=7)
    first = plan(instance, ALONE, only)
    history = history_of(first)
    shown = on(first, "a", 10)
    action = Skip(skip_id=FIRST_SKIP, frame_id="a", kind="skip", at=10, skipped=shown.assignment_id,
                  avoid="x1", by=BY)
    second = plan(instance, ALONE, only, now=10, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)))
    following = [entry for entry in second.plan if entry.frame_id == "a" and entry.start == 28]
    assert [entry.asset_id for entry in following] == ["x1"]
    assert not [span for span in second.for_player("player").unfilled if span.start <= 28 < span.end]


def test_a_turn_replanned_by_two_skips_withdraws_the_id_between():
    """Two photos, so the turn after Skip 1's successor is re-planned holding the one photo left, which Skip 2 then
    skips on the successor: that turn is re-planned again, under `successor_id(its first new id, Skip 2's)`, and the
    id between is withdrawn, at that pass and every pass after (an offer withdrawn by no one would stand as a lock the
    plan does not use). With both photos skipped, that turn holds one of them (the fallback), and the next pass keeps
    it under its id rather than re-plan it again. Mutation probes: drop `applied.withdrawn.add(offered)` in
    `_after_successor` -> the third pass leaves a lock outside the projection; drop
    `applied.withdrawn.update(chain[1:-1])` in `_apply_skips` -> the fourth does; drop the `before` check in
    `_after_successor` -> the fourth re-plans the turn under yet another id."""
    two_photos = FOUR[:2]
    instance = scene(ALONE, cycle=28, order="shuffle", no_repeat_days=7)
    first = plan(instance, ALONE, two_photos)
    history = history_of(first)
    shown = on(first, "a", 28)
    one = Skip(skip_id=FIRST_SKIP, frame_id="a", kind="skip", at=28, skipped=shown.assignment_id,
               avoid=photo_of(first, history, shown), by=BY)
    second = plan(instance, ALONE, two_photos, now=28, locks=layers(first), history=history,
                  actions=WallActions(skips=(one,)))
    history = merged(history, history_of(second))
    successor = on(second, "a", 28)
    turn = next(layer for layer in layers(first) if layer.frame_id == "a" and layer.start == successor.end)
    between = successor_id(turn.assignment_id, str(FIRST_SKIP))
    assert between in {layer.assignment_id for layer in layers(second)}      # Skip 1 re-planned the turn
    two = Skip(skip_id=SECOND_SKIP, frame_id="a", kind="skip", at=30, skipped=successor.assignment_id,
               avoid=photo_of(second, history, successor), by=BY)
    locks = layers(first) + layers(second)
    third = plan(instance, ALONE, two_photos, now=30, locks=locks, history=history,
                 actions=WallActions(skips=(one, two)))
    newest = successor_id(between, str(SECOND_SKIP))
    ids = {layer.assignment_id for layer in layers(third)}
    assert newest in ids and between not in ids
    assert "lock_outside_projection" not in {d.code for d in third.diagnostics}
    history = merged(history, history_of(third))
    fourth = plan(instance, ALONE, two_photos, now=31, locks=locks + layers(third), history=history,
                  actions=WallActions(skips=(one, two)))
    ids = {layer.assignment_id for layer in layers(fourth)}
    assert newest in ids and between not in ids
    assert "lock_outside_projection" not in {d.code for d in fourth.diagnostics}


def test_skip_2s_successor_never_shows_skip_1s_photo():
    """Skip 2 inside Skip 1's successor: one successor from Skip 2 on, which avoids both skipped photos (a shuffled
    pool of four, where it would otherwise take Skip 1's photo back). Mutation probe: drop `avoid |= earlier.avoid`
    in `_apply_skips` -> Skip 1's photo is back on the Frame."""
    _, _, history, (one, two), third = _two_skips(1, 10)
    successor = on(third, "a", 10)
    assert successor.start == 10
    later = merged(history, history_of(third))
    assert photo_of(third, later, successor) not in {one.avoid, two.avoid}


def test_a_hand_placed_next_turn_keeps_its_offer_after_a_skip():
    """A Frame whose Scene places its one photo by hand: Skip leaves its own turn unfilled, and the next turn, offered
    holding that same photo, keeps its offer under its own id (a hand-placed turn keeps its photo,
    `_after_successor`). Mutation probe: let `_after_successor` re-plan a hand-placed turn -> its offer is withdrawn."""
    hand = {"a": FrameSetup("wide", authored=("x1",))}
    only = FOUR[:1]
    instance = scene(hand, cycle=28)
    first = plan(instance, hand, FOUR, authored=only)
    history = history_of(first)
    shown = on(first, "a", 10)
    action = Skip(skip_id=FIRST_SKIP, frame_id="a", kind="skip", at=10, skipped=shown.assignment_id,
                  avoid=photo_of(first, history, shown), by=BY)
    second = plan(instance, hand, FOUR, now=10, locks=layers(first), history=history,
                  actions=WallActions(skips=(action,)), authored=only)
    following = next(layer for layer in layers(first) if layer.frame_id == "a" and layer.start == 28)
    assert action.avoid == "x1"
    assert on(second, "a", 28) == following
