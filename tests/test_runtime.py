import json
import math
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from support.house_time import UTC_HOUSE, daily

from central.runtime import (
    OPERATOR_HISTORY_SECONDS,
    Child,
    Contribution,
    Program,
    ProgramDraft,
    ProgramRefused,
    RecordingActuator,
    Runtime,
    RuntimeConflict,
    RuntimeView,
    RunView,
    Scene,
    SceneWriteRefused,
    Transition,
)
from central.wall_plan.selection import SceneSelection
from contracts.house_time import HouseTime
from contracts.models import Layer


def media(target="frame:left", source="holiday:v1", **kwargs):
    return Contribution(target=target, source_refs=(source,), **kwargs)


def lamp(start=0, end=1):
    return Contribution(target="actuator:lamp", kind="actuator", ramp_from=start, ramp_to=end)


def get_run(view, run_id):
    return next(run for run in view.runs if run.run_id == run_id)


def hm(minutes):
    """Minutes after midnight on the house clock, as "HH:MM"."""
    return f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}"


def program(program_id, scene_id, start, end, *, priority="normal", days=None):
    """A Program "every day, `start` to `end`" (minutes after midnight, UTC house)."""
    when = daily(hm(start), hm(end)) if days is None else daily(hm(start), hm(end), days)
    return Program(program_id=program_id, name=program_id, scene_id=scene_id, when=when, priority=priority)


def schedule(runtime, program_id, scene_id, start, end, *, now=None, priority="normal"):
    """Create `program(...)` at `now` (default: the Runtime's now, else 0, the tests' origin:
    1970-01-01 00:00 UTC). Its windows are admitted from `now` on."""
    created = runtime._state.now if now is None and runtime._state.now is not None else (now or 0.0)
    return runtime.create_program(program(program_id, scene_id, start, end, priority=priority), created)


def test_frame_references_include_nested_outro_and_upcoming_program_context():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="parent", children=(Child(scene=Scene(
            scene_id="child", outro_seconds=5,
            outro_contributions=(media("frame:portrait"),),
        )),),
    ))
    schedule(runtime, "upcoming", "parent", 600, 610)       # a repeating Program always refers
    refs = runtime.frame_references("portrait", now=1000)
    assert refs == {
        "scene_ids": ("parent",), "program_ids": ("upcoming",),
        "queued_activation_ids": (), "run_ids": (),
    }


def test_frame_references_keep_queued_snapshot_but_ignore_terminal_run_history():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="show", loop=True, cycle_seconds=100,
                            contributions=(media("frame:elsewhere"),)))
    admission = runtime.activate("show", "active", 1000)
    # Repeats judge per Frame (decision 0036, slice 3): it waits because it shares "elsewhere".
    runtime.set_scene(Scene(scene_id="show", revision=2, loop=True, cycle_seconds=100,
                            contributions=(media("frame:portrait"), media("frame:elsewhere"))))
    runtime.activate("show", "queued", 1000, repeat="queue", expires_at=1050)
    runtime.set_scene(Scene(scene_id="show", revision=3, loop=True, cycle_seconds=100,
                            contributions=(media("frame:elsewhere"),)))
    assert runtime.frame_references("portrait", now=1000) == {
        "scene_ids": (), "program_ids": (),
        "queued_activation_ids": ("queued",), "run_ids": (),
    }

    runtime.cancel(admission.run_id, 1000)
    runtime.set_scene(Scene(scene_id="show", revision=4))
    # The cancelled Run is history; only the queued one, admitted now, refers to "elsewhere".
    assert runtime.frame_references("elsewhere", now=1000) == {
        "scene_ids": (), "program_ids": (),
        "queued_activation_ids": (), "run_ids": (runtime._state.admissions["queued"].run_id,),
    }


def test_frame_references_project_expired_queue_without_mutating_runtime():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="show", loop=True,
                            contributions=(media("frame:portrait"),)))
    active_run_id = runtime.activate("show", "active", 1000).run_id
    runtime.set_scene(Scene(scene_id="show", revision=2,
                            contributions=(media("frame:elsewhere"),)))
    runtime.activate("show", "queued", 1000, repeat="queue", expires_at=1010)
    before = runtime.export_state()

    refs = runtime.frame_references("portrait", now=1011)
    assert refs == {
        "scene_ids": (), "program_ids": (),
        "queued_activation_ids": (),
        "run_ids": (active_run_id,),
    }
    assert runtime.export_state() == before


def test_frame_references_project_logically_ended_run_without_mutating_runtime():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="show", duration_seconds=5,
                            contributions=(media("frame:portrait"),)))
    runtime.activate("show", "active", 1000)
    runtime.set_scene(Scene(scene_id="show", revision=2,
                            contributions=(media("frame:elsewhere"),)))
    before = runtime.export_state()

    assert runtime.frame_references("portrait", now=1031) == {
        "scene_ids": (), "program_ids": (),
        "queued_activation_ids": (), "run_ids": (),
    }
    assert runtime.export_state() == before


def test_calendar_boundary_projection_overlay_and_current_reveal():
    midnight = datetime(2027, 1, 1, tzinfo=UTC).timestamp()
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="december", loop=True, cycle_seconds=2400,
        contributions=(media(), lamp()),
    ))
    runtime.set_scene(Scene(
        scene_id="january", loop=True, cycle_seconds=3600,
        contributions=(media(source="january:v1"), lamp()),
    ))
    portraits = Scene(
        scene_id="portraits", cycle_seconds=1800,
        contributions=(
            Contribution(target="frame:left", asset_refs=("left-portrait",), role="left-speaker"),
            Contribution(target="frame:right", asset_refs=("right-portrait",), role="right-speaker"),
        ),
    )
    runtime.set_scene(Scene(
        scene_id="overlay", cycle_seconds=1800,
        children=(Child(scene=portraits),),
        contributions=(lamp(0.8, 0.8), Contribution(target="frame:surround", kind="black")),
    ))
    # 23:10 to midnight (crossing into the next day), then midnight to 05:00.
    schedule(runtime, "dec", "december", 23 * 60 + 10, 0, now=midnight - 3600)
    schedule(runtime, "jan", "january", 0, 300, now=midnight - 3600)
    initial = runtime.advance(midnight - 600)
    december = initial.for_target("frame:left").run_id
    adapter = RecordingActuator()
    adapter.apply(initial, now=midnight - 600, authorized_run_ids={december})
    overlay = runtime.activate("overlay", "manual-overlay", midnight - 600, priority=10).run_id
    before = runtime.export_state()
    before_records = tuple(adapter.records)
    projected = runtime.project(midnight + 1500)
    assert runtime.export_state() == before
    assert tuple(adapter.records) == before_records
    with pytest.raises(ValueError, match="current instant"):
        adapter.apply(projected, now=midnight - 600,
                      authorized_run_ids={run.run_id for run in projected.runs})
    assert tuple(adapter.records) == before_records
    assert projected.for_target("frame:left").scene_id == "january"
    assert projected.for_target("frame:left").cycle_position == 1500
    assert projected.for_target("actuator:lamp").actuator_value == pytest.approx(25 / 60)
    still_covered = runtime.advance(midnight + 600)
    assert get_run(still_covered, december).phase == "body"  # outgoing cycle ends at +30 min
    assert get_run(still_covered, overlay).phase == "body"
    assert still_covered.for_target("frame:left").role == "left-speaker"
    assert still_covered.for_target("frame:left").asset_refs == ("left-portrait",)
    assert still_covered.for_target("frame:right").role == "right-speaker"
    assert still_covered.for_target("frame:right").asset_refs == ("right-portrait",)
    assert still_covered.for_target("frame:surround").kind == "black"
    assert still_covered.for_target("actuator:lamp").actuator_value == 0.8
    adapter.apply(still_covered, now=midnight + 600,
                  authorized_run_ids={run.run_id for run in still_covered.runs})
    assert adapter.records[-1].run_id == overlay
    assert adapter.records[-1].value == 0.8
    reveal = runtime.advance(midnight + 1500)
    assert reveal == projected
    january = reveal.for_target("frame:left").run_id
    adapter.apply(reveal, now=midnight + 1500,
                  authorized_run_ids={run.run_id for run in reveal.runs})
    assert [record.run_id for record in adapter.records] == [december, overlay, january]
    assert [record.at - midnight for record in adapter.records] == [-600, 600, 1500]
    assert [record.value for record in adapter.records] == pytest.approx([0, 0.8, 25 / 60])


@pytest.mark.parametrize("cover_lamp", [False, True])
def test_recording_actuator_only_current_winner_without_hidden_replay(cover_lamp):
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="background", cycle_seconds=100, contributions=(media(), lamp()),
    ))
    runtime.set_scene(Scene(
        scene_id="cover", cycle_seconds=20,
        contributions=(Contribution(target="frame:left", kind="black"),)
        + ((lamp(0.8, 0.8),) if cover_lamp else ()),
    ))
    background = runtime.activate("background", "bg", 0).run_id
    adapter = RecordingActuator()
    adapter.apply(runtime.advance(10), now=10, authorized_run_ids={background})
    overlay = runtime.activate("cover", "cover", 10, priority=10).run_id
    view = runtime.advance(20)
    adapter.apply(view, now=20, authorized_run_ids={background, overlay})
    assert adapter.records[-1].value == pytest.approx(0.8 if cover_lamp else 0.2)
    before = list(adapter.records)
    future = runtime.project(40)
    assert adapter.records == before
    with pytest.raises(ValueError, match="current instant"):
        adapter.apply(future, now=20, authorized_run_ids={background})
    adapter.apply(runtime.advance(40), now=40, authorized_run_ids={background})
    assert [r.value for r in adapter.records] == pytest.approx(
        [0.1, 0.8 if cover_lamp else 0.2, 0.4]
    )
    assert adapter.apply(runtime.advance(40), now=40, authorized_run_ids={background}) == ()
    adapter.apply(runtime.advance(50), now=50, authorized_run_ids=set())
    assert adapter.records[-1].at == 40


def test_delayed_child_union_does_not_issue_early_dark_or_move_roles():
    child = Scene(scene_id="child", cycle_seconds=5, contributions=(
        Contribution(target="frame:right", asset_refs=("right-only",), role="right-speaker"),
    ))
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="background", cycle_seconds=100, contributions=(
        media("frame:right"),
    )))
    runtime.set_scene(Scene(scene_id="parent", cycle_seconds=20, children=(
        Child(scene=child, delay_seconds=10),
    )))
    runtime.activate("background", "bg", 0)
    parent = runtime.activate("parent", "parent", 0, priority=10).run_id
    view = runtime.advance(5)
    assert "frame:right" in get_run(view, parent).participants
    assert view.for_target("frame:right").scene_id == "background"
    assert not get_run(view, parent).children
    child_intent = runtime.advance(12).for_target("frame:right")
    assert child_intent.scene_id == "child"
    assert child_intent.role == "right-speaker"
    assert child_intent.target == "frame:right"
    assert child_intent.interval_start == 10
    assert child_intent.cycle_position == 2


def test_natural_finish_stops_unstarted_children_and_waits_current_work_then_outro():
    current = Scene(scene_id="current", cycle_seconds=720, loop=True, contributions=(media(),))
    future = Scene(scene_id="future", cycle_seconds=180, contributions=(media("frame:future"),))
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="parent", cycle_seconds=600, loop=True,
        children=(Child(scene=current, delay_seconds=120), Child(scene=future, delay_seconds=480)),
        outro_seconds=180, outro_contributions=(Contribution(target="frame:left", kind="black"),),
    ))
    schedule(runtime, "window", "parent", 0, 5)
    runtime.advance(0)
    baseline = runtime.export_state()
    future_view = runtime.project(60000)
    assert runtime.export_state() == baseline
    assert all(r.phase == "completed" for r in future_view.runs)
    at_expiry = runtime.advance(300)
    root = next(r for r in at_expiry.runs if r.parent_id is None)
    assert root.finish_requested_at == 300
    assert len(root.children) == 1
    assert runtime.advance(660).for_target("frame:left").scene_id == "current"
    assert runtime.advance(840).for_target("frame:left").kind == "black"
    final = runtime.advance(1020)
    assert get_run(final, root.run_id).ended_at == 1020
    assert final.contributions == ()
    assert all(r.scene_id != "future" for r in final.runs)


