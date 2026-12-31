import hashlib
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from support.frame_outputs import frame_output_of, frame_outputs_of, target_of
from support.house_time import UTC_HOUSE, window_program
from support.key_content_builders import measured
from support.position import LIGHTING

import central.planner as planner_module
from central.catalog import Candidate, SourcePool
from central.house_time.model import HouseTime
from central.planner import PlannerLimits, PlanningError, _ProjectionBuilder, eligible, project
from central.runtime import (
    Child,
    Contribution,
    RecordingActuator,
    Runtime,
    RuntimeBudgetExceeded,
    Scene,
    TimelineCut,
    Transition,
)
from central.wall_actions.model import NeverListed, WallActions
from central.wall_plan.assignment import WallLimits
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.order import PoolLines, WallHistory
from central.wall_plan.selection import SceneSelection
from central.wall_plan.spares import SpareSource
from contracts.models import OutputBinding, Plan, Variant, stack_order

# Roadmap 5a: a photo is placed only once its key content is measured and it fills its Frame
# (central/wall_plan/assignment.py), so these candidates are measured, with an even interest
# grid, and default to the default Frame's 9:16 shape and pixels.


def candidate(asset="a", *, width=1080, height=1920, kind="image", prepared=True, captured=0,
              variant_width=None, variant_height=None) -> Candidate:
    variant = Variant(
        asset_id="asset-" + hashlib.sha256(asset.encode()).hexdigest()[:16], recipe_id="e" * 64, sha256=hashlib.sha256(asset.encode()).hexdigest(), size=10,
        media_type="video/mp4" if kind == "video" else "image/jpeg",
        width=variant_width or width, height=variant_height or height,
        duration=10 if kind == "video" else None,
    ) if prepared else None
    return measured(asset, width, height, kind=kind, captured_at=captured, variant=variant)


def pool(source="holiday:1", *candidates, ready=True):
    return SourcePool(source_ref=source, ready=ready, candidates=candidates)


def binding(frame="left", output="hdmi-1", *, generation=1):
    return OutputBinding(output_id=output, frame_id=frame, generation=generation, lighting=LIGHTING,
                         display_mm=None)


def runtime(*, cycle=10, contributions=None, children=(), order="newest_first",
            transition=Transition()):
    """One looping Scene; newest first unless named (its order is roadmap 5a's Scene setting)."""
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(Scene(
        scene_id="scene", cycle_seconds=cycle, loop=True, children=children, transition=transition,
        selection=SceneSelection(order=order),
        contributions=contributions if contributions is not None else (
            Contribution(target="frame:left", source_refs=("holiday:1",)),
        ),
    ))
    instance.activate("scene", "run", 0)
    return instance


def full_screen(bindings) -> dict:
    """Each bound Frame full screen on a 40-inch Display of the default Frame's 9:16 pixels, showing
    videos (its Frame output; Central works it out, the binding never carries it)."""
    return {item.frame_id: frame_output_of(item.frame_id, (1080, 1920), inches=40)
            for items in bindings.values() for item in items}


class FailingLines(PoolLines):
    """A Scene line that raises when it is read."""

    def line(self, query):
        raise RuntimeError("the read failed")


def propose(instance, *, now=0, horizon=25, assets=None, pools=None, bindings=None,
            authored=None, locks=None, limits=None, frame_outputs=None, lines=None):
    bindings = bindings or {"player-one": (binding(),)}
    options = dict(
        bindings_by_player=bindings, settings=FitSettings(),
        frame_outputs=full_screen(bindings) if frame_outputs is None else frame_outputs,
        lines=lines or PoolLines(pools if pools is not None else {
            "holiday:1": pool("holiday:1", *(assets or [candidate()])),
        }),
        authored_candidates=authored or {}, locked_assignments=locks or {},
        history=WallHistory(), horizon_seconds=horizon, plan_seconds=horizon,
    )
    if limits:
        options["limits"] = limits
    return project(instance, now, **options)


def layers(projection):
    return projection.for_player("player-one").layers


def test_live_results_change_unsecured_cycles_same_run_and_locks_preserve_deleted_bytes():
    instance = runtime()
    first = propose(instance, assets=[candidate("old")])
    locked = layers(first)[1]
    refreshed = propose(instance, now=5, assets=[candidate("new")],
                        locks={locked.assignment_id: locked})
    assert len({layer.run_id for layer in layers(refreshed)}) == 1
    by_start = {layer.start: layer for layer in layers(refreshed)}
    assert by_start[0].variant == candidate("new").variant
    assert by_start[10] == locked
    assert by_start[20].variant == candidate("new").variant
    assert layers(first)[0].assignment_id == by_start[0].assignment_id
    assert instance.advance(5).for_target("frame:left").source_refs == ("holiday:1",)
    empty = propose(instance, now=5, pools={"holiday:1": pool()}, locks={locked.assignment_id: locked})
    assert layers(empty) == (locked,)
    assert {d.code for d in empty.diagnostics} >= {"source_empty", "no_eligible_candidates"}


@pytest.mark.parametrize("kind,width,height,diagonal,video,expected", [
    ("image", 2000, 1000, 20, True, False),     # 2:1 on 9:16 crops beyond the limit
    ("image", 2160, 3840, 50, True, True),
    ("image", 2400, 3600, 50, True, True),      # 2:3 on 9:16 crops 16 %
    ("image", 1000, 2000, 50, True, False),     # the kept window has fewer than the Frame's pixels
    ("image", 2000, 2000, 50, True, False),     # 1:1 on 9:16 crops 44 %
    ("video", 720, 1280, 40, True, False),
    ("video", 720, 1280, 39, True, True),
    ("video", 1080, 1920, 40, True, True),
    ("video", 1080, 1920, 20, False, False),
])
def test_original_eligibility_precedes_derivative_dimensions(kind, width, height, diagonal,
                                                           video, expected):
    """Roadmap 5a: eligibility is the photo fit rule's size-only part on the original (ratio,
    not orientation labels; the Frame's pixels; requirements :186's video floor)."""
    asset = candidate(kind=kind, width=width, height=height,
                      variant_width=3840, variant_height=2160)
    target, house = target_of(1080, 1920, video=video, inches=diagonal), FitSettings()
    assert eligible(asset, target, house.crop_limit, house) is expected
    assert eligible(asset, target, 0.5, house) is (expected or (width, height) == (2000, 2000))