def test_cancel_is_downward_and_skips_outro():
    grandchild = Scene(scene_id="grandchild", cycle_seconds=50, contributions=(media(),))
    child = Scene(scene_id="child", cycle_seconds=50, children=(Child(scene=grandchild),))
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="parent", cycle_seconds=100, children=(Child(scene=child),),
        outro_seconds=10, outro_contributions=(Contribution(target="frame:left", kind="black"),),
    ))
    root = runtime.activate("parent", "parent", 0).run_id
    child_run = get_run(runtime.advance(2), root).children[0]
    view = runtime.cancel(child_run, 2)
    assert get_run(view, root).phase == "body"
    assert get_run(view, root).children == ()
    assert len(view.runs) == 1
    final = runtime.cancel(root, 3)
    assert get_run(final, root).phase == "cancelled"
    assert final.contributions == ()


def test_a_scene_save_must_move_past_the_stored_revision():
    """A save built from an older copy never silently replaces a newer Scene (slice 3
    §13); an identical retry is idempotent. Mutation probe: drop the guard."""
    runtime = Runtime(house=UTC_HOUSE)
    stored = Scene(scene_id="scene", revision=2, cycle_seconds=10, contributions=(media(),))
    runtime.set_scene(stored)
    for stale in (stored.model_copy(update={"cycle_seconds": 45}),
                  stored.model_copy(update={"revision": 1})):
        with pytest.raises(SceneWriteRefused, match="changed") as raised:
            runtime.set_scene(stale)
        assert raised.value.current == stored
        assert runtime.export_state()["scenes"]["scene"]["cycle_seconds"] == 10
    runtime.set_scene(Scene.model_validate(stored.model_dump(mode="json")))  # a retry
    runtime.set_scene(stored.model_copy(update={"revision": 3, "cycle_seconds": 45}))
    assert runtime.export_state()["scenes"]["scene"]["revision"] == 3


def test_tree_edits_adopt_only_on_next_root_including_delayed_child():
    child_v1 = Scene(scene_id="child", revision=1, cycle_seconds=10, contributions=(media(),))
    root_v1 = Scene(scene_id="root", cycle_seconds=20, children=(Child(
        scene=child_v1, delay_seconds=5,
    ),))
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(root_v1)
    original = runtime.activate("root", "one", 0).run_id
    child_v2 = child_v1.model_copy(update={"revision": 2, "contributions": (media(source="new:v2"),)})
    root_v2 = root_v1.model_copy(update={"revision": 2, "children": (Child(scene=child_v2),)})
    runtime.set_scene(root_v2)
    assert runtime.advance(7).for_target("frame:left").scene_revision == 1
    runtime.cancel(original, 7)
    runtime.activate("root", "two", 7)
    assert runtime.advance(7).for_target("frame:left").source_refs == ("new:v2",)
    with pytest.raises(ValidationError):
        root_v1.revision = 9


def test_repeat_idempotency_restart_queue_capacity_and_expiry():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=10, contributions=(media(),)))
    first = runtime.activate("scene", "first", 0)
    assert runtime.activate("scene", "first", 1) == first
    ignored = runtime.activate("scene", "ignored", 1)
    assert ignored.status == "ignored" and ignored.run_id == first.run_id
    queued = runtime.activate("scene", "queued", 1, repeat="queue", expires_at=30)
    assert queued.status == "queued"
    expired = runtime.activate("scene", "expired", 1, repeat="queue", expires_at=3)
    assert expired.status == "queued"
    for index in range(14):
        assert runtime.activate(
            "scene", f"queue-{index}", 1, repeat="queue", expires_at=2
        ).status == "queued"
    assert runtime.activate("scene", "full", 1, repeat="queue", expires_at=4).reason == "queue_full"
    runtime.advance(10)
    assert runtime.activate("scene", "expired", 10).status == "expired"
    admitted = runtime.activate("scene", "queued", 10)
    assert admitted.status == "admitted"
    assert get_run(runtime.advance(10), admitted.run_id).started_at == 10
    restart = runtime.activate("scene", "restart", 12, repeat="restart")
    view = runtime.advance(12)
    assert get_run(view, admitted.run_id).phase == "cancelled"
    assert get_run(view, restart.run_id).started_at == 12


def test_protection_reserves_delayed_frames_force_explicit_actuators_independent():
    runtime = Runtime(house=UTC_HOUSE)
    child = Scene(scene_id="later", cycle_seconds=5, contributions=(media("frame:right"),))
    runtime.set_scene(Scene(
        scene_id="protected", cycle_seconds=30, protect_frames=True,
        children=(Child(scene=child, delay_seconds=10),), contributions=(lamp(),),
    ))
    runtime.set_scene(Scene(scene_id="incoming", cycle_seconds=10, contributions=(media("frame:right"),)))
    runtime.set_scene(Scene(scene_id="lighting", cycle_seconds=10, contributions=(lamp(1, 1),)))
    runtime.activate("protected", "p", 0)
    assert runtime.activate("incoming", "manual", 1, priority=100).reason == "protected_frames"
    assert runtime.activate("lighting", "light", 1, priority=10).status == "admitted"
    assert runtime.activate("incoming", "forced", 1, priority=100, force=True).status == "admitted"
    assert runtime.advance(1).for_target("frame:right").scene_id == "incoming"


def test_serialization_restart_no_duplicate_and_projection_equals_current():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="long", cycle_seconds=600, loop=True, contributions=(media(),)))
    schedule(runtime, "long", "long", 0, 100)
    current = runtime.advance(300)
    restored = Runtime.restore(json.loads(json.dumps(runtime.export_state())), house=UTC_HOUSE)
    projected = runtime.project(2220)
    assert restored.advance(2220) == projected
    assert restored.advance(2220) == runtime.advance(2220)
    assert len(restored.export_state()["admissions"]) == 1
    assert current.for_target("frame:left").run_id == projected.for_target("frame:left").run_id
    assert projected.for_target("frame:left").cycle_position == 420
    assert projected.for_target("frame:left").logical_position == 2220


def test_same_scene_program_successor_and_missed_window_are_explicit():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=1200, loop=True, contributions=(media(),)))
    schedule(runtime, "z-outgoing", "bg", 0, 15)
    schedule(runtime, "a-successor", "bg", 15, 30)
    first = runtime.advance(600).for_target("frame:left")
    at_boundary = runtime.advance(900)
    successor = at_boundary.for_target("frame:left")
    assert successor.run_id != first.run_id
    assert successor.logical_origin == 900
    assert get_run(at_boundary, first.run_id).phase == "body"
    assert successor.root_order > first.root_order
    # A window wholly missed between two advances is skipped: no Run, no admission.
    skipped = Runtime(house=UTC_HOUSE)
    skipped.set_scene(Scene(scene_id="bg", cycle_seconds=1200, contributions=(media(),)))
    schedule(skipped, "missed", "bg", 1, 10)
    assert skipped.advance(1200).contributions == ()
    assert skipped.export_state()["admissions"] == {}


def test_opacity_distinguishes_black_from_dissolve_and_keeps_underlying_layers():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=100, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="black", cycle_seconds=20, contributions=(
        Contribution(target="frame:left", kind="black"),
    ), transition=Transition(style="cross_fade", seconds=10)))
    runtime.activate("bg", "bg", 0)
    runtime.activate("black", "black", 0, priority=10)
    assert runtime.advance(10).for_target("frame:left").opacity == 1
    fading = runtime.advance(15)
    assert fading.for_target("frame:left").kind == "black"
    assert fading.for_target("frame:left").opacity == 0.5
    assert len([i for i in fading.contributions if i.target == "frame:left"]) == 2
    assert runtime.advance(20).for_target("frame:left").kind == "media"


def test_long_run_leaf_catchup_has_bounded_state():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="month", cycle_seconds=30, loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="daily", cycle_seconds=30, contributions=(media("frame:right"),)))
    runtime.activate("month", "month", 0)
    schedule(runtime, "daily", "daily", 600, 601)      # a window each day bounds each catch-up step
    intent = runtime.advance(2500001).for_target("frame:left")
    assert intent.cycle_index == 83333
    assert intent.cycle_position == 11
    assert len(runtime.export_state()["runs"]) == 1


@pytest.mark.parametrize("definition", [
    {"target": "untyped"},
    {"target": "frame:left", "kind": "actuator"},
    {"target": "actuator:lamp", "kind": "black"},
    {"target": "frame:left", "kind": "media"},
    {"target": "frame:left", "kind": "black", "opacity": float("nan")},
])
def test_invalid_contributions_rejected(definition):
    with pytest.raises(ValidationError):
        Contribution(**definition)


def test_nonfinite_time_and_backwards_clock_rejected():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.advance(10)
    for invalid in (9, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            runtime.advance(invalid)


def test_explicit_finish_at_exact_boundary_does_not_start_next_cycle():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=10, loop=True, contributions=(media(),)))
    root = runtime.activate("bg", "bg", 0).run_id
    final = runtime.finish(root, 10)
    assert get_run(final, root).ended_at == 10
    assert final.contributions == ()


def test_explicit_finish_future_instant_allows_earlier_delayed_child():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="root", cycle_seconds=10, loop=True,
        children=(Child(
            scene=Scene(scene_id="child", cycle_seconds=20, contributions=(media(),)),
            delay_seconds=3,
        ),),
    ))
    root = runtime.activate("root", "root", 0).run_id
    view = runtime.finish(root, 8)
    assert view.for_target("frame:left").scene_id == "child"
    assert view.for_target("frame:left").interval_start == 3
    assert get_run(runtime.advance(23), root).ended_at == 23


def test_a_show_now_s_end_ends_its_children_with_it():
    """A Show now's chosen end ends the Run's children with it: the child launched at 3 s plays
    until the end at 8 s, never its 20 s turn. Mutation probe: let a child Run keep no end of its
    own (`_admit` without the parent's `ends_at`) -> the child plays to 23 s and the root ends then."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="root", cycle_seconds=10, loop=True,
        children=(Child(
            scene=Scene(scene_id="child", cycle_seconds=20, contributions=(media(),)),
            delay_seconds=3,
        ),),
    ))
    root = runtime.activate("root", "root", 0, ends_at=8).run_id
    playing = runtime.advance(5).for_target("frame:left")
    assert (playing.scene_id, playing.interval_start, playing.interval_end) == ("child", 3, 8)
    view = runtime.advance(9)
    assert view.for_target("frame:left") is None
    assert get_run(view, root).ended_at == 8


@pytest.mark.parametrize("with_child", [False, True])
def test_protected_ownership_releases_before_successor_at_exact_boundary(with_child):
    runtime = Runtime(house=UTC_HOUSE)
    protected_child = Scene(scene_id="child", cycle_seconds=600, contributions=(media(),))
    runtime.set_scene(Scene(
        scene_id="protected", cycle_seconds=600, protect_frames=True,
        contributions=() if with_child else (media(),),
        children=(Child(scene=protected_child),) if with_child else (),
    ))
    runtime.set_scene(Scene(scene_id="successor", cycle_seconds=600, contributions=(media(),)))
    runtime.activate("protected", "protected", 0)
    schedule(runtime, "next", "successor", 10, 20)
    assert runtime.advance(600).for_target("frame:left").scene_id == "successor"


def test_a_save_keeps_the_playing_windows_end_and_removal_finishes_it():
    """R10: a save mid-window never rewrites the admitted Run (it keeps its snapshot end); the next
    window follows the new rule. Removal finishes the Program's Run gracefully."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=600, loop=True, contributions=(media(),)))
    created = schedule(runtime, "schedule", "bg", 0, 100)
    original = runtime.advance(300).for_target("frame:left").run_id
    saved = runtime.save_program(created, ProgramDraft(
        name="schedule", scene_id="bg", when=daily(hm(5), hm(100))), 360)
    assert saved.revision == 2
    assert runtime._state.runs[original].program_ends_at == 6000
    assert runtime.advance(420).for_target("frame:left").run_id == original
    removed = runtime.remove_program("schedule", 2, 540)
    assert get_run(removed, original).finish_requested_at == 540
    assert get_run(runtime.advance(600), original).ended_at == 600
    assert runtime.advance(86400 + 300).contributions == ()     # forgotten: no next window


def test_save_and_apply_now_replaces_its_own_protecting_run():
    """Save and apply now leaves the Program's own playing Runs out of the protection check: a
    Schedule whose Scene protects its Frames is still replaced at once.

    Mutation probe: no exclusion in `save_program_and_apply_now` -> the new window is refused."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guarded", cycle_seconds=600, loop=True, protect_frames=True,
                            contributions=(media(),)))
    created = schedule(runtime, "schedule", "guarded", 0, 100)
    original = runtime.advance(300).for_target("frame:left").run_id
    saved = runtime.save_program_and_apply_now(created, ProgramDraft(
        name="schedule", scene_id="guarded", when=daily(hm(1), hm(90))), 360)
    identity = saved.window_id(60)
    assert runtime._state.admissions[identity].status == "admitted"
    view = runtime.advance(400)
    assert view.for_target("frame:left").run_id == runtime._state.admissions[identity].run_id
    assert get_run(view, original).finish_requested_at == 360


def test_save_and_apply_now_is_refused_by_another_protecting_run():
    """Another live Run that protects the Frames refuses the covering window (recorded, with
    the Run that refused it); the Program's own Run keeps playing (design rule 3 of the
    cross-fade delivery: Save and apply now never stops a Scene; it finishes only once its
    successor is admitted).

    Mutation probes: never refuse in `save_program_and_apply_now` -> the window is admitted;
    finish before admitting -> the Program's own Run finishes."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=600, loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="guard", cycle_seconds=600, loop=True, protect_frames=True,
                            contributions=(media(),)))
    created = schedule(runtime, "schedule", "bg", 0, 100)
    runtime.advance(300)
    guard = runtime.activate("guard", "guard-act", 330, priority=5).run_id
    saved = runtime.save_program_and_apply_now(created, ProgramDraft(
        name="schedule", scene_id="bg", when=daily(hm(1), hm(90))), 360)
    refused = runtime._state.admissions[saved.window_id(60)]
    assert (refused.status, refused.reason, refused.blocking_run_id) == (
        "rejected", "protected_frames", guard)
    assert runtime.advance(400).for_target("frame:left").run_id == guard
    (own,) = [run for run in runtime._state.runs.values() if run.program_id == "schedule"]
    assert own.active and own.finish_requested_at is None and own.scheduled_finish_at is None


def test_save_and_apply_now_with_no_window_covering_now_finishes_the_playing_run():
    """Save and apply now moving the Schedule's window off the current time: nothing replaces its
    playing Run, which finishes gracefully at once (the new rule applies now).

    Mutation probe: never finish them in `_admit_covering` -> the old window plays on to 01:40."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=600, loop=True, contributions=(media(),)))
    created = schedule(runtime, "schedule", "bg", 0, 100)
    original = runtime.advance(300).for_target("frame:left").run_id
    saved = runtime.save_program_and_apply_now(created, ProgramDraft(
        name="schedule", scene_id="bg", when=daily(hm(10), hm(90))), 360)
    assert not any(identity.startswith(saved.window_prefix) for identity in runtime._state.admissions)
    assert get_run(runtime.advance(360), original).finish_requested_at == 360
    assert get_run(runtime.advance(600), original).ended_at == 600     # its turn played out


def test_programs_refuse_without_storing_and_compare_the_expected_program():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=600, loop=True, contributions=(media(),)))
    with pytest.raises(ProgramRefused) as raised:
        runtime.create_program(program("p", "missing-scene", 0, 10), 0)
    assert raised.value.code == "unknown-scene"
    no_days = Program(program_id="p", name="p", scene_id="scene",
                      when=daily(hm(0), hm(10), days=()))
    with pytest.raises(ProgramRefused) as raised:
        runtime.create_program(no_days, 0)
    assert raised.value.code == "no-days"
    with pytest.raises(ValueError):
        runtime.create_program(program("p", "scene", 0, 10).model_copy(update={"revision": 2}), 0)
    assert runtime.export_state()["programs"] == {}

    created = schedule(runtime, "p", "scene", 600, 610)
    assert runtime.create_program(created, 0) == created                     # an idempotent retry
    with pytest.raises(ProgramRefused) as raised:
        runtime.create_program(program("p", "scene", 0, 10), 0)
    assert (raised.value.code, raised.value.current) == ("changed", created)

    draft = ProgramDraft(name="later", scene_id="scene", when=daily(hm(700), hm(710)))
    saved = runtime.save_program(created, draft, 10)
    assert runtime.save_program(created, draft, 11) == saved                 # a retry of the same save
    with pytest.raises(ProgramRefused) as raised:
        runtime.save_program(created, draft.model_copy(update={"name": "other"}), 12)
    assert (raised.value.code, raised.value.current) == ("changed", saved)
    with pytest.raises(ProgramRefused) as raised:
        runtime.save_program(created.model_copy(update={"program_id": "gone"}), draft, 12)
    assert raised.value.code == "missing"
    with pytest.raises(ProgramRefused) as raised:
        runtime.remove_program("p", 1, 12)
    assert (raised.value.code, raised.value.current) == ("changed", saved)


def test_a_window_already_started_at_create_plays_at_once_for_the_rest_of_it():
    """Owner, 2026-10-12: "Start right away, for the rest of tonight's window". An earlier window
    is never admitted backdated; the next day's window follows."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=600, loop=True, contributions=(media(),)))
    runtime.advance(6000)
    created = schedule(runtime, "tonight", "scene", 0, 120)     # 00:00 to 02:00; now is 01:40
    (root,) = runtime.advance(6600).runs
    assert (root.started_at, root.activation_id) == (6000, created.window_id(0))
    assert runtime.export_state()["runs"][root.run_id]["program_ends_at"] == 7200
    assert get_run(runtime.advance(7300), root.run_id).ended_at == 7200
    tomorrow = runtime.advance(86400 + 60)                # the next window starts it
    assert tomorrow.for_target("frame:left").logical_origin == 86400


def test_remove_program_finishes_its_runs_and_admits_no_window_starting_then():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="bg", cycle_seconds=6000, loop=True, contributions=(media(),)))
    created = schedule(runtime, "p", "bg", 10, 200)
    runtime.advance(600)
    view = runtime.remove_program("p", created.revision, 900)
    root = next(r for r in view.runs if r.parent_id is None)
    assert root.started_at == 600
    assert root.finish_requested_at == 900
    assert get_run(runtime.advance(6600), root.run_id).ended_at == 6600
    future = schedule(runtime, "future", "bg", 120, 200)
    runtime.remove_program("future", future.revision, 86400 + 7200)
    assert len(runtime.export_state()["admissions"]) == 1


def test_external_activation_ids_cannot_alias_child_or_program_identity():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="parent", cycle_seconds=20, children=(Child(
        scene=Scene(scene_id="child", cycle_seconds=10, contributions=(media(),)),
    ),)))
    runtime.set_scene(Scene(scene_id="other", cycle_seconds=5, contributions=(media("frame:other"),)))
    parent = runtime.activate("parent", "external", 0).run_id
    child = get_run(runtime.advance(0), parent).children[0]
    attempted_alias = runtime.activate("other", f"{parent}/0/0", 1).run_id
    assert attempted_alias != child
    view = runtime.advance(20)
    assert get_run(view, parent).phase == "completed"
    assert get_run(view, parent).children == ()
    with pytest.raises(ValueError, match="reserved"):
        runtime.activate("other", "program:p:1:1800", 20)
    with pytest.raises(ValueError, match="reserved"):
        runtime.activate("other", "default:other:1:20", 20)
    schedule(runtime, "p", "other", 30, 40)
    assert runtime.advance(1800).for_target("frame:other").scene_id == "other"


def test_nested_protection_reserves_its_frames_without_protecting_unrelated_siblings():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="parent", cycle_seconds=20, children=(Child(
        scene=Scene(scene_id="protected-child", cycle_seconds=10, protect_frames=True,
                    contributions=(media("frame:right"),)),
        delay_seconds=5,
    ),), contributions=(media("frame:left"),)))
    runtime.set_scene(Scene(scene_id="right", cycle_seconds=10, contributions=(media("frame:right"),)))
    runtime.set_scene(Scene(scene_id="left", cycle_seconds=10, contributions=(media("frame:left"),)))
    runtime.activate("parent", "parent", 0)
    assert runtime.activate("right", "right", 1, priority=100).reason == "protected_frames"
    assert runtime.activate("left", "left", 1, priority=100).status == "admitted"


def test_timeline_contains_short_child_and_all_loop_boundaries_without_effects():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="root", cycle_seconds=2, loop=True, children=(Child(
        scene=Scene(scene_id="brief", cycle_seconds=0.05, contributions=(media(),)),
        delay_seconds=0.125,
    ),)))
    runtime.activate("root", "root", 0)
    before = runtime.export_state()
    cut = runtime.timeline(0, 3)
    timeline = cut.views
    assert [view.now for view in timeline] == [0, 0.125, 0.175, 2, 2.125, 2.175]
    assert cut.until == 3
    assert timeline[1].for_target("frame:left").scene_id == "brief"
    assert timeline[2].for_target("frame:left") is None
    assert runtime.export_state() == before
    short = runtime.timeline(0, 3, max_events=3)
    assert short.until < 3 and short.views == timeline[:len(short.views)]
    assert short.until == short.views[-1].now
    assert runtime.export_state() == before


def test_timeline_does_not_skip_leaf_cycles_and_retains_authored_fade_origin():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", loop=True, cycle_seconds=10, contributions=(
        media(opacity=0.8),
    ), transition=Transition(style="fade_out_and_in", seconds=4)))
    runtime.activate("scene", "scene", 0)
    timeline = runtime.timeline(5, 31).views
    assert [v.now for v in timeline] == [5, 10, 20, 30]
    intent = timeline[0].for_target("frame:left")
    assert intent.interval_start == intent.shows_from == 0
    assert intent.base_opacity == 0.8
    assert intent.fade_in_seconds == 2
    assert intent.fade_out_seconds == 2
    assert runtime.timeline(5, 10).views[-1].now == 5


def test_pathologically_tiny_cycles_shorten_the_timeline():
    """A cycle far shorter than the budget can walk is a prefix of the timeline, never a
    refusal. Mutation probe: re-raise RuntimeBudgetExceeded on the budget (this raises)."""
    for cycle in (1e-12, 0.001):
        runtime = Runtime(house=UTC_HOUSE)
        runtime.set_scene(Scene(scene_id="tiny", cycle_seconds=cycle, loop=True,
                                contributions=(media(),)))
        runtime.activate("tiny", "tiny", 0)
        before = runtime.export_state()
        cut = runtime.timeline(0, 3600, max_events=1000)
        assert cut.until < 3600
        assert cut.views and all(view.now <= cut.until for view in cut.views)
        assert cut.views[-1].now == cut.until
        assert runtime.export_state() == before


def test_timeline_budget_counts_simultaneous_program_admissions_and_extreme_cycles():
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(Scene(scene_id="empty", cycle_seconds=10))
    for index in range(20):
        schedule(instance, f"p{index}", "empty", 10, 20)
    instance.advance(0)
    before = instance.export_state()
    assert instance.timeline(600, 660, max_events=5).until < 660
    assert instance.export_state() == before
    tiny = Runtime(house=UTC_HOUSE)
    tiny.set_scene(Scene(scene_id="tiny", loop=True, cycle_seconds=1e-320))
    tiny.activate("tiny", "tiny", 0)
    cut = tiny.timeline(1, 2)    # past finite arithmetic: not even the first view
    assert (cut.views, cut.until) == ((), 1)