def test_upscaled_720p_is_never_sent_to_large_frame_and_authored_alternative_stays_on_role():
    low = candidate("low", kind="video", width=1280, height=720,
                    variant_width=3840, variant_height=2160)
    proper = candidate("proper", kind="video", width=1920, height=1080)
    instance = runtime(contributions=(Contribution(
        target="frame:left", asset_refs=("low", "proper"), role="left-speaker",
    ),))
    landscape = {"player-one": (binding(), binding("right", "hdmi-2"))}
    wide = frame_outputs_of({"left": (1920, 1080), "right": (1920, 1080)}, inches=40)
    result = propose(instance, authored={"low": low, "proper": proper}, bindings=landscape, frame_outputs=wide)
    assert {layer.frame_id for layer in layers(result)} == {"left"}
    assert all(layer.variant == proper.variant for layer in layers(result))
    assert all(selection.asset_id == "proper" for selection in result.selections)
    missing = propose(instance, authored={"low": low}, bindings=landscape, frame_outputs=wide)
    assert layers(missing) == ()
    assert "authored_no_eligible_alternative" in {d.code for d in missing.diagnostics}


def test_a_pool_not_yet_complete_still_plays_and_an_empty_one_says_which_it_is():
    """C7: the last pool keeps playing while Immich is down, so a pool with no complete check
    assigns what it has. Empty, it is `source_not_ready` until a check completes, then
    `source_empty`. Mutation probe: skip pools that are not ready (nothing is assigned)."""
    instance = runtime()
    playing = propose(instance, pools={"holiday:1": pool("holiday:1", candidate(), ready=False)})
    assert [layer.variant for layer in layers(playing)] == [candidate().variant] * 3
    assert not {d.code for d in playing.diagnostics} & {"source_not_ready", "source_empty"}
    waiting = propose(instance, pools={"holiday:1": pool(ready=False)})
    assert layers(waiting) == ()
    codes = {diagnostic.code for diagnostic in waiting.diagnostics}
    assert "source_not_ready" in codes and "source_empty" not in codes
    empty = propose(instance, pools={"holiday:1": pool()})
    codes = {diagnostic.code for diagnostic in empty.diagnostics}
    assert "source_empty" in codes and "source_not_ready" not in codes
    first = layers(propose(instance))[0]
    locked = propose(instance, pools={"holiday:1": pool(ready=False)},
                     locks={first.assignment_id: first})
    assert layers(locked) == (first,)


def test_two_sources_sharing_a_photo_give_one_candidate_newest_first_across_sources():
    """F-1: a contribution's photos are the union of its Sources' pools, one per asset id.
    Mutation probe: union without dedup (the shared photo takes two of the cycles)."""
    instance = runtime(contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1", "garden:1")),))
    shared, older, newest = (candidate("shared", captured=2), candidate("older", captured=1),
                             candidate("newest", captured=3))
    result = propose(instance, horizon=35, pools={
        "holiday:1": pool("holiday:1", older, shared),
        "garden:1": pool("garden:1", shared, newest),
    })
    assert [s.asset_id for s in result.selections] == ["newest", "shared", "older", "newest"]


def test_on_this_day_picks_by_the_house_date():
    """Roadmap 2b: On this day is the house's day. At 23:40 on 12 Oct in New York it is already
    13 Oct in UTC; the photo taken at 23:30 on a 12 Oct (house clock; 13 Oct in UTC) is on this day,
    the one taken at noon on a 13 Oct is not.

    Mutation probe (P-utc-today): keep `datetime.fromtimestamp(now, UTC).date()` -> the 13 Oct
    photo comes first."""
    house = HouseTime(zone="America/New_York")
    zone = ZoneInfo(house.zone)
    now = datetime(2026, 10, 12, 23, 40, tzinfo=zone).timestamp()
    assert datetime.fromtimestamp(now, UTC).day == 13
    instance = Runtime(house=house)
    instance.set_scene(Scene(scene_id="scene", cycle_seconds=10, loop=True,
                             selection=SceneSelection(order="on_this_day"),
                             contributions=(Contribution(target="frame:left", source_refs=("holiday:1",)),)))
    instance.activate("scene", "run", now)
    late = candidate("late-12th", captured=datetime(2025, 10, 12, 23, 30, tzinfo=zone).timestamp())
    noon = candidate("noon-13th", captured=datetime(2024, 10, 13, 12, tzinfo=zone).timestamp())
    result = propose(instance, now=now, horizon=15, assets=[noon, late])
    assert [s.asset_id for s in result.selections][:2] == ["late-12th", "noon-13th"]


def test_a_photo_only_in_a_source_the_contribution_does_not_name_is_never_assigned():
    instance = runtime(contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),))
    result = propose(instance, pools={
        "holiday:1": pool("holiday:1", candidate("mine", captured=1)),
        "garden:1": pool("garden:1", candidate("theirs", captured=9)),
    })
    assert {s.asset_id for s in result.selections} == {"mine"}


def test_a_pool_of_fifty_thousand_photos_on_four_frames_plans_an_hour_with_no_budget_error():
    """C11: no window and no candidate cap; roadmap 5a: the whole wall an hour ahead. Inside the
    preparation horizon no photo is prepared, so the newest are requested; beyond it the plan
    is tentative. Mutation probe: keep a candidate-count bound."""
    frames = ("left", "right", "top", "bottom")
    instance = runtime(cycle=30, contributions=tuple(
        Contribution(target=f"frame:{frame}", source_refs=("holiday:1",)) for frame in frames))
    shared = candidate("photo-0").analysis
    photos = [Candidate(asset_id=f"photo-{n}", kind="image", original_width=1080,
                        original_height=1920, captured_at=n, analysis=shared, readable_size=(1080, 1920))
              for n in range(50_000)]
    bindings = {"player-one": tuple(binding(frame, f"hdmi-{n}") for n, frame in enumerate(frames))}
    result = project(
        instance, 0, bindings_by_player=bindings, settings=FitSettings(),
        frame_outputs=full_screen(bindings),
        lines=PoolLines({"holiday:1": pool("holiday:1", *photos)}), authored_candidates={},
        locked_assignments={}, history=WallHistory(), horizon_seconds=300, plan_seconds=3600)
    assert layers(result) == ()
    assert {r.asset_id for r in result.acquisitions} >= {f"photo-{49_999 - n}" for n in range(4)}
    assert len(result.plan) == 4 * 120
    tentative = [photo for photo in result.plan if photo.state == "tentative"]
    assert len(tentative) == 4 * 110
    assert len({photo.asset_id for photo in tentative}) == len(tentative)