def test_early_v1_snapshot_without_local_order_restores_child_precedence():
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(Scene(scene_id="root", cycle_seconds=20, contributions=(media(),), children=(Child(
        scene=Scene(scene_id="child", cycle_seconds=10, contributions=(
            Contribution(target="frame:left", kind="black"),
        )),
    ),)))
    instance.activate("root", "root", 0)
    legacy = instance.export_state()
    for record in legacy["runs"].values():
        del record["local_order"]
        del record["descendant_sequence"]
    restored = Runtime.restore(legacy, house=UTC_HOUSE)
    assert restored.advance(1).for_target("frame:left").scene_id == "child"
    assert all("local_order" not in record for record in legacy["runs"].values())


# The operator's read (pass 2 slice 3 §8).


def test_run_views_carry_their_program_and_priority():
    assert RunView.model_fields["program_id"].is_required()
    assert RunView.model_fields["priority"].is_required()
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="evening", loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="direct", loop=True, contributions=(media("frame:right"),)))
    schedule(runtime, "weekday-evenings", "evening", 10, 100, priority="always-wins")
    direct = runtime.activate("direct", "act", 0, priority=2).run_id
    view = runtime.advance(1200)
    scheduled = next(run for run in view.runs if run.scene_id == "evening")
    assert (scheduled.program_id, scheduled.priority) == ("weekday-evenings", 3)
    assert scheduled.activation_id == "program:weekday-evenings:1:600"
    assert (get_run(view, direct).program_id, get_run(view, direct).priority) == (None, 2)
    assert get_run(view, direct).activation_id == "act"


def test_protected_frames_are_served_only_by_the_operator_projection():
    # Never on the scheduler's path: neither view model carries protection.
    for model in (RunView, RuntimeView):
        assert not [name for name in model.model_fields if "protect" in name]
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(), lamp())))
    runtime.set_scene(Scene(scene_id="open", loop=True, contributions=(media("frame:right"),)))
    guard = runtime.activate("guard", "guard-act", 0).run_id
    runtime.activate("open", "open-act", 0)
    projection = runtime.operator_projection(5)
    assert projection.protected_frames == {guard: frozenset({"frame:left"})}
    assert {run.run_id for run in projection.current.runs} >= {guard}


def test_program_windows_name_the_current_and_next_window_in_house_time():
    scene = Scene(scene_id="evening", cycle_seconds=1800, loop=True, contributions=(media(),))
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(scene)
    schedule(runtime, "evening", "evening", 17 * 60, 23 * 60)
    before = runtime.operator_projection(3600).program_windows["evening"]
    assert before.current is None
    assert (before.next.start, before.next.end, before.next.admission) == (
        "1970-01-01T17:00", "1970-01-01T23:00", None)
    during = runtime.operator_projection(18 * 3600).program_windows["evening"]
    assert (during.current.start_at, during.current.admission.status) == (17 * 3600, "admitted")
    assert during.next.start == "1970-01-02T17:00"


def test_after_a_save_mid_window_the_card_and_the_week_name_the_windows_runtime_plays():
    """R10: a save at 18:00 of "17:00-23:00" as "19:00-22:00" keeps the playing window to 23:00, so
    the card's current window is that one and its next is tomorrow's 19:00, never today's 19:00
    (which Runtime never admits); the week draws the same.

    Mutation probes: the card's next ignores program_from -> today's 19:00; the week draws the
    rule's every window -> today's 19:00-22:00 and no 17:00-23:00."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="evening", cycle_seconds=1800, loop=True, contributions=(media(),)))
    created = schedule(runtime, "p1", "evening", 17 * 60, 23 * 60)
    runtime.advance(18 * 3600)
    runtime.save_program(created, ProgramDraft(name="p1", scene_id="evening", when=daily("19:00", "22:00")),
                         18 * 3600)
    windows = runtime.operator_projection(18 * 3600).program_windows["p1"]
    assert (windows.current.start, windows.current.end) == ("1970-01-01T17:00", "1970-01-01T23:00")
    assert windows.current.admission.status == "admitted"
    assert (windows.next.start, windows.next.end) == ("1970-01-02T19:00", "1970-01-02T22:00")
    plays = runtime.program_windows_between(runtime._state.programs["p1"], 0, 2 * 86400)
    assert [(window.start / 3600, window.end / 3600, played) for window, played in plays] == [
        (17, 23, True), (19, 22, False), (24 + 19, 24 + 22, True)]


def test_a_protected_refusal_is_a_served_program_window_admission():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="evening", loop=True, contributions=(media(),)))
    guard = runtime.activate("guard", "guard-act", 0, priority=5).run_id
    schedule(runtime, "evening", "evening", 10, 100)
    projection = runtime.operator_projection(1200)
    refused = projection.program_windows["evening"].current.admission
    assert (refused.status, refused.reason) == ("rejected", "protected_frames")
    assert refused.blocking_run_id == guard
    assert projection.protected_frames[guard] == frozenset({"frame:left"})


def test_a_refused_activation_names_the_run_that_refused_it():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="open", loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="shy", protect_frames=True, loop=True,
                            contributions=(media("frame:right"),)))
    runtime.set_scene(Scene(scene_id="cover", loop=True, contributions=(media("frame:right"),)))
    guard = runtime.activate("guard", "guard-act", 0).run_id
    cover = runtime.activate("cover", "cover-act", 0, priority=5).run_id
    refused = runtime.activate("open", "open-act", 1)
    assert (refused.reason, refused.blocking_run_id) == ("protected_frames", guard)
    hidden = runtime.activate("shy", "shy-act", 1)
    assert (hidden.reason, hidden.blocking_run_id) == ("protection_not_visible", cover)
    # Every other outcome names no blocker.
    assert runtime.activate("guard", "again", 1).blocking_run_id is None


def test_an_admission_stored_before_the_blocking_run_existed_restores():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="open", loop=True, contributions=(media(),)))
    runtime.activate("guard", "guard-act", 0)
    runtime.activate("open", "open-act", 1)
    old = json.loads(json.dumps(runtime.export_state()))
    for admission in old["admissions"].values():
        admission.pop("blocking_run_id", None)
    restored = Runtime.restore(old, house=UTC_HOUSE)
    assert restored.activate("open", "open-act", 2).blocking_run_id is None
    exported = restored.export_state()
    assert "blocking_run_id" not in exported["admissions"]["open-act"]
    assert Runtime.restore(exported, house=UTC_HOUSE).export_state() == exported


# Rollback compatibility: the Admission fields the Central build before
# `blocking_run_id` accepts (its models forbid extra keys). A stored state
# must stay inside this set unless a protection refusal has been recorded.
PREVIOUS_ADMISSION_FIELDS = frozenset({"activation_id", "status", "run_id", "reason"})


def _keys_named(value, key):
    if isinstance(value, dict):
        return (key in value) + sum(_keys_named(v, key) for v in value.values())
    if isinstance(value, list):
        return sum(_keys_named(v, key) for v in value)
    return 0


def test_a_state_without_a_protection_refusal_restores_on_the_previous_build():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="open", loop=True, contributions=(media("frame:right"),)))
    runtime.activate("guard", "guard-act", 0)
    runtime.activate("guard", "guard-again", 1)
    schedule(runtime, "later", "open", 5, 50)
    runtime.advance(600)
    exported = json.loads(json.dumps(runtime.export_state()))
    statuses = {a["status"] for a in exported["admissions"].values()}
    assert {"admitted", "ignored"} <= statuses
    assert _keys_named(exported, "blocking_run_id") == 0
    for admission in exported["admissions"].values():
        assert set(admission) <= PREVIOUS_ADMISSION_FIELDS
    assert Runtime.restore(exported, house=UTC_HOUSE).export_state() == exported


def test_a_protection_refusal_is_stored_and_restores_on_this_build():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="guard", protect_frames=True, loop=True,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="open", loop=True, contributions=(media(),)))
    guard = runtime.activate("guard", "guard-act", 0).run_id
    runtime.activate("open", "open-act", 1)
    exported = json.loads(json.dumps(runtime.export_state()))
    assert exported["admissions"]["open-act"]["blocking_run_id"] == guard
    assert "blocking_run_id" not in exported["admissions"]["guard-act"]
    restored = Runtime.restore(exported, house=UTC_HOUSE)
    assert restored.activate("open", "open-act", 2).blocking_run_id == guard
    assert restored.export_state()["admissions"] == exported["admissions"]


def test_the_operator_read_serves_a_day_of_history_and_runtime_forgets_what_ended_before_it():
    day = OPERATOR_HISTORY_SECONDS
    runtime = Runtime(house=UTC_HOUSE)
    for scene_id, target in (("old", "frame:a"), ("recent", "frame:b"), ("live", "frame:c")):
        runtime.set_scene(Scene(scene_id=scene_id, loop=True, contributions=(media(target),)))
    old = runtime.activate("old", "old-act", 0).run_id
    runtime.cancel(old, 10)
    recent = runtime.activate("recent", "recent-act", day).run_id
    runtime.cancel(recent, day + 100)
    live = runtime.activate("live", "live-act", day + 100).run_id
    schedule(runtime, "later-window", "live", 15, 16)
    before = runtime.export_state()

    now = day + 200
    projection = runtime.operator_projection(now)
    served = {run.run_id for run in projection.current.runs}
    assert {recent, live} <= served  # ended 100 s ago, and live
    assert old not in served  # ended more than a day ago
    assert set(projection.program_windows) == {"later-window"}

    # The read leaves stored state alone; advancing forgets the Run that ended over a day ago,
    # with its admission (the one retention rule, `_forget`), and keeps the rest.
    assert runtime.export_state() == before
    assert old not in {run.run_id for run in runtime.project(now).runs}
    runtime.advance(now)
    assert set(runtime.export_state()["admissions"]) == {"recent-act", "live-act"}


def test_delete_scene_checks_revision_and_removes_only_an_unused_definition():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="unused", revision=3))
    before = runtime.export_state()
    with pytest.raises(RuntimeConflict, match="scene_revision_conflict"):
        runtime.delete_scene("unused", 2)
    assert runtime.export_state() == before
    runtime.delete_scene("unused", 3)
    assert "unused" not in runtime.export_state()["scenes"]
    with pytest.raises(RuntimeConflict, match="scene_missing"):
        runtime.delete_scene("unused", 3)


@pytest.mark.parametrize("dependency", ["program", "default", "run", "queued", "child"])
def test_delete_scene_refuses_each_live_or_authored_dependency(dependency):
    runtime = Runtime(house=UTC_HOUSE)
    target = Scene(scene_id="target", loop=True, contributions=(media(),))
    runtime.set_scene(target)
    if dependency == "program":
        schedule(runtime, "uses-target", "target", 10, 20)
    elif dependency == "default":
        runtime.set_default_scene("target", 0)
    elif dependency == "run":
        runtime.activate("target", "active", 0)
    elif dependency == "queued":
        runtime.activate("target", "active", 0)
        runtime.activate("target", "queued", 1, repeat="queue", expires_at=30)
    else:
        runtime.set_scene(Scene(scene_id="parent", children=(Child(scene=target),)))

    before = runtime.export_state()
    with pytest.raises(RuntimeConflict) as raised:
        runtime.delete_scene("target", 1)
    assert raised.value.code == "scene_in_use"
    assert runtime.export_state() == before
    assert ("uses-target" in getattr(raised.value, "program_ids", ())) == (dependency == "program")
    assert bool(getattr(raised.value, "run_ids", ())) == (dependency in {"run", "queued", "default"})
    assert getattr(raised.value, "default_scene", False) == (dependency == "default")
    assert bool(getattr(raised.value, "queued_activation_ids", ())) == (dependency == "queued")
    assert ("parent" in getattr(raised.value, "scene_ids", ())) == (dependency == "child")


def test_deleting_definition_does_not_rewrite_ended_run_snapshot():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="historical", loop=True, contributions=(media(),)))
    run_id = runtime.activate("historical", "historical-activation", 0).run_id
    runtime.cancel(run_id, 1)
    snapshot = runtime.export_state()["runs"][run_id]["scene"]
    runtime.delete_scene("historical", 1)
    assert runtime.export_state()["runs"][run_id]["scene"] == snapshot


KEEP = {"after_end": "keep_this_photo"}
DIP = Transition(style="fade_out_and_in", seconds=4)   # each photo fades in and out over 2 s


def _kept_scene(cycle_seconds=10, **scene):
    return Scene(scene_id="kept", cycle_seconds=cycle_seconds, loop=True, transition=DIP,
                 contributions=(media(**KEEP),), **scene)


def _fades(view):
    return [(intent.phase, intent.fade_in_seconds, intent.fade_out_seconds)
            for intent in view.contributions]


def test_a_kept_photo_plans_no_fade_out_in_its_final_cycle_only():
    """The final cycle of a kept photo (the Scene stops at its end and nothing on the Frame
    follows) holds full strength: a Program's end, the Scene's duration and Finish each make a
    cycle final; earlier cycles, an ending on the Frame, and a photo not kept keep the authored
    fade-out. Mutation probe: drop the final-cycle rule (the fade-out stays 2)."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_kept_scene(600))
    schedule(runtime, "evening", "kept", 0, 20)
    assert _fades(runtime.advance(300)) == [("body", 2, 2)]
    assert _fades(runtime.advance(900)) == [("body", 2, 0)]

    timed = Runtime(house=UTC_HOUSE)
    timed.set_scene(_kept_scene(duration_seconds=15))
    timed.activate("kept", "timed", 0)
    assert _fades(timed.advance(5)) == [("body", 2, 2)]
    assert _fades(timed.advance(12)) == [("body", 2, 0)]

    finished = Runtime(house=UTC_HOUSE)
    finished.set_scene(_kept_scene())
    run = finished.activate("kept", "finished", 0).run_id
    assert _fades(finished.advance(3)) == [("body", 2, 2)]
    assert _fades(finished.finish(run, 4)) == [("body", 2, 0)]

    ending = Runtime(house=UTC_HOUSE)
    ending.set_scene(_kept_scene(outro_seconds=4, outro_contributions=(
        Contribution(target="frame:left", kind="black"),)))
    run = ending.activate("kept", "ending", 0).run_id
    assert _fades(ending.finish(run, 4)) == [("body", 2, 2)]

    plain = Runtime(house=UTC_HOUSE)
    plain.set_scene(Scene(scene_id="plain", cycle_seconds=10, transition=DIP,
                          contributions=(media(),)))
    plain.activate("plain", "plain", 0)
    assert _fades(plain.advance(5)) == [("body", 2, 2)]


def test_a_kept_photo_followed_on_its_frame_keeps_its_fade_out():
    """The final-cycle hold is only for a photo nothing follows: a Program starting at its end,
    or a Run playing beneath it, keeps the authored fade-out; a follower that appears later
    revises the hold away. Mutation probe: ignore what follows (the fade-out is 0)."""
    def kept(runtime):
        return [(i.fade_in_seconds, i.fade_out_seconds) for i in runtime.advance(
            runtime._state.now).contributions if i.scene_id == "kept"]

    following = Runtime(house=UTC_HOUSE)
    following.set_scene(_kept_scene(600))
    following.set_scene(Scene(scene_id="next", cycle_seconds=600, contributions=(media(),)))
    schedule(following, "evening", "kept", 0, 10)
    following.advance(300)
    assert kept(following) == [(2, 0)]
    schedule(following, "night", "next", 10, 20)
    assert kept(following) == [(2, 2)]

    beneath = Runtime(house=UTC_HOUSE)
    beneath.set_scene(_kept_scene(600))
    beneath.set_scene(Scene(scene_id="under", cycle_seconds=600, loop=True, contributions=(media(),)))
    beneath.activate("under", "under", 0)
    schedule(beneath, "evening", "kept", 0, 10)
    beneath.advance(300)
    assert kept(beneath) == [(2, 2)]


def test_looking_at_what_follows_a_kept_photo_spends_the_callers_budget():
    """The projection that decides a final-cycle hold is bounded by the caller's `max_events`:
    the same advance that fits the budget without a kept photo exceeds it with one. Mutation
    probe: give the projection its own budget (the kept advance succeeds)."""
    def advance(after_end):
        runtime = Runtime(house=UTC_HOUSE)
        runtime.set_scene(Scene(scene_id="kept", cycle_seconds=600, loop=True, transition=DIP,
                                contributions=(media(after_end=after_end),)))
        schedule(runtime, "evening", "kept", 0, 10)
        return runtime.advance(300, max_events=1)

    from central.runtime import RuntimeBudgetExceeded

    assert advance("leave_as_is").contributions
    with pytest.raises(RuntimeBudgetExceeded):
        advance("keep_this_photo")


def test_an_ending_keeps_nothing_only_when_nothing_plays_beneath_it():
    """Owner, 2026-10-10: "When the top show ends, it gets out of the way and the show
    underneath takes over." An ending's `keep_nothing` becomes `leave_as_is` when another Run
    plays on its Frame at its end. Mutation probe: keep the authored after-state."""
    def ending(beneath):
        runtime = Runtime(house=UTC_HOUSE)
        runtime.set_scene(Scene(scene_id="top", cycle_seconds=10, outro_seconds=4,
                                contributions=(media(),), outro_contributions=(
                                    Contribution(target="frame:left", kind="black",
                                                 after_end="keep_nothing"),)))
        if beneath:
            runtime.set_scene(Scene(scene_id="under", cycle_seconds=10, loop=True,
                                    contributions=(media(),)))
            runtime.activate("under", "under", 0)
        runtime.activate("top", "top", 0)
        return [i.after_end for i in runtime.advance(11).contributions if i.phase == "outro"]

    assert ending(beneath=False) == ["keep_nothing"]
    assert ending(beneath=True) == ["leave_as_is"]


def test_a_photo_is_kept_only_when_no_run_beneath_it_plays_on():
    """The same principle for Keep the last photo up: a top Scene's photo keeps nothing of its
    own while a Run beneath it plays on its Frame at its cycle's end, so the show underneath
    keeps its photo; a Program that follows it (on top, not beneath) does not change it.
    Mutation probes: keep the top's photo whatever plays beneath; step aside for any
    follower."""
    def after_ends(other):
        runtime = Runtime(house=UTC_HOUSE)
        runtime.set_scene(_kept_scene(600))
        runtime.set_scene(Scene(scene_id="other", cycle_seconds=600, loop=True,
                                contributions=(media(after_end="keep_this_photo"),)))
        if other == "beneath":
            runtime.activate("other", "other", 0)
        schedule(runtime, "evening", "kept", 0, 20)
        if other == "after":
            schedule(runtime, "night", "other", 20, 30)
        return [(i.scene_id, i.after_end) for i in runtime.advance(900).contributions]

    assert after_ends(None) == [("kept", "keep_this_photo")]
    assert after_ends("after") == [("kept", "keep_this_photo")]
    assert after_ends("beneath") == [("other", "keep_this_photo"), ("kept", "leave_as_is")]


# Roadmap 5a (slice O1): each Intent carries its own Scene's selection, and coordination reads the
# shown history of every Scene Runtime can plan.

def test_an_intent_carries_its_own_scenes_selection_and_a_childs_carries_the_childs():
    parent_selection = SceneSelection(order="chronological", no_repeat_days=3, crop_limit=0.5)
    child_selection = SceneSelection(order="on_this_day", no_repeat_days=0, crop_limit=0.2)
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(
        scene_id="parent", cycle_seconds=60, selection=parent_selection,
        contributions=(media("frame:left"),),
        children=(Child(scene=Scene(scene_id="child", cycle_seconds=60, selection=child_selection,
                                    contributions=(media("frame:right"),))),),
    ))
    runtime.activate("parent", "parent-start", 0)
    view = runtime.project(10)
    assert view.for_target("frame:left").selection == parent_selection
    assert view.for_target("frame:right").scene_id == "child"
    assert view.for_target("frame:right").selection == child_selection
    timeline = runtime.timeline(0, 30).views
    assert {intent.scene_id: intent.selection for v in timeline for intent in v.contributions} == {
        "parent": parent_selection, "child": child_selection}


def test_planning_selections_name_configured_child_and_admitted_scenes():
    configured = SceneSelection(crop_limit=0.4)
    child = SceneSelection(order="newest_first")
    admitted = SceneSelection(crop_limit=0.5)
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="show", cycle_seconds=60, selection=admitted,
                            contributions=(media("frame:left"),)))
    runtime.activate("show", "show-start", 0)
    # A later edit changes the configured Scene; the running Run keeps its admitted snapshot.
    runtime.set_scene(Scene(scene_id="show", revision=2, cycle_seconds=60, selection=configured,
                            contributions=(media("frame:left"),)))
    runtime.set_scene(Scene(
        scene_id="family", cycle_seconds=60,
        children=(Child(scene=Scene(scene_id="kids", cycle_seconds=90, selection=child,
                                    contributions=(media("frame:right"),))),),
    ))
    assert runtime.planning_selections() == {
        "show": admitted, "family": SceneSelection(), "kids": child}
    assert runtime.longest_turn_seconds() == 90          # the child's
    assert Runtime(house=UTC_HOUSE).longest_turn_seconds() == 0


# Power and the week (E5): the Default Scene plays wherever no Schedule does.

def test_the_default_scene_plays_beneath_every_window_as_one_run_that_repeats_until_replaced():
    """0021: the Default Scene is one perpetual Run at the lowest rank. A Scene that does not
    repeat by itself still repeats as the Default Scene (no new Run per cycle).

    Mutation probe: admit the chosen Scene as stored (no loop) -> a new Run at 600."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="calm", cycle_seconds=600, duration_seconds=900,
                            contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="evening", cycle_seconds=600, loop=True, contributions=(media(),)))
    runtime.set_default_scene("calm", 0)
    schedule(runtime, "evening", "evening", 15, 30)
    first = runtime.advance(60)
    assert first.for_target("frame:left").scene_id == "calm"
    calm = first.for_target("frame:left").run_id
    assert get_run(first, calm).activation_id == "default:calm:1:1:0"
    assert get_run(first, calm).priority == -1
    assert runtime.advance(600).for_target("frame:left").run_id == calm
    covered = runtime.advance(1000)
    assert covered.for_target("frame:left").scene_id == "evening"
    assert {intent.scene_id for intent in covered.contributions} == {"calm", "evening"}
    after = runtime.advance(2200)                       # the window ended at 1800
    assert after.for_target("frame:left").run_id == calm
    assert [run.run_id for run in after.runs if run.scene_id == "calm"] == [calm]


def test_an_edit_of_the_default_scenes_scene_is_its_next_run():
    """Requirements: "Authored configuration edits default to the next Run"; the Default Scene's
    Run never ends by itself, so an edit of its Scene finishes it gracefully and the next Run
    carries the edit.

    Mutation probe: leave the Scene revision out of the identity prefix -> revision 1 plays on."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="fam", cycle_seconds=60, loop=True, contributions=(media(),)))
    first = runtime.set_default_scene("fam", 0).for_target("frame:left").run_id
    runtime.set_scene(Scene(scene_id="fam", revision=2, cycle_seconds=600, loop=True,
                            contributions=(media(),)))
    view = runtime.advance(30 * 86400)
    playing = view.for_target("frame:left")
    assert playing.run_id != first and playing.scene_revision == 2
    assert get_run(view, playing.run_id).activation_id.startswith("default:fam:1:2:")
    assert get_run(view, first).finish_requested_at == 30 * 86400      # gracefully, at its cycle end
    later = runtime.advance(30 * 86400 + 60)
    assert [run.run_id for run in later.runs if run.ended_at is None] == [playing.run_id]