def test_missing_source_diagnosed_and_missing_variant_requests_deduplicated_acquisition():
    instance = runtime(contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
        Contribution(target="frame:right", source_refs=("holiday:1",)),
    ))
    options = {"player-one": (binding(), binding("right", "hdmi-2"))}
    result = propose(instance, assets=[candidate(prepared=False)], bindings=options)
    assert layers(result) == ()
    assert len(result.acquisitions) == 1
    assert len(result.acquisitions[0].assignment_ids) == 6
    assert result.acquisitions[0].earliest_start == 0
    # The photo is on its way (asked to be prepared): no planning issue, and every span says so.
    assert result.diagnostics == ()
    spans = [span for proposal in result.players for span in proposal.unfilled]
    assert spans and all(span.on_its_way for span in spans)
    assert {photo.reason for photo in result.plan if photo.state == "unfilled"} == {"photo_on_its_way"}
    missing = propose(instance, pools={})
    assert "source_missing" in {d.code for d in missing.diagnostics}


def test_horizon_preserves_current_full_cycle_origins_and_fade_under_locks():
    instance = runtime(contributions=(Contribution(
        target="frame:left", source_refs=("holiday:1",), opacity=0.8,
    ),), transition=Transition(style="fade_out_and_in", seconds=4))
    at_seven = propose(instance, now=7, horizon=10)
    first, second = layers(at_seven)
    assert (first.start, first.end, first.media_origin) == (0, 10, 0)
    assert (first.opacity, first.fade_in, first.fade_out) == (0.8, 2, 2)
    assert second.start == 10
    assert at_seven.horizon_end == 17
    assert at_seven.valid_until == 20
    at_eight = propose(instance, now=8, horizon=10, locks={first.assignment_id: first})
    assert layers(at_eight)[0] == first
    plan = Plan(plan_id="p", revision=1, player_id="player-one", authority_epoch=1,
                issued_at=7, valid_from=7, valid_until=at_seven.valid_until,
                bindings=(binding(),), layers=layers(at_seven))
    assert plan.layers[0].position(7) == 7
    exact = propose(instance, horizon=20)
    assert [layer.start for layer in layers(exact)] == [0, 10]
    assert exact.valid_until == 20


def test_short_child_projection_no_early_dark_keeps_covered_layers_and_commands_nothing():
    brief = Scene(scene_id="brief", cycle_seconds=0.05, contributions=(
        Contribution(target="frame:right", kind="black"),
    ))
    instance = runtime(children=(Child(scene=brief, delay_seconds=0.125),))
    actuator = RecordingActuator()
    before = instance.export_state()
    result = propose(instance, horizon=1,
                     bindings={"player-one": (binding(), binding("right", "hdmi-2"))})
    assert instance.export_state() == before
    assert actuator.records == []
    right = [layer for layer in layers(result) if layer.frame_id == "right"]
    assert len(right) == 1
    assert right[0].presentation == "black"
    assert (right[0].start, right[0].end) == (0.125, 0.175)
    assert instance.advance(0).for_target("frame:right") is None


def test_overlay_and_later_background_child_keep_root_precedence():
    nested = Scene(scene_id="later", cycle_seconds=5, contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
    ))
    instance = runtime(children=(Child(scene=nested, delay_seconds=2),))
    instance.set_scene(Scene(scene_id="overlay", cycle_seconds=8, contributions=(
        Contribution(target="frame:left", kind="black"),
    ), transition=Transition(style="fade_out_and_in", seconds=2)))
    overlay = instance.activate("overlay", "overlay", 0).run_id
    result = propose(instance, horizon=7)
    at_three = [layer for layer in layers(result) if layer.start <= 3 < layer.end]
    assert len(at_three) == 3
    winner = max(at_three, key=lambda layer: (layer.priority, layer.root_order, layer.admission_order))
    assert winner.run_id == overlay
    child = max(at_three, key=lambda layer: layer.admission_order)
    assert child.run_id != overlay


def test_cancelled_and_stale_generation_locks_do_not_restore_output():
    instance = runtime()
    lock = layers(propose(instance))[0]
    stale = propose(instance, locks={lock.assignment_id: lock},
                    bindings={"player-one": (binding(generation=2),)})
    assert all(layer.assignment_id != lock.assignment_id for layer in layers(stale))
    assert "lock_stale_authority" in {d.code for d in stale.diagnostics}
    instance.cancel(lock.run_id, 1)
    cancelled = propose(instance, now=1, locks={lock.assignment_id: lock})
    assert layers(cancelled) == ()
    assert cancelled.diagnostics == ()      # withdrawn by the next offer: no planning issue


def test_stable_recent_cycle_variety_and_snapshot_order_independence():
    instance = runtime()
    assets = [candidate("old", captured=1), candidate("new", captured=2)]
    first = propose(instance, assets=assets)
    reverse = propose(instance, assets=list(reversed(assets)))
    assert first == reverse
    assert [selection.asset_id for selection in first.selections] == ["new", "old", "new"]


def _shortened(projection) -> set:
    return {d.reason for d in projection.diagnostics if d.code == "plan_shortened"}


@pytest.mark.parametrize("now,cycle", [(0, 3600), (1800, 3600), (100, 86400)])
def test_a_cycle_of_any_length_is_planned_whole(now, cycle):
    """The outage of 2026-10-27: a Scene saved with one photo an hour (cycle 3600) failed every
    planning pass ("cycle length exceeds supported preparation extent"), and so every Frame.
    A cycle of an hour or a day, asked at its start or midway, is one layer over the whole cycle,
    and the plan stays valid to its end. Mutation probe: reinsert the 300 s cap in `add`."""
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(Scene(scene_id="hourly", cycle_seconds=cycle, loop=True, contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),)))
    instance.activate("hourly", "run", 0)
    result = propose(instance, now=now, horizon=300)
    assert [(layer.start, layer.end) for layer in layers(result)] == [(0, cycle)]
    assert result.valid_until == cycle
    assert result.diagnostics == ()


def test_each_planning_budget_shortens_the_plan_without_mutation(monkeypatch):
    """A budget never refuses the wall: Runtime events, layers inside the preparation horizon
    and the wall plan's slots each cut the plan at one instant, keeping what comes before it
    (`plan_shortened`, its reason the budget); diagnostics past theirs are counted. Mutation
    probe: raise in any one instead (that case fails)."""
    instance = runtime()                     # 10 s cycles over a 25 s horizon: 0, 10, 20
    before = instance.export_state()
    events = propose(instance, limits=PlannerLimits(max_events=1))
    # The timeline stops at 10: what starts to show before it is planned, valid to the cut.
    assert [layer.start for layer in layers(events)] == [0]
    assert (events.cut, events.valid_until) == (10, 10)
    assert _shortened(events) == {"runtime_events"}
    assignments = propose(instance, limits=PlannerLimits(max_assignments=1))
    assert [layer.start for layer in layers(assignments)] == [0]
    assert (assignments.cut, assignments.valid_until) == (10, 10)
    assert _shortened(assignments) == {"assignments"}
    diagnostics = propose(instance, pools={}, limits=PlannerLimits(max_diagnostics=1))
    assert len(diagnostics.diagnostics) == 1 and diagnostics.diagnostics_dropped > 0
    monkeypatch.setattr(planner_module, "WallLimits",
                        lambda **limits: WallLimits(max_slots=1, **limits))
    slots = propose(instance)
    assert [layer.start for layer in layers(slots)] == [0]
    assert (slots.cut, slots.valid_until) == (10, 10)
    assert _shortened(slots) == {"slots"}
    assert instance.export_state() == before


def test_a_cut_keeps_offered_locks_and_one_rule_for_every_budget(monkeypatch):
    """One cut rule (`cut_at`): the assignments and slots budgets both leave out what starts to
    show at or after the cut, except a lock, which is offered content a budget never
    withdraws. Mutation probe: drop the lock exemption in `past_cut` (the lock at 10 goes)."""
    instance = runtime()
    whole = propose(instance)
    lock = next(layer for layer in layers(whole) if layer.start == 10)
    locks = {lock.assignment_id: lock}
    assignments = propose(instance, locks=locks, limits=PlannerLimits(max_assignments=1))
    assert [layer.start for layer in layers(assignments)] == [0, 10]
    assert layers(assignments)[1] == lock
    monkeypatch.setattr(planner_module, "WallLimits",
                        lambda **limits: WallLimits(max_slots=1, **limits))
    slots = propose(instance, locks=locks)
    assert [layer.start for layer in layers(slots)] == [0, 10]
    # Decision 0032: only a layer that awaits a grant (its Run's first turn) is a cue member.
    assert {cue.assignment_id for cue in slots.cues} == {
        layer.assignment_id for layer in layers(slots) if layer.awaits_grant}


def test_a_runtime_that_cannot_settle_now_fails_the_pass_rather_than_offer_nothing(monkeypatch):
    """An empty timeline (not even now fits the transition budget) would offer every Player an
    empty plan, withdrawing what it holds; the pass fails instead, so the offers stand.
    Mutation probe: drop the `if not timeline.views` raise (an empty Projection returns)."""
    instance = runtime()
    monkeypatch.setattr(Runtime, "timeline", lambda self, start, end, **_: TimelineCut(
        views=(), until=start))
    with pytest.raises(RuntimeBudgetExceeded):
        propose(instance)


def _two_frames():
    """Two Players, each with its Frame, and a Contribution for each from its own Source (so
    one Frame's photos never depend on the other's)."""
    two = {"player-one": (binding(),), "player-two": (binding("right", "hdmi-1"),)}
    left = Contribution(target="frame:left", source_refs=("holiday:1",))
    right = Contribution(target="frame:right", source_refs=("garden:1",))
    return two, left, right


TWO_POOLS = {"holiday:1": pool("holiday:1", candidate("a")),
             "garden:1": pool("garden:1", candidate("b"))}


def test_one_frames_media_layer_that_fails_leaves_the_other_frame_planned(monkeypatch):
    """The bulkhead reaches the media layers built after the wall assignment: one Frame's layer
    that does not build is refused alone (`intent_refused`, in plain words), the other Frame's
    plan equals its baseline, and no cue waits on the refused one. Mutation probe: drop the
    try/except around `_settle_slot` in `plan` (the pass raises)."""
    two, left, right = _two_frames()
    baseline = propose(runtime(contributions=(left,)), bindings=two, pools=TWO_POOLS)
    real = planner_module.Layer

    def failing(**fields):
        if fields.get("presentation") == "media" and fields.get("frame_id") == "right":
            raise ValueError("a media layer that does not validate")
        return real(**fields)

    monkeypatch.setattr(planner_module, "Layer", failing)
    refused = propose(runtime(contributions=(left, right)), bindings=two, pools=TWO_POOLS)
    assert layers(baseline)
    assert refused.for_player("player-one") == baseline.for_player("player-one")
    assert refused.for_player("player-two").layers == ()
    issue = next(d for d in refused.diagnostics if d.code == "intent_refused")
    assert (issue.target, issue.reason) == (
        "frame:right", "Central could not build its showing (ValueError)")
    assert {cue.target for cue in refused.cues} == {"frame:left"}


def test_one_scene_whose_line_cannot_be_read_leaves_the_other_scene_planned():
    """The Scene is the unit of isolation in the line reads too: one Scene whose read raises is
    refused alone (each of its showings `intent_refused`), the other Scene's Frame equals its
    baseline. Mutation probe: drop the try/except around `_read_line` (the pass raises)."""
    two, left, right = _two_frames()
    instance = Runtime(house=UTC_HOUSE)
    for scene_id, contribution in (("a", left), ("b", right)):
        instance.set_scene(Scene(scene_id=scene_id, cycle_seconds=10, loop=True,
                                 contributions=(contribution,)))
        instance.activate(scene_id, scene_id, 0)
    alone = Runtime(house=UTC_HOUSE)
    alone.set_scene(Scene(scene_id="a", cycle_seconds=10, loop=True, contributions=(left,)))
    alone.activate("a", "a", 0)
    baseline = propose(alone, bindings=two, pools=TWO_POOLS)
    assert layers(baseline)

    class FailingLines(PoolLines):
        def line(self, query):
            if query.scene_id == "b":
                raise RuntimeError("the read failed")
            return super().line(query)

    refused = project(instance, 0, bindings_by_player=two, settings=FitSettings(),
                      frame_outputs=full_screen(two),
                      lines=FailingLines(TWO_POOLS),
                      authored_candidates={}, locked_assignments={}, history=WallHistory(),
                      horizon_seconds=25, plan_seconds=25)
    assert refused.for_player("player-one") == baseline.for_player("player-one")
    assert refused.for_player("player-two").layers == ()
    assert {(d.scene_id, d.reason) for d in refused.diagnostics if d.code == "intent_refused"} == {
        ("b", "Central could not build its showing (RuntimeError)")}
    assert not any(photo.frame_id == "right" for photo in refused.plan)