def test_show_now_at_priority_0_stays_on_top_of_a_new_default_scene():
    """Design rule 3: the Default Scene is below everything, so a Default Scene admitted after a
    Show now never wins the tie the request admitted last would.

    Mutation probe: DEFAULT_SCENE_RANK = 0 -> the new Default Scene takes the Frame."""
    runtime = Runtime(house=UTC_HOUSE)
    for scene_id in ("fam", "other", "show"):
        runtime.set_scene(Scene(scene_id=scene_id, loop=True, contributions=(media(),)))
    runtime.set_default_scene("fam", 0)
    runtime.activate("show", "show-act", 10, priority=0)
    view = runtime.set_default_scene("other", 20)
    assert view.for_target("frame:left").scene_id == "show"
    with pytest.raises(ValueError):
        runtime.activate("show", "below-default", 30, priority=-1)


def test_runtime_state_stays_bounded_over_weeks_of_schedules_and_a_default_scene():
    """The one retention rule (`_forget`): a non-repeating Default Scene and three daily
    Programs (one refused every day by a protected Run) leave a bounded state, however long
    the wall runs.

    Mutation probes: skip `_forget` -> Runs and admissions grow with the days."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="calm", cycle_seconds=30, contributions=(media(),)))
    for scene_id in ("morning", "evening", "night"):
        runtime.set_scene(Scene(scene_id=scene_id, loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="guard", loop=True, protect_frames=True,
                            contributions=(media("frame:right"),)))
    runtime.set_scene(Scene(scene_id="blocked", loop=True, contributions=(media("frame:right"),)))
    runtime.set_default_scene("calm", 0)
    runtime.activate("guard", "guard-act", 0)
    schedule(runtime, "morning", "morning", 7 * 60, 9 * 60)
    schedule(runtime, "evening", "evening", 18 * 60, 21 * 60)
    schedule(runtime, "night", "night", 23 * 60, 6 * 60)
    schedule(runtime, "blocked", "blocked", 12 * 60, 13 * 60)
    sizes = []
    for hour in range(1, 24 * 21):
        runtime.advance(hour * 3600)
        if hour % 24 == 0:
            state = runtime.export_state()
            sizes.append((len(state["runs"]), len(state["admissions"])))
    assert sizes[-1] == sizes[6]                         # a week in, it no longer grows
    assert max(runs for runs, _ in sizes) <= 10
    assert any(a.startswith("program:blocked:") for a in runtime.export_state()["admissions"])


def test_a_house_zone_change_never_admits_todays_window_again_backdated():
    """A window's identity is its UTC start, so a new zone gives today's window a new identity:
    it is not admitted before the processed instant (the change applies from the next window).

    Mutation probe: drop the processed-instant floor in `_pending_windows` -> a second Run of
    the Program, started before Runtime's present."""
    london, berlin = HouseTime(zone="Europe/London"), HouseTime(zone="Europe/Berlin")
    noon = datetime(2026, 7, 1, 11, tzinfo=UTC).timestamp()        # 12:00 in London (BST)
    runtime = Runtime(house=london)
    runtime.set_scene(Scene(scene_id="day", loop=True, contributions=(media(),)))
    runtime.create_program(Program(program_id="p", name="p", scene_id="day",
                                   when=daily("12:00", "20:00")), noon - 86400)
    runtime.advance(noon + 3600)
    moved = Runtime.restore(runtime.export_state(), house=berlin)
    view = moved.advance(noon + 3900)
    roots = [run for run in view.runs if run.parent_id is None and run.ended_at is None]
    assert len(roots) == 1 and roots[0].started_at == noon


def test_a_protected_run_keeps_the_default_scene_out_without_recording_a_refusal():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="calm", cycle_seconds=600, loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="guard", cycle_seconds=300, protect_frames=True, contributions=(media(),)))
    guard = runtime.activate("guard", "guard-act", 0).run_id
    view = runtime.set_default_scene("calm", 10)
    assert view.for_target("frame:left").run_id == guard
    assert set(runtime.export_state()["admissions"]) == {"guard-act"}
    after = runtime.advance(400)                        # the guard ended at 300: calm starts then
    assert after.for_target("frame:left").scene_id == "calm"
    assert after.for_target("frame:left").logical_origin == 300


def test_a_default_scene_whose_scene_protects_its_frames_never_refuses_a_schedule():
    """Frame design rule 3: the Default Scene is beneath every Schedule, so its Scene's protection
    (its own or a child's) does not come with it.

    Mutation probe: admit the chosen Scene with its protection -> Evenings is refused
    "protected_frames" at 15 and the Default Scene plays on."""
    for protects_itself in (True, False):
        guard = Scene(scene_id="guard", cycle_seconds=600, loop=True, protect_frames=protects_itself,
                      contributions=(media(),),
                      children=() if protects_itself else (Child(scene=Scene(
                          scene_id="inner", protect_frames=True, contributions=(media(),))),))
        runtime = Runtime(house=UTC_HOUSE)
        runtime.set_scene(guard)
        runtime.set_scene(Scene(scene_id="evening", cycle_seconds=600, loop=True, contributions=(media(),)))
        runtime.set_default_scene("guard", 0)
        schedule(runtime, "evening", "evening", 15, 30)
        covered = runtime.advance(1000)
        assert covered.for_target("frame:left").scene_id == "evening"
        assert not any(admission["status"] == "rejected"
                       for admission in runtime.export_state()["admissions"].values())


def test_choosing_another_default_scene_finishes_the_old_one_gracefully():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="calm", cycle_seconds=600, loop=True, contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="bright", cycle_seconds=600, loop=True, contributions=(media(),)))
    with pytest.raises(ProgramRefused) as raised:
        runtime.set_default_scene("missing", 0)
    assert raised.value.code == "unknown-scene"
    calm = runtime.set_default_scene("calm", 0).for_target("frame:left").run_id
    view = runtime.set_default_scene("bright", 100)
    assert get_run(view, calm).finish_requested_at == 100
    assert runtime.export_state()["default_scene"] == {"scene_id": "bright", "revision": 2}
    assert runtime.advance(700).for_target("frame:left").scene_id == "bright"
    assert runtime.set_default_scene(None, 800).contributions[0].scene_id == "bright"   # finishing
    assert runtime.advance(1300).contributions == ()


# The Scene's Transition (owner, 2026-10-15: "i want my photos to fade between themselves";
# "Let's make cross fade an option"): Runtime alone turns it into each photo's start and fades.

CROSS = Transition(style="cross_fade", seconds=3)
THROUGH_BLACK = Transition(style="fade_out_and_in", seconds=3)


def _turns(runtime, end, scene_id="scene"):
    """Each turn of `scene_id`'s Runs on frame:left up to `end`, once each, as (phase, turn
    start, shows from, fade in, fade out), as the last view holding it planned it."""
    turns = {}
    for view in runtime.timeline(runtime._state.now or 0, end).views:
        for intent in view.contributions:
            if intent.scene_id == scene_id and intent.target == "frame:left":
                turns[(intent.run_id, intent.phase, intent.interval_start)] = (
                    intent.phase, intent.interval_start, intent.shows_from,
                    intent.fade_in_seconds, intent.fade_out_seconds)
    return sorted(turns.values(), key=lambda turn: (turn[2], turn[1]))


def _playing(transition, *, loop=True, after_end="leave_as_is", ending=None, duration=None):
    """A 10 s Scene on frame:left shown at 0 (Show now); `ending` (kind, seconds) its ending."""
    runtime = Runtime(house=UTC_HOUSE)
    outro = {}
    if ending is not None:
        kind, seconds = ending
        outro = {"outro_seconds": seconds, "outro_contributions": (
            Contribution(target="frame:left", kind="black", after_end="keep_nothing")
            if kind == "black" else media(after_end="keep_nothing"),)}
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=10, loop=loop, transition=transition,
                            duration_seconds=duration,
                            contributions=(media(after_end=after_end),), **outro))
    runtime.activate("scene", "scene", 0)
    return runtime


def test_between_two_photos_a_cross_fade_shows_the_next_over_the_current():
    """Cross-fade: the Run's first photo fades in over 3 s from its turn; each later one shows
    from 3 s before its turn and fades in over the current one, which stays at full to its cut.
    Fade out and in (today's): each fades out over its last 1.5 s and the next up over 1.5 s.
    Mutation probes: give the first photo the lead too (it would start before its Run); fade
    the current photo out under a cross-fade."""
    assert _turns(_playing(CROSS), 25) == [
        ("body", 0, 0, 3, 0), ("body", 10, 7, 3, 0), ("body", 20, 17, 3, 0)]
    assert _turns(_playing(THROUGH_BLACK), 25) == [
        ("body", 0, 0, 1.5, 1.5), ("body", 10, 10, 1.5, 1.5), ("body", 20, 20, 1.5, 1.5)]
    for style in ("cross_fade", "fade_out_and_in"):        # 0 s: a cut
        assert _turns(_playing(Transition(style=style, seconds=0)), 15) == [
            ("body", 0, 0, 0, 0), ("body", 10, 10, 0, 0)]


def test_a_runs_last_photo_fades_out_unless_kept_with_nothing_after_it():
    """The last photo: kept with nothing after it, it stays at full; otherwise it fades out over
    its last 3 s (cross-fade) or 1.5 s (fade out and in); a Run beneath it makes its fade-out a
    dissolve into that Run. Mutation probe: hold every last photo (no fade-out when not kept)."""
    assert _turns(_playing(CROSS, loop=False), 15) == [("body", 0, 0, 3, 3)]
    assert _turns(_playing(CROSS, loop=False, after_end="keep_this_photo"), 15) == [
        ("body", 0, 0, 3, 0)]
    assert _turns(_playing(CROSS, duration=20), 25) == [("body", 0, 0, 3, 0), ("body", 10, 7, 3, 3)]
    assert _turns(_playing(THROUGH_BLACK, loop=False), 15) == [("body", 0, 0, 1.5, 1.5)]
    assert _turns(_playing(THROUGH_BLACK, loop=False, after_end="keep_this_photo"), 15) == [
        ("body", 0, 0, 1.5, 0)]
    beneath = _playing(CROSS, loop=False, after_end="keep_this_photo")
    beneath.set_scene(Scene(scene_id="under", cycle_seconds=600, loop=True,
                            contributions=(media(),)))
    beneath.activate("under", "under", 0)
    assert _turns(beneath, 15) == [("body", 0, 0, 3, 3)]


def test_an_ending_enters_by_the_transition():
    """Cross-fade: the ending's photo (or black) dissolves in over the last body photo, which
    stays at full to its cut; a photo ending then fades out over the whole ending. Fade out and
    in: the last photo fades out over 1.5 s, the ending's photo returns over 1.5 s and fades out
    over the rest, a black ending cuts in. Mutation probe: start the ending at its own start
    under a cross-fade (it would come in over black)."""
    assert _turns(_playing(CROSS, loop=False, ending=("photo", 4)), 20) == [
        ("body", 0, 0, 3, 0), ("outro", 10, 7, 3, 4)]
    assert _turns(_playing(CROSS, loop=False, ending=("black", 4)), 20) == [
        ("body", 0, 0, 3, 0), ("outro", 10, 7, 3, 0)]
    assert _turns(_playing(THROUGH_BLACK, loop=False, ending=("photo", 4)), 20) == [
        ("body", 0, 0, 1.5, 1.5), ("outro", 10, 10, 1.5, 2.5)]
    assert _turns(_playing(THROUGH_BLACK, loop=False, ending=("black", 4)), 20) == [
        ("body", 0, 0, 1.5, 1.5), ("outro", 10, 10, 0, 0)]