def test_one_refused_intent_leaves_every_other_frame_planned(monkeypatch):
    """The per-Intent bulkhead: an Intent the Planner refuses is left out alone, as
    `intent_refused` naming its Scene and Run; the other Frame is planned as without it.
    Mutation probe: drop the try/except around `add` in `project` (the pass raises)."""
    two = {"player-one": (binding(),), "player-two": (binding("right", "hdmi-1"),)}
    left = Contribution(target="frame:left", source_refs=("holiday:1",))
    instance = runtime(contributions=(left, Contribution(target="frame:right",
                                                         source_refs=("holiday:1",))))
    baseline = propose(runtime(contributions=(left,)), bindings=two)
    assert layers(baseline)
    add = _ProjectionBuilder.add

    def refuse_right(self, intent, window):
        if intent.target == "frame:right":
            raise PlanningError("refused for the test")
        return add(self, intent, window)

    monkeypatch.setattr(_ProjectionBuilder, "add", refuse_right)
    refused = propose(instance, bindings=two)
    assert refused.for_player("player-one") == baseline.for_player("player-one")
    assert refused.for_player("player-two").layers == ()
    issue = next(d for d in refused.diagnostics if d.code == "intent_refused")
    assert (issue.scene_id, issue.run_id, issue.target, issue.reason) == (
        "scene", layers(baseline)[0].run_id, "frame:right", "refused for the test")


def test_no_count_of_players_bindings_or_sources_refuses_the_wall():
    """129 Players, each with its Frame, are all planned: the Planner bounds no count of
    Players, bindings or Sources. Mutation probe: re-add `max_players=128` with its bound."""
    assert not {"max_cycle_seconds", "max_sources", "max_authored_refs", "max_players",
                "max_bindings", "max_horizon_seconds"} & set(PlannerLimits.model_fields)
    assert not hasattr(planner_module, "PlanningBudgetExceeded")
    frames = [f"f{n:03}" for n in range(129)]
    bindings = {f"player-{frame}": (binding(frame),) for frame in frames}
    instance = runtime(contributions=tuple(
        Contribution(target=f"frame:{frame}", kind="black") for frame in frames))
    result = propose(instance, bindings=bindings, horizon=5)
    assert all(result.for_player(player).layers for player in bindings)


def test_invalid_input_and_prepared_variant_fail_safely():
    instance = runtime()
    with pytest.raises(PlanningError, match="one current binding"):
        propose(instance, bindings={"one": (binding(),), "two": (binding(),)})
    with pytest.raises(PlanningError, match="immutable source"):
        propose(instance, pools={"holiday:1": pool("wrong:1")})
    for invalid in (0, -1, float("nan"), float("inf"), True):
        with pytest.raises(PlanningError):
            propose(instance, horizon=invalid)
    bad = candidate().model_copy(update={"variant": candidate(kind="video").variant})
    result = propose(instance, assets=[bad])
    assert layers(result) == ()
    assert "no_photo_free" in {d.code for d in result.diagnostics}


def test_secured_delayed_child_keeps_exact_layer_across_unrelated_activation():
    child = Scene(scene_id="child", cycle_seconds=10, contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
    ))
    instance = runtime(children=(Child(scene=child, delay_seconds=5),))
    original = propose(instance, horizon=9)
    lock = next(layer for layer in layers(original) if layer.start == 5)
    instance.set_scene(Scene(scene_id="overlay", cycle_seconds=10, contributions=(
        Contribution(target="frame:left", kind="black"),
    )))
    instance.activate("overlay", "overlay", 2, priority=10)
    actual = propose(instance, now=6, horizon=3, locks={lock.assignment_id: lock})
    assert next(layer for layer in layers(actual) if layer.assignment_id == lock.assignment_id) == lock
    assert "lock_stale_authority" not in {diagnostic.code for diagnostic in actual.diagnostics}


def test_secured_future_program_preserves_bytes_while_fresh_plan_revises_root_order():
    instance = runtime()
    instance.set_scene(Scene(scene_id="next", cycle_seconds=10, contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
    )))
    instance.create_program(window_program("p", "next", 60, 120), 0)
    first = propose(instance, now=50, horizon=15)
    lock = next(layer for layer in layers(first) if layer.run_id != layers(first)[0].run_id)
    instance.set_scene(Scene(scene_id="overlay", cycle_seconds=30, contributions=(
        Contribution(target="frame:left", kind="black"),
    )))
    instance.activate("overlay", "overlay", 55)
    actual = propose(instance, now=61, horizon=4, assets=[candidate("different")],
                     locks={lock.assignment_id: lock})
    replacement = next(layer for layer in layers(actual) if layer.assignment_id == lock.assignment_id)
    assert replacement.variant == lock.variant
    assert replacement.root_order > lock.root_order
    assert replacement.model_dump(exclude={"root_order"}) == lock.model_dump(exclude={"root_order"})


def test_source_health_remains_observable_when_entire_projection_is_locked():
    instance = runtime()
    lock = layers(propose(instance, horizon=5))[0]
    result = propose(instance, horizon=5, locks={lock.assignment_id: lock},
                     pools={"holiday:1": pool(ready=False)})
    assert layers(result) == (lock,)
    assert "source_not_ready" in {diagnostic.code for diagnostic in result.diagnostics}


def test_a_locked_layer_takes_a_revised_fade_out_and_nothing_else():
    """Central may revise only the fade-out and the after-state of a layer it already offered
    (Finish makes the current cycle the last and holds a kept photo there; migration 071 left
    in-flight endings at "leave_as_is"); any other change to it stays a stale lock. Mutation
    probes: refuse the revised fade-out (the layer is dropped as stale); accept any change (the
    revised fade-in is planned)."""
    instance = runtime(transition=Transition(style="fade_out_and_in", seconds=4))
    offered = layers(propose(instance, now=3, horizon=5))[0]
    assert offered.fade_out == 2
    revised = propose(instance, now=4, horizon=5,
                      locks={offered.assignment_id: offered.model_copy(update={"fade_out": 0})})
    assert layers(revised)[0] == offered
    assert not [d for d in revised.diagnostics if d.code == "lock_stale_authority"]
    kept = propose(instance, now=4, horizon=5, locks={
        offered.assignment_id: offered.model_copy(update={"after_end": "keep_nothing"})})
    assert layers(kept)[0] == offered
    stale = propose(instance, now=4, horizon=5,
                    locks={offered.assignment_id: offered.model_copy(update={"fade_in": 0})})
    assert offered.assignment_id not in {layer.assignment_id for layer in layers(stale)}
    assert "lock_stale_authority" in {
        d.code for d in stale.diagnostics if d.assignment_id == offered.assignment_id}


def test_a_cross_faded_photo_starts_its_layer_before_its_turn():
    """Cross-fade, 3 s of a 10 s turn: from the Run's second photo on, each layer starts (and a
    video starts playing) 3 s before its turn, fades in over 3 s and stays at full to its cut;
    a layer whose photo starts to show inside the preparation horizon is offered though its
    turn starts after it; the plan lists layers by the one stacking order, a later photo above
    the one it dissolves in over. Mutation probes: start the layer at its turn; stop the
    timeline at the plan's end (the 7 s layer is missing at an 8 s horizon)."""
    instance = runtime(transition=Transition(style="cross_fade", seconds=3))
    offered = layers(propose(instance, horizon=25))
    assert [(layer.start, layer.end, layer.media_origin, layer.fade_in, layer.fade_out)
            for layer in offered] == [(0, 10, 0, 3, 0), (7, 20, 7, 3, 0), (17, 30, 17, 3, 0)]
    assert list(offered) == sorted(offered, key=stack_order)
    assert [layer.start for layer in layers(propose(instance, horizon=8))] == [0, 7]


def test_a_bound_frame_with_no_known_screen_gets_no_photo_and_asks_for_none():
    """Frame box run fb-8: a Frame whose screen size is not known has no Frame output, so no
    shape: its slots take no photo (no layer, so the Player keeps its last still, else the
    fallback) and ask for no measurement or copy; beside it a sized Frame fills. Mutation probe:
    give `fit_target` a 16:9 shape when `output_px` is None and the unsized Frame is filled."""
    instance = runtime(contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
        Contribution(target="frame:right", source_refs=("holiday:1",))))
    bindings = {"player-one": (binding("left", "hdmi-1"), binding("right", "hdmi-2"))}
    photos = [candidate("wide", width=1920, height=1080), candidate("tall", width=1080, height=1920),
              candidate("later", width=1080, height=1920, prepared=False)]
    result = propose(instance, assets=photos, bindings=bindings, frame_outputs={
        "left": frame_output_of("left", None), "right": frame_output_of("right", (1080, 1920))})
    left = [entry for entry in result.plan if entry.frame_id == "left"]
    assert left
    assert all(entry.state == "unfilled" and entry.asset_id is None for entry in left)
    assert {layer.frame_id for layer in layers(result)} == {"right"}
    assert ("no_eligible_candidates", "frame:left") in {(d.code, d.target) for d in result.diagnostics}
    right = {entry.assignment_id for entry in result.plan if entry.frame_id == "right"}
    assert all(set(request.assignment_ids) <= right for request in result.acquisitions)


def test_a_cut_plan_never_replaces_an_offer_holding_layers_past_the_cut():
    """A budget shortens what is planned anew, never what was offered: coordination keeps the
    latest offer when a cut proposal would drop one of its layers that starts at or after the
    cut and has not ended (`coordination._withdraws`); a whole plan, or one keeping every such
    layer, replaces it. Mutation probe: return False from `_withdraws` (the cut plan replaces)."""
    from central.coordination import _withdraws

    instance = runtime()
    whole = propose(instance)
    latest = Plan(plan_id="plan-1", revision=1, player_id="player-one", authority_epoch=1,
                  issued_at=0, valid_from=0, valid_until=whole.valid_until, bindings=(binding(),),
                  layers=layers(whole))
    cut = propose(instance, limits=PlannerLimits(max_events=1))
    assert _withdraws(latest, cut.for_player("player-one"), cut, now=0)
    assert not _withdraws(latest, whole.for_player("player-one"), whole, now=0)
    assert not _withdraws(latest, cut.for_player("player-one"), cut, now=30)


def test_a_frame_with_no_photo_that_fits_gets_one_span_for_the_showing():
    """A media showing inside the horizon that ends the pass with no layer: one span each, sorted."""
    result = propose(runtime(), pools={"holiday:1": pool()})
    proposal = result.for_player("player-one")
    assert proposal.layers == ()
    assert [(s.output_id, s.start, s.end) for s in proposal.unfilled] == [
        ("hdmi-1", 0, 10), ("hdmi-1", 10, 20), ("hdmi-1", 20, 30)]


def test_every_refusal_path_leaves_a_span():
    """The Scene line raises, a slot refused and a Frame of unknown screen all end with no layer.
    Mutation probe: record spans only in `_settle_slot`'s unfilled branch -> the raise leaves none."""
    raised = propose(runtime(), lines=FailingLines({"holiday:1": pool("holiday:1", candidate())}))
    assert raised.for_player("player-one").layers == ()
    assert raised.for_player("player-one").unfilled
    unknown = propose(runtime(), frame_outputs={"left": frame_output_of("left", None)})
    assert unknown.for_player("player-one").unfilled


def test_a_placed_showing_and_a_frame_with_no_run_get_no_span():
    assert propose(runtime()).for_player("player-one").unfilled == ()
    assert propose(Runtime(house=UTC_HOUSE)).for_player("player-one").unfilled == ()


def test_a_black_showing_is_authored_black_and_no_span():
    instance = runtime(contributions=(Contribution(target="frame:left", kind="black"),))
    assert propose(instance).for_player("player-one").unfilled == ()


def test_a_showing_past_the_preparation_horizon_is_not_a_span():
    """Mutation probe: drop the horizon check -> a showing this pass cannot yet place is a span."""
    bindings = {"player-one": (binding(),)}
    plan = project(runtime(), 0, bindings_by_player=bindings, settings=FitSettings(),
                   frame_outputs=full_screen(bindings), lines=PoolLines({"holiday:1": pool()}),
                   authored_candidates={}, locked_assignments={}, history=WallHistory(),
                   horizon_seconds=15, plan_seconds=40)
    assert [(s.start, s.end) for s in plan.for_player("player-one").unfilled] == [(0, 10), (10, 20)]


def test_a_showing_the_slot_budget_cuts_is_not_a_span(monkeypatch):
    """Mutation probe: drop `past_cut` from `_unfilled` -> the showings the budget cut read as black."""
    monkeypatch.setattr("central.planner.WallLimits", partial(WallLimits, max_slots=1))
    proposal = propose(runtime()).for_player("player-one")
    assert len(proposal.layers) == 1 and proposal.unfilled == ()


def test_a_cut_showing_is_not_a_span():
    """Past the cut nothing is planned at all, so nothing is wanted there."""
    instance, bindings = runtime(), {"player-one": (binding(),)}
    cut = propose(instance, pools={"holiday:1": pool()}, limits=PlannerLimits(max_assignments=1))
    assert [span.start for span in cut.for_player("player-one").unfilled] == [0]
    assert bindings