def test_a_stop_inside_a_dissolve_lets_that_photo_play_its_turn():
    """Design rule 1 (a turn begins when its photo starts to show): Finish at 8.5 s, inside the
    second photo's dissolve, ends the Run after the second photo's turn, which is its last
    (fading out); Finish at 6 s, before it, ends it at the first photo's cut; a Program ending
    exactly at a cut ends it there. The end each serves from Finish on is the end it keeps. Mutation probe: end the body at the cut the stop falls
    before (the Run ends at 10 s)."""
    inside = _playing(CROSS)
    run = inside.activate("scene", "scene", 0).run_id
    assert get_run(inside.finish(run, 8.5), run).ends_at == 20      # the end it serves is the one it keeps
    assert _turns(inside, 30)[-2:] == [("body", 0, 0, 3, 0), ("body", 10, 7, 3, 3)]
    assert get_run(inside.advance(20), run).phase == "completed"
    assert get_run(inside.advance(20), run).ended_at == 20

    before = _playing(CROSS)
    run = before.activate("scene", "scene", 0).run_id
    assert get_run(before.finish(run, 6), run).ends_at == 10
    assert _turns(before, 30) == [("body", 0, 0, 3, 3)]
    assert get_run(before.advance(10), run).ended_at == 10

    scheduled = Runtime(house=UTC_HOUSE)
    scheduled.set_scene(Scene(scene_id="scene", cycle_seconds=10, loop=True, transition=CROSS,
                              contributions=(media(),)))
    schedule(scheduled, "evening", "scene", 0, 1)            # ends at 60 s, a cut
    assert [turn[1] for turn in _turns(scheduled, 90)] == [0, 10, 20, 30, 40, 50]
    assert _turns(scheduled, 90)[-1] == ("body", 50, 47, 3, 3)


def test_a_transition_must_leave_five_seconds_of_each_photo_free():
    """A save is refused when the Transition is longer than each photo's seconds less 5 (a Pi
    holds at most two photos per screen while it gets the next ready), a child Scene's too, in
    either style; a cut is always allowed; the stored Scene is unchanged. A Transition longer
    than the photo is not a Scene at all. Mutation probe: drop the bound (6 s is stored)."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=10, transition=CROSS,
                            contributions=(media(),)))
    for style in ("cross_fade", "fade_out_and_in"):
        with pytest.raises(SceneWriteRefused) as refused:
            runtime.set_scene(Scene(scene_id="scene", revision=2, cycle_seconds=10,
                                    transition=Transition(style=style, seconds=6),
                                    contributions=(media(),)))
        assert (refused.value.reason, refused.value.max_seconds) == ("transition_too_long", 5)
    child = Scene(scene_id="child", cycle_seconds=6, transition=CROSS, contributions=(media(),))
    with pytest.raises(SceneWriteRefused):
        runtime.set_scene(Scene(scene_id="parent", children=(Child(scene=child),)))
    assert runtime.export_state()["scenes"]["scene"]["transition"]["seconds"] == 3
    runtime.set_scene(Scene(scene_id="scene", revision=2, cycle_seconds=10,
                            transition=Transition(seconds=5), contributions=(media(),)))
    runtime.set_scene(Scene(scene_id="short", cycle_seconds=2, contributions=(media(),)))
    with pytest.raises(ValidationError):
        Scene(scene_id="scene", cycle_seconds=10, transition=Transition(seconds=11))


def test_actuators_never_fade_under_a_cross_fade():
    """An actuator's value has no photo to dissolve: under a cross-fade it starts at its turn and
    neither fades in nor out, while the photo beside it shows from 3 s before its turn.

    Mutation probe: let actuators take the Transition in `_transition_at` -> they fade."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=10, loop=True, transition=CROSS,
                            contributions=(media(), lamp())))
    runtime.activate("scene", "scene", 0)
    turns = {(intent.target, intent.interval_start): (intent.shows_from, intent.fade_in_seconds,
                                                       intent.fade_out_seconds)
             for view in runtime.timeline(0, 15).views for intent in view.contributions}
    assert turns[("actuator:lamp", 10)] == (10, 0, 0)
    assert turns[("frame:left", 10)] == (7, 3, 0)


def test_a_photo_never_starts_to_show_after_its_turn():
    """The Intent's own guard: `shows_from` is at most the turn's start (a lead, never a lag).

    Mutation probe: drop `Intent.shows_by_its_turn` -> the late Intent is accepted."""
    intent = _playing(CROSS).advance(12).for_target("frame:left")
    assert intent.shows_from == 7
    with pytest.raises(ValidationError):
        intent.model_validate({**intent.model_dump(), "shows_from": intent.interval_start + 1})


def test_the_timeline_readers_reach_only_as_far_as_the_longest_cross_fade_lead():
    """The Planner and coordination's cues read the timeline past their end by the longest time
    a photo starts to show before its turn: 0 with no cross-fade (fade out and in and cuts lead
    by nothing), else the longest cross-fade among the stored Scenes, child Scenes and the
    copies Runs hold, never a whole cycle more for every Scene.

    Mutation probes: answer the longest cycle -> 600, not 0; skip child Scenes or captured
    copies -> the 4 s and 2 s leads go unseen."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=600, loop=True, transition=THROUGH_BLACK,
                            contributions=(media(),)))
    assert runtime.longest_lead() == 0
    runtime.activate("scene", "scene", 0)
    runtime.set_scene(Scene(scene_id="scene", revision=2, cycle_seconds=600, loop=True,
                            transition=Transition(style="cross_fade", seconds=1),
                            contributions=(media(),)))
    runtime._state.runs[next(iter(runtime._state.runs))].scene = Scene(
        scene_id="scene", cycle_seconds=600, loop=True, contributions=(media(),),
        transition=Transition(style="cross_fade", seconds=2))
    assert runtime.longest_lead() == 2                      # the Run's copy
    runtime.set_scene(Scene(scene_id="parent", cycle_seconds=600, children=(Child(scene=Scene(
        scene_id="child", cycle_seconds=10, transition=Transition(style="cross_fade", seconds=4),
        contributions=(media("frame:right"),))),)))
    assert runtime.longest_lead() == 4                      # a child Scene's



@pytest.mark.parametrize("playing", [
    lambda: _playing(CROSS), lambda: _playing(THROUGH_BLACK),
    lambda: _playing(CROSS, loop=False, ending=("photo", 4)),
    lambda: _playing(THROUGH_BLACK, loop=False, ending=("photo", 4))])
def test_centrals_opacity_is_the_players_layer_alpha(playing):
    """Central's planned opacity at any instant is what the Player draws for that layer: one
    fade rule (contracts/models.py `fade_share`, owner 2026-10-16: "1, min"), read here through
    the Layer the planner would offer (start = shows from, opacity = the authored one)."""
    runtime = playing()
    for tenth in range(0, 260, 3):
        now = tenth / 10
        intent = runtime.advance(now).for_target("frame:left")
        if intent is None:
            continue
        layer = Layer(assignment_id="a", run_id="run", output_id="out", frame_id="frame",
                      binding_generation=1, start=intent.shows_from, end=intent.interval_end,
                      media_origin=intent.shows_from, presentation="black",
                      opacity=intent.base_opacity, fade_in=intent.fade_in_seconds,
                      fade_out=intent.fade_out_seconds)
        assert intent.opacity == pytest.approx(layer.alpha(now)), now


# --- Decision 0036, As built: slice 3: Show now on chosen Frames, with an end.

def _wall(scene_id="garden", *, frames=("hall", "kitchen", "den"), **scene):
    """A looping Scene on `frames` with the lamp, and a child Scene on the first and last Frames."""
    scene = {"cycle_seconds": 60, **scene}
    return Scene(scene_id=scene_id, loop=True,
                 contributions=(*(media(f"frame:{frame}") for frame in frames), lamp()),
                 children=(Child(scene=Scene(scene_id=f"{scene_id}-child", cycle_seconds=30,
                                             contributions=(media(f"frame:{frames[0]}", "child:v1"),
                                                            media(f"frame:{frames[-1]}", "child:v1")))),),
                 **scene)


def _targets(view, run_id):
    return {intent.target for intent in view.contributions if intent.root_id == run_id}


def test_show_now_narrows_to_chosen_frames():
    """Only the chosen Frames receive the Run: its participants and its Intents, at every depth (a
    child Scene's included), and a Frame not chosen keeps what played there before.
    Mutation probe: skip `narrowed` in `activate` -> den is a participant and receives Intents."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    runtime.set_scene(Scene(scene_id="calm", loop=True, contributions=(media("frame:den", "calm:v1"),)))
    runtime.activate("calm", "calm-now", 0)
    admission = runtime.activate("garden", "garden-now", 10, frames=frozenset({"frame:hall", "frame:kitchen"}))
    view = runtime.advance(11)
    run = get_run(view, admission.run_id)
    assert run.participants == {"frame:hall", "frame:kitchen", "actuator:lamp"}
    assert _targets(view, admission.run_id) == {"frame:hall", "frame:kitchen", "actuator:lamp"}
    assert view.for_target("frame:den").scene_id == "calm"
    assert view.for_target("frame:hall").scene_id == "garden-child"   # the child's, admitted later
    assert view.for_target("frame:kitchen").scene_id == "garden"


def test_narrowing_keeps_actuators():
    """Show now chooses Frames, never Actuators: the Scene's actuator contributions stay as authored.
    Mutation probe: drop actuator contributions in `narrowed` too -> the lamp gets no Intent."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    admission = runtime.activate("garden", "garden-now", 0, frames=frozenset({"frame:kitchen"}))
    view = runtime.advance(1)
    assert _targets(view, admission.run_id) == {"frame:kitchen", "actuator:lamp"}
    assert view.for_target("actuator:lamp").run_id == admission.run_id


@pytest.mark.parametrize("frames", [frozenset({"frame:hall", "frame:attic"}), frozenset({"frame:attic"}),
                                    frozenset({"actuator:lamp"}), frozenset()])
def test_frames_not_in_scene_refused(frames):
    """A chosen Frame the Scene does not target is refused, and nothing changes; so is no Frame.
    Mutation probe: accept the superset -> attic is admitted."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    with pytest.raises(RuntimeConflict) as refused:
        runtime.activate("garden", "garden-now", 0, frames=frames)
    assert refused.value.code == "frames_not_in_scene"
    assert (runtime._state.runs, runtime._state.admissions) == ({}, {})


def test_an_unknown_scene_is_refused_by_its_code():
    runtime = Runtime(house=UTC_HOUSE)
    with pytest.raises(RuntimeConflict) as refused:
        runtime.activate("ghost", "ghost-now", 0, frames=frozenset({"frame:hall"}))
    assert refused.value.code == "unknown_scene"


HALL, KITCHEN, DEN = "frame:hall", "frame:kitchen", "frame:den"


@pytest.mark.parametrize(("playing", "chosen", "repeat", "status", "left"), [
    # ignore: only when one Run of the Scene already covers every chosen Frame.
    ({HALL, KITCHEN}, {HALL}, "ignore", "ignored", {"first"}),
    ({HALL}, {HALL, KITCHEN}, "ignore", "admitted", {"first", "second"}),
    ({HALL}, {KITCHEN}, "ignore", "admitted", {"first", "second"}),
    # restart: cancels only the Runs of the Scene whose Frames are all chosen.
    ({HALL}, {HALL, KITCHEN}, "restart", "admitted", {"second"}),
    ({HALL, KITCHEN}, {HALL}, "restart", "admitted", {"first", "second"}),
    ({DEN}, {HALL}, "restart", "admitted", {"first", "second"}),
    # queue: waits for the Runs of the Scene on any chosen Frame.
    ({HALL, KITCHEN}, {KITCHEN, DEN}, "queue", "queued", {"first"}),
    ({HALL}, {DEN}, "queue", "admitted", {"first", "second"}),
])
def test_repeat_policies_judge_per_frame(playing, chosen, repeat, status, left):
    """Repeat scope per Frames (0036 as built), a row per case.
    Mutation probe: make `restart` cancel every Run of the Scene -> the row keeping "first" fails."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    first = runtime.activate("garden", "first", 0, frames=frozenset(playing))
    second = runtime.activate("garden", "second", 10, frames=frozenset(chosen), repeat=repeat, expires_at=1000)
    assert second.status == status
    view = runtime.advance(11)
    live = {run.activation_id for run in view.runs if run.parent_id is None and run.phase == "body"}
    assert live == left
    if status == "ignored":
        assert second.run_id == first.run_id


def test_a_queued_show_now_starts_on_its_frames_when_the_run_on_them_ends():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    first = runtime.activate("garden", "first", 0, frames=frozenset({HALL}))
    runtime.activate("garden", "second", 10, frames=frozenset({HALL, DEN}), repeat="queue",
                     expires_at=1000, ends_at=900, by="person:matt")
    runtime.finish(first.run_id, 20)
    view = runtime.advance(200)
    second = next(run for run in view.runs if run.activation_id == "second")
    assert second.participants == {HALL, DEN, "actuator:lamp"}
    assert (second.ends_at, second.started_by) == (900, "person:matt")


def test_show_now_finishes_at_its_end():
    """The Run ends at its end by natural completion (its 3600 s fall on a turn's cut here), then
    the schedule's current state is revealed; the view serves its end and starter. Mutation probe:
    leave `stop_at` ignoring `ends_at` -> the Run never ends."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    runtime.set_scene(Scene(scene_id="calm", loop=True, contributions=(media("frame:hall", "calm:v1"),)))
    runtime.set_default_scene("calm", 0)
    admission = runtime.activate("garden", "garden-now", 0, frames=frozenset({HALL}), ends_at=3600,
                                 by="person:matt")
    run = get_run(runtime.advance(10), admission.run_id)
    assert (run.ends_at, run.started_by) == (3600, "person:matt")
    assert runtime.advance(3599).for_target(HALL).root_id == admission.run_id
    ended = get_run(runtime.advance(3600), admission.run_id)
    assert (ended.phase, ended.finish_requested_at, ended.ended_at) == ("completed", 3600, 3600)
    assert runtime.advance(3601).for_target(HALL).scene_id == "calm"


def test_a_show_now_s_end_cuts_the_turn_on_screen_and_is_the_end_served():
    """A Show now's end of 60 s on a Scene of 120 s turns ends the Run at 60 s, and the end the view
    serves from its first instant is that same 60 s (bench of 2026-12-12, errata E-LM-F-11: asked
    60 s, ran 120 s while Home said the 60 s); its child Scene ends with it. Back to normal (Finish)
    serves the end it keeps, its turn's cut. Mutation probe: end the body at the turn's cut (`body_done_at = cycle_end`)
    -> the hall shows the Show now until 120 s."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall(cycle_seconds=120))
    runtime.set_scene(Scene(scene_id="calm", loop=True, contributions=(media("frame:hall", "calm:v1"),)))
    runtime.set_default_scene("calm", 0)
    admission = runtime.activate("garden", "garden-now", 0, frames=frozenset({HALL}), ends_at=60)
    assert get_run(runtime.advance(1), admission.run_id).ends_at == 60
    showing = runtime.advance(59).for_target(HALL)
    assert (showing.root_id, showing.interval_end) == (admission.run_id, 60)
    assert runtime.advance(61).for_target(HALL).scene_id == "calm"
    assert get_run(runtime.advance(61), admission.run_id).ended_at == 60

    # Back to normal (Finish) lets the turn on screen play to its cut, and serves that end.
    stopped = Runtime(house=UTC_HOUSE)
    stopped.set_scene(_wall(cycle_seconds=120))
    stopped.set_scene(Scene(scene_id="calm", loop=True, contributions=(media("frame:hall", "calm:v1"),)))
    stopped.set_default_scene("calm", 0)
    run = stopped.activate("garden", "garden-now", 0, frames=frozenset({HALL})).run_id
    assert get_run(stopped.advance(1), run).ends_at is None
    assert get_run(stopped.finish(run, 20), run).ends_at == 120
    assert get_run(stopped.advance(121), run).ended_at == 120


def test_a_show_now_s_end_inside_a_dissolve_ends_there_with_no_photo_dissolving_in():
    """A Show now's chosen end at 8.5 s, inside where the next photo would dissolve in (cross-fade 3 s, 10 s
    turns): the first turn is the last, cut at 8.5 s and fading out to it; no photo dissolves in to
    snap back. Mutation probe: let the dissolve rule decide (`_last_turn` ignoring `ends_at`) -> a
    second turn is planned."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=10, loop=True, transition=CROSS,
                            contributions=(media(),)))
    run = runtime.activate("scene", "scene", 0, ends_at=8.5).run_id
    assert _turns(runtime, 30) == [("body", 0, 0, 3, 3)]
    assert get_run(runtime.advance(1), run).ends_at == 8.5
    assert get_run(runtime.advance(9), run).ended_at == 8.5


def _one(*, cycle=10.0, loop=True, transition=None, duration=None, ending=0.0, children=()):
    """A Runtime with one Scene "scene" on frame:left (`ending` its ending's seconds)."""
    runtime = Runtime(house=UTC_HOUSE)
    outro = {"outro_seconds": ending, "outro_contributions": (media(after_end="keep_nothing"),)} if ending else {}
    runtime.set_scene(Scene(scene_id="scene", cycle_seconds=cycle, loop=loop, duration_seconds=duration,
                            transition=transition or Transition(), children=children,
                            contributions=(media(),), **outro))
    return runtime


def _child(delay, cycle, *, loop=False):
    return Child(scene=Scene(scene_id=f"child-{delay}", cycle_seconds=cycle, loop=loop,
                             contributions=(media("frame:right"),)), delay_seconds=delay)


def _served_and_kept(runtime, run, steps, *, look_at, until):
    """The end `run` serves at `look_at`, after `steps` (instant, "finish" | "cancel"), and the
    instant the Runtime ends it, read after `until`."""
    for at, command in steps:
        getattr(runtime, command)(run, at)
    served = get_run(runtime.advance(look_at), run).ends_at
    return served, get_run(runtime.advance(until), run).ended_at


@pytest.mark.parametrize(("case", "build", "ends_at", "steps", "look_at", "expected"), [
    # A duration on a turn's cut ends the turn before it; one mid-turn plays the turn to its cut;
    # one inside a dissolve lets the photo dissolving in play its turn.
    ("duration on a cut", lambda: _one(duration=30), None, (), 1, 30),
    ("duration mid-turn", lambda: _one(duration=25), None, (), 1, 30),
    ("duration in a dissolve", lambda: _one(duration=28.5, transition=CROSS), None, (), 1, 40),
    # Floats: a cut the quotient's floor lands one turn short of (3 turns of 5.6 s), and a stop
    # just before a cut it lands one turn past (7 turns of 1.1 s).
    ("duration on a float cut", lambda: _one(cycle=5.6, duration=3 * 5.6,
                                             transition=Transition(style="cross_fade", seconds=0.5)),
     None, (), 1, 3 * 5.6),
    ("duration just before a float cut", lambda: _one(cycle=1.1, duration=math.nextafter(7 * 1.1, 0)),
     None, (), 0.5, 7 * 1.1),
    # A Show now's chosen end cuts the turn; Finish before it lets its turn play to the earlier of
    # its cut and the chosen end, also from inside a dissolve.
    ("chosen end, Finish before it", lambda: _one(cycle=120), 60, ((20, "finish"),), 21, 60),
    ("chosen end, Finish inside a dissolve", lambda: _one(transition=CROSS), 15, ((8.5, "finish"),), 9, 15),
    # An ending plays after the body, served before it and while it plays.
    ("ending, served before it", lambda: _one(duration=25, ending=4), None, (), 1, 34),
    ("ending, served while it plays", lambda: _one(duration=25, ending=4), None, (), 31, 34),
    # A Scene that does not loop ends with its turn, whatever stop is later or none at all.
    ("no loop, chosen end after its turn", lambda: _one(loop=False), 30, (), 1, 10),
    ("no loop, no stop", lambda: _one(loop=False), None, (), 1, 10),
    # A Run waits for its child Runs: one playing past its body, and one its body launches later.
    ("a child outliving Finish", lambda: _one(loop=False, children=(_child(3, 20),)), None,
     ((5, "finish"),), 6, 23),
    ("a child still to come", lambda: _one(duration=25, children=(_child(3, 20),)), None, (), 1, 43),
    ("no child after its finish", lambda: _one(duration=25, children=(_child(6, 20),)), None, (), 1, 36),
    ("an ending after a child, served while it plays",
     lambda: _one(loop=False, ending=4, children=(_child(3, 20),)), None, (), 24, 27),
    ("a looping child still to come", lambda: _one(duration=25, children=(_child(3, 7, loop=True),)),
     None, (), 1, 31),
    ("a looping child its parent's stop reaches", lambda: _one(duration=25, children=(_child(3, 7, loop=True),)),
     None, (), 5, 31),
    # Cancel ends it at once.
    ("cancel", lambda: _one(duration=25), None, ((5, "cancel"),), 6, 5),
])
def test_every_run_serves_the_end_it_keeps(case, build, ends_at, steps, look_at, expected):
    """The end a Run serves (`RunView.ends_at`, Home's "until") is the instant the Runtime ends it,
    by the stops it has then: one rule (`_Run.body_end`) both ends the body and serves its end
    (verifier of 2026-12-13: a Scene that does not loop served 30 or None and ended at 10; a Run
    whose child outlived Finish served 10 and ended at 23). Mutation probes: drop the turn-cut return,
    the float corrections, the chosen end's `min`, the no-loop return, the children or the ending
    from `_released_at` -> a case fails."""
    runtime = build()
    run = runtime.activate("scene", "scene", 0, ends_at=ends_at).run_id
    assert _served_and_kept(runtime, run, steps, look_at=look_at, until=200) == (expected, expected), case


@pytest.mark.parametrize("transition", [Transition(style="fade_out_and_in", seconds=4),
                                        Transition(style="cross_fade", seconds=4)])
def test_a_turn_a_chosen_end_cuts_short_fades_within_it(transition):
    """A Show now's end 1 s into its first turn (4 s transitions, 10 s turns): the photo's fades fit
    in that 1 s. Mutation probes: fade out and in over half the Transition's seconds, or a
    cross-fade in over all of them, whatever the turn's length -> its fades outlast the turn."""
    runtime = _one(transition=transition)
    runtime.activate("scene", "scene", 0, ends_at=1)
    [(phase, start, shows_from, fade_in, fade_out)] = _turns(runtime, 5)
    assert (phase, start, shows_from) == ("body", 0, 0)
    assert 0 < fade_in + fade_out <= 1


def test_back_to_normal_before_a_chosen_end_wakes_the_scheduler_at_that_end():
    """Finish at 20 on a Show now ending at 60 on 120 s turns: the Runtime's next event is the
    chosen end, the cut of the turn on screen, so the scheduler wakes there with no timer.
    Mutation probe: list the turn's own cut (`cycle_end`) as the event -> it wakes at 120."""
    runtime = _one(cycle=120)
    run = runtime.activate("scene", "scene", 0, ends_at=60).run_id
    runtime.finish(run, 20)
    assert runtime.next_event_at(20) == 60


def test_an_end_before_the_start_is_refused():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    with pytest.raises(ValueError):
        runtime.activate("garden", "garden-now", 100, frames=frozenset({HALL}), ends_at=100)


def test_replace_keeps_narrowing_end_and_by():
    """Save and apply now keeps a Show now's Frames, its end and its starter on its successor.
    Mutation probe: drop `frames` in `_replace` -> the successor reaches den."""
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    first = runtime.activate("garden", "garden-now", 0, frames=frozenset({HALL, KITCHEN}), ends_at=3600,
                             by="person:matt")
    runtime.save_scene_and_apply_now(_wall(revision=2, cycle_seconds=30), 100)
    view = runtime.advance(101)
    successor = next(run for run in view.runs if run.parent_id is None and run.phase == "body"
                     and run.run_id != first.run_id)
    assert successor.scene_revision == 2
    assert successor.participants == {HALL, KITCHEN, "actuator:lamp"}
    assert (successor.ends_at, successor.started_by) == (3600, "person:matt")
    state = runtime._state.runs[successor.run_id]
    assert state.frames == {HALL, KITCHEN}


def test_a_show_now_state_restores_and_compares_equal_to_itself():
    runtime = Runtime(house=UTC_HOUSE)
    runtime.set_scene(_wall())
    runtime.activate("garden", "garden-now", 0, frames=frozenset({DEN, HALL, KITCHEN}), ends_at=60, by="a")
    state = runtime.export_state()
    assert json.loads(json.dumps(state)) == Runtime.restore(state, house=UTC_HOUSE).export_state()
    assert next(iter(state["runs"].values()))["frames"] == [DEN, HALL, KITCHEN]