def test_only_a_runs_first_turn_awaits_a_grant_and_only_it_is_a_cue_member():
    """Decision 0032 (B3): a grant only for a change. The Run's first turn (`cycle_index` 0)
    awaits Central's grant; every later turn starts at its instant once ready. Mutation probe:
    `awaits_grant=True` on every layer."""
    projection = propose(runtime(), horizon=25)
    assert [(layer.start, layer.awaits_grant) for layer in layers(projection)] == [
        (0, True), (10, False), (20, False)]
    assert {cue.assignment_id for cue in projection.cues} == {layers(projection)[0].assignment_id}
    later = propose(runtime(), now=40, horizon=25)
    assert not any(layer.awaits_grant for layer in layers(later)) and later.cues == ()


def _continued(instance, *, assets, horizon=25, plan_seconds=200, bindings=None):
    bindings = bindings or {"player-one": (binding(),)}
    return project(
        instance, 0, bindings_by_player=bindings, settings=FitSettings(),
        frame_outputs=full_screen(bindings),
        lines=PoolLines({"holiday:1": pool("holiday:1", *assets)}), authored_candidates={},
        locked_assignments={}, history=WallHistory(), horizon_seconds=horizon,
        plan_seconds=plan_seconds)


def test_a_frame_continues_its_run_past_its_layers_with_its_offered_photos():
    """B4: the continuation starts at the Run's first turn not offered, at the Scene's pace and
    Transition, lists the Run's offered photos in start order and knows no change (`until`
    None) for a Run that repeats past the plan horizon. The Plan holding it is valid."""
    instance = runtime(transition=Transition(style="cross_fade", seconds=3))
    projection = _continued(instance, assets=[candidate(f"p{n}", captured=n) for n in range(6)])
    proposal = projection.for_player("player-one")
    (continuation,) = proposal.continuations
    assert (continuation.start, continuation.seconds, continuation.lead, continuation.fade_in,
            continuation.until) == (30, 10, 3, 3, None)
    assert continuation.photos == tuple(layer.assignment_id for layer in proposal.layers)
    Plan(plan_id="plan", revision=1, player_id="player-one", authority_epoch=1, issued_at=0,
         valid_from=0, valid_until=projection.valid_until, bindings=(binding(),),
         layers=proposal.layers, continuations=proposal.continuations)


def _hourly(shown, *, assets, now=1800.0, cycle=3600, frames=("left",), contributions=None, **options):
    """A Scene of an hour a photo, its Frames having shown `shown` (newest first, by name)."""
    bindings = {"player-one": tuple(binding(frame, f"hdmi-{n}") for n, frame in enumerate(frames, 1))}
    named = {each.asset_id: each for each in assets}
    instance = runtime(cycle=cycle, contributions=contributions or tuple(
        Contribution(target=f"frame:{frame}", source_refs=("holiday:1",)) for frame in frames))
    result = project(
        instance, now, bindings_by_player=bindings, settings=FitSettings(),
        frame_outputs=full_screen(bindings), lines=PoolLines({"holiday:1": pool("holiday:1", *assets)}),
        authored_candidates={}, locked_assignments={}, history=WallHistory(), horizon_seconds=300,
        plan_seconds=3600, **{"spares": SpareSource(
            shown={(frame, "scene"): tuple(shown) for frame in frames}, candidates=named), **options})
    return result.for_player("player-one")


def _spares(proposal):
    return [spare.variant.asset_id for each in proposal.continuations for spare in each.spares]


FORTY = tuple(candidate(f"p{n}", captured=n) for n in range(40))


def test_at_an_hour_a_photo_a_frame_has_the_photos_it_showed_to_go_on_with():
    """Decision 0055, the case it is for: an hour a photo leaves one photo in the plan, so a cut-off
    Frame showed it for the whole outage. It goes on with those it showed before, the longest unseen
    first, and its layers are as they were without them."""
    shown = [f"p{n}" for n in range(5)]
    ids = {each.asset_id: each.variant.asset_id for each in FORTY}
    proposal, bare = _hourly(shown, assets=FORTY), _hourly((), assets=FORTY)
    assert len(bare.layers) == 1 and [len(each.photos) for each in bare.continuations] == [1]
    assert _spares(bare) == [] and _spares(proposal) == [ids[name] for name in reversed(shown)]
    assert proposal.layers == bare.layers
    assert proposal.may_spare == {("hdmi-1", each.asset_id) for each in FORTY[:5]}


@pytest.mark.parametrize("gone", ["out of its Sources", "never shown", "no longer fits", "copy lost",
                                  "a video", "not in the library"])
def test_a_photo_its_scene_would_not_show_now_is_no_spare(gone):
    """Each is judged again in every pass, as it is now."""
    other = {"no longer fits": candidate("p3", width=1920, height=1080),
             "copy lost": candidate("p3", prepared=False),
             "a video": candidate("p3", kind="video")}.get(gone, candidate("p3", captured=3))
    known = {each.asset_id: each for each in (*FORTY[:3], other, FORTY[4])}
    if gone == "not in the library":
        del known["p3"]
    options = {"spares": SpareSource(shown={("left", "scene"): ("p3", "p4")}, candidates=known)}
    if gone == "never shown":
        options["actions"] = WallActions(never={"p3": NeverListed(entry_id=uuid4(), listed_at=0)})
    assets = FORTY[:3] + FORTY[4:] if gone == "out of its Sources" else FORTY
    assert _spares(_hourly((), assets=assets, **options)) == [FORTY[4].variant.asset_id]


def test_a_wall_that_needs_all_its_photos_lists_no_spare():
    """A photo a minute from sixty photos puts them all on the wall within the hour: a photo held for
    an outage would be missed by another Frame. Mutation probe: give each segment every spare."""
    sixty = tuple(candidate(f"p{n}", captured=n) for n in range(60))
    assert _spares(_hourly(["p1", "p2"], assets=sixty, now=0.0, cycle=60)) == []
    assert _spares(_hourly(["p1", "p2"], assets=sixty)) != []


def test_a_pool_is_shared_by_the_frames_that_draw_on_it():
    """Two Frames of one pool split its share, and no photo is in both lists."""
    shown = [f"p{n}" for n in range(20)]
    one, two = _hourly(shown, assets=FORTY), _hourly(shown, assets=FORTY, frames=("left", "right"))
    assert len(_spares(one)) == (40 - 2) // 4
    assert [len(each.spares) for each in two.continuations] == [(40 - 4) // 4 // 2] * 2
    assert len(set(_spares(two))) == len(_spares(two))


def test_a_spare_read_that_fails_leaves_the_frame_its_plan_and_its_continuation(monkeypatch):
    """Mutation probe: drop the try/except in `_with_spares` (the pass raises)."""
    def failing(*_args, **_options):
        raise RuntimeError("lost")
    monkeypatch.setattr(PoolLines, "fitting", failing)
    proposal = _hourly(["p1"], assets=FORTY)
    assert proposal.layers and proposal.continuations and _spares(proposal) == []


def test_each_frame_of_a_scene_is_judged_by_its_own_sources():
    """A Scene gives each Frame its Sources: what the left one showed is no spare once it draws on
    another, whatever the right one draws on. Mutation probe: look a Run's turn up without its
    Frame."""
    others = tuple(candidate(f"q{n}", captured=n) for n in range(40))
    bindings = {"player-one": (binding("left", "hdmi-1"), binding("right", "hdmi-2"))}
    instance = runtime(cycle=3600, contributions=(
        Contribution(target="frame:left", source_refs=("holiday:1",)),
        Contribution(target="frame:right", source_refs=("garden:1",))))
    proposal = project(
        instance, 1800, bindings_by_player=bindings, settings=FitSettings(),
        frame_outputs=full_screen(bindings), authored_candidates={}, locked_assignments={},
        lines=PoolLines({"holiday:1": pool("holiday:1", *FORTY), "garden:1": pool("garden:1", *others)}),
        history=WallHistory(), horizon_seconds=300, plan_seconds=3600, spares=SpareSource(
            shown={("left", "scene"): ("p1", "q1"), ("right", "scene"): ("p2", "q2")},
            candidates={each.asset_id: each for each in (*FORTY, *others)})).for_player("player-one")
    assert {each.output_id: [spare.variant.asset_id for spare in each.spares]
            for each in proposal.continuations} == {
                "hdmi-1": [FORTY[1].variant.asset_id], "hdmi-2": [others[2].variant.asset_id]}


def test_a_show_over_the_default_scene_gives_two_continuations_one_after_the_other():
    """B4: the Show's continuation runs to its end (`until`, the next known change), the
    Default Scene's from there with no known end."""
    instance = Runtime(house=UTC_HOUSE)
    for scene_id, extra in (("calm", {"loop": True}), ("show", {"loop": True, "duration_seconds": 60})):
        instance.set_scene(Scene(scene_id=scene_id, cycle_seconds=10, selection=SceneSelection(),
                                 contributions=(Contribution(target="frame:left",
                                                             source_refs=("holiday:1",)),),
                                 **extra))
    instance.set_default_scene("calm", 0)
    instance.activate("show", "show-now", 0, priority=0)
    projection = _continued(instance, assets=[candidate(f"p{n}", captured=n) for n in range(12)])
    show, calm = projection.for_player("player-one").continuations
    assert (show.start, show.until) == (30, 60) and (calm.start, calm.until) == (60, None)
    assert show.run_id != calm.run_id


def test_a_show_starting_inside_the_default_scenes_continuation_ends_it_there():
    """B4, `_segment`: a Run of greater precedence that starts to show inside a continuation's
    span is its `until`, so the Frame never plays on past a Show's start. Mutation probe: ignore
    later Runs of greater precedence when finding `until`."""
    instance = Runtime(house=UTC_HOUSE)
    for scene_id, cycle in (("calm", 7), ("show", 10)):
        instance.set_scene(Scene(scene_id=scene_id, cycle_seconds=cycle, loop=True,
                                 selection=SceneSelection(),
                                 contributions=(Contribution(target="frame:left",
                                                             source_refs=("holiday:1",)),)))
    instance.set_default_scene("calm", 0)
    instance.create_program(window_program("later", "show", 60, 120), 0)
    projection = _continued(instance, assets=[candidate(f"p{n}", captured=n) for n in range(12)])
    calm = projection.for_player("player-one").continuations[0]
    assert calm.until == 60


def test_one_outputs_segments_play_one_after_the_other():
    """B4, `_in_turn`: on one Output a segment starting inside an earlier one's span is dropped,
    and one whose cross-fade lead reaches into it starts at its `until` with its lead and fades cut
    to fit. Mutation probes: keep the overlapping segment; keep the full lead."""
    from central.planner import _in_turn
    from central.wall_plan.continuation import ContinuationSegment, ListedPhoto

    def segment(run, start, until, lead=0.0, fade=0.0):
        return ContinuationSegment(
            player_id="p", frame_id="f", output_id="o", run_id=run, start=start, seconds=10,
            lead=lead, fade_in=fade, fade_out=0, until=until,
            candidates=(ListedPhoto(assignment_id=f"{run}-a", asset_id="a"),))

    first = segment("show", 30, 60)
    inside = segment("other", 50, 90)
    leading = segment("calm", 61, None, lead=3, fade=3)
    kept = _in_turn([leading, inside, first])
    assert [s.run_id for s in kept] == ["show", "calm"]
    assert (kept[1].start, kept[1].lead) == (61, 1)
    assert kept[1].fade_in + kept[1].fade_out <= kept[1].seconds + kept[1].lead


def test_a_listed_photo_its_layer_keeps_is_listed_as_kept(monkeypatch):
    """Decision 0032: a candidate whose layer keeps its photo after its end ("keep_this_photo") is
    listed as kept, so its hold and list span are open-ended (central/wall_plan/continuation.py).
    Mutation probe: list every candidate as not kept."""
    seen = []
    real = planner_module.continuation_lists

    def capture(segments, **kwargs):
        seen.extend(segments)
        return real(segments, **kwargs)

    monkeypatch.setattr(planner_module, "continuation_lists", capture)
    kept = runtime(contributions=(Contribution(target="frame:left", source_refs=("holiday:1",),
                                               after_end="keep_this_photo"),))
    _continued(kept, assets=[candidate(f"p{n}", captured=n) for n in range(6)])
    assert seen and all(photo.kept for s in seen for photo in s.candidates)
    seen.clear()
    _continued(runtime(), assets=[candidate(f"p{n}", captured=n) for n in range(6)])
    assert seen and not any(photo.kept for s in seen for photo in s.candidates)


def test_a_lock_offered_before_grants_existed_is_kept_and_takes_the_grant():
    """Decision 0032: a lock written by the release before `awaits_grant` reads False; it is no
    stale authority (the field is revisable), and the layer takes today's value. Mutation probe:
    take `awaits_grant` out of REVISABLE."""
    offered = layers(propose(runtime(), now=0, horizon=5))[0]
    assert offered.awaits_grant
    old = offered.model_copy(update={"awaits_grant": False})
    revised = propose(runtime(), now=1, horizon=5, locks={offered.assignment_id: old})
    assert layers(revised)[0] == offered
    assert not [d for d in revised.diagnostics if d.code == "lock_stale_authority"]
