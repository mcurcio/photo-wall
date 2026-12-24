"""A video plays to its end (decision 0043): its Frame alone waits, then rejoins the Scene's turns,
through the real Runtime and Planner, pass after pass as coordination runs them."""

from __future__ import annotations

import hashlib
from uuid import UUID

import pytest
from support.frame_outputs import frame_outputs_of
from support.house_time import UTC_HOUSE
from support.position import LIGHTING
from test_planner_wall_assignment import POOL, PROFILES, UNCERTAINTY, FrameSetup, photo, scene

from central.catalog import Candidate, SourcePool
from central.planner import Projection, project
from central.runtime import Contribution, Runtime, Scene, Transition
from central.wall_actions.model import Skip, WallActions
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.order import PhotoShowing, PoolLines, WallHistory
from central.wall_plan.selection import SceneSelection
from contracts.models import Layer, OutputBinding, Variant

ONE = {"a": FrameSetup("wide")}
FADE = Transition(seconds=2)


def video(asset: str, seconds: float, *, captured: float = 0, prepared: bool = True) -> Candidate:
    variant = Variant(asset_id=asset, recipe_id="e" * 64, sha256=hashlib.sha256(asset.encode()).hexdigest(),
                      size=10, media_type="video/mp4", width=1920, height=1080, duration=seconds)
    return Candidate(asset_id=asset, kind="video", original_width=1920, original_height=1080,
                     captured_at=captured, duration=seconds, variant=variant if prepared else None)


class Wall:
    """Coordination's part: every unexpired offer's layers are the locks, the latest offer's ids the
    offered, and what was selected is the history."""

    def __init__(self, instance: Runtime, frames: dict[str, FrameSetup], photos, *, horizon: float = 300) -> None:
        self.instance, self.frames, self.photos, self.horizon = instance, frames, photos, horizon
        self.locks: dict[str, Layer] = {}
        self.offered: frozenset[str] = frozenset()
        self.selected: list[PhotoShowing] = []
        self.actions = WallActions()

    def at(self, now: float) -> Projection:
        self.instance.advance(now)
        self.locks = {key: layer for key, layer in self.locks.items() if layer.end > now}
        result = project(
            self.instance, now,
            bindings_by_player={"player": tuple(OutputBinding(
                output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
                for frame in self.frames)},
            lines=PoolLines({POOL: SourcePool(source_ref=POOL, ready=True, candidates=tuple(self.photos))}),
            authored_candidates={each.asset_id: each for each in self.photos},
            locked_assignments=self.locks, history=WallHistory(selected=tuple(self.selected)),
            horizon_seconds=self.horizon, plan_seconds=3600, max_clock_uncertainty=UNCERTAINTY,
            settings=FitSettings(), actions=self.actions, offered=self.offered,
            frame_outputs=frame_outputs_of({
                frame: (PROFILES[setup.shape].width_px, PROFILES[setup.shape].height_px)
                for frame, setup in self.frames.items()}, inches=24, video=True))
        layers = result.for_player("player").layers
        self.locks.update({layer.assignment_id: layer for layer in layers})
        self.offered = frozenset(layer.assignment_id for layer in layers)
        by_id = {layer.assignment_id: layer for layer in layers}
        self.selected += [PhotoShowing(
            assignment_id=s.assignment_id, asset_id=s.asset_id, frame_id=by_id[s.assignment_id].frame_id,
            scene_id=s.scene_id, pass_number=s.pass_number, start=by_id[s.assignment_id].start,
            end=by_id[s.assignment_id].end, fade_in=0, after_end="leave_as_is")
            for s in result.selections if s.asset_id is not None and s.scene_id is not None]
        assert not [d for d in result.diagnostics if d.code in ("lock_stale_authority", "intent_refused")]
        return result


def shown(projection: Projection, frame: str = "a", until: float = 200) -> list[tuple]:
    return [(entry.asset_id, entry.start, entry.end) for entry in projection.plan
            if entry.frame_id == frame and entry.start < until]


def drawn(projection: Projection, frame: str = "a") -> list[Layer]:
    return sorted((layer for layer in projection.for_player("player").layers
                   if layer.frame_id == frame and layer.presentation == "media"), key=lambda layer: layer.start)


def pictures(*first: Candidate) -> list[Candidate]:
    """The candidates in this order (the Scene plays newest first), then plain photos."""
    rest = [photo(f"p{n:02}", "wide") for n in range(40)]
    return [each.model_copy(update={"captured_at": 1000.0 - n}) for n, each in enumerate((*first, *rest))]


@pytest.mark.parametrize(("seconds", "after"), [
    (62, 90),     # 28 s of its last turn left: the next photo takes them
    (50, 90),     # 10 s left, under half a turn: it takes the next turn too
    (10, 30),     # a short one plays once, never again to fill its turn
    (30, 60),     # exactly a turn
])
def test_a_video_plays_once_to_its_end_then_its_frame_rejoins(seconds, after):
    wall = Wall(scene(ONE), ONE, pictures(video("v", seconds)))
    rows = shown(wall.at(0))
    assert rows[:3] == [("v", 0, seconds), ("p00", seconds, after), ("p01", after, after + 30)]


def test_only_the_videos_frame_waits():
    frames = {"a": FrameSetup("wide"), "b": FrameSetup("wide"), "c": FrameSetup("tall")}
    talls = [photo(f"t{n}", "tall") for n in range(30)]
    result = Wall(scene(frames), frames, pictures(video("v", 62)) + talls).at(0)
    with_video = next(frame for frame in frames if any(row[0] == "v" for row in shown(result, frame)))
    for frame in frames:
        spans = [row[1:] for row in shown(result, frame, 180)]
        if frame == with_video:
            assert spans == [(0, 62), (62, 90), (90, 120), (120, 150), (150, 180)]
        else:
            assert spans == [(n * 30, n * 30 + 30) for n in range(6)]


def test_videos_follow_each_other_whatever_the_seconds_per_photo():
    wall = Wall(scene(ONE, cycle=3600), ONE, [video("v", 62, captured=2), video("w", 45, captured=1)])
    assert shown(wall.at(0)) == [("v", 0, 62), ("w", 62, 107), ("v", 107, 169), ("w", 169, 214)]


def test_the_transition_runs_over_a_videos_last_seconds():
    layers = drawn(Wall(scene(ONE, transition=FADE), ONE, pictures(video("v", 62), video("w", 45))).at(0))
    assert [(layer.start, layer.end, layer.fade_in, layer.fade_out) for layer in layers[:3]] == [
        (0, 62, 2, 0), (60, 105, 2, 0), (103, 120, 2, 0)]
    assert [layer.media_origin for layer in layers[:2]] == [0, 60]
    assert layers[1].position(105) == 45


def test_fading_through_black_a_video_fades_out_at_its_own_end():
    wall = Wall(scene(ONE, transition=Transition(style="fade_out_and_in", seconds=2)), ONE,
                pictures(video("v", 62)))
    first, second = drawn(wall.at(0))[:2]
    assert (first.end, first.fade_out, second.start, second.fade_in) == (62, 1, 62, 1)


@pytest.mark.parametrize("transition", [Transition(), FADE])
@pytest.mark.parametrize("horizon", [60, 300])
def test_every_pass_keeps_what_was_offered_and_leaves_no_gap(transition, horizon):
    """Passes at odd instants, inside, across and after videos: an offered layer never changes or
    goes, and one picture follows the other on the Frame with nothing between."""
    clips = [video("v", 62), video("w", 7), video("x", 131.3), video("y", 44.9)]
    wall = Wall(scene(ONE, transition=transition), ONE, pictures(*clips), horizon=horizon)
    offered: dict[str, Layer] = {}
    now = 0.0
    while now < 700:
        layers = drawn(wall.at(now))
        for key, layer in offered.items():
            if layer.end > now:
                assert layer == next(each for each in layers if each.assignment_id == key), (now, layer)
        offered.update({layer.assignment_id: layer for layer in layers})
        now += 11.7
    every = sorted(offered.values(), key=lambda layer: layer.start)
    for earlier, later in zip(every, every[1:]):
        assert later.start == pytest.approx(earlier.end - transition.seconds)
    lasted = {layer.variant.asset_id: layer.end - layer.start for layer in every
              if layer.variant.duration is not None}
    assert lasted == pytest.approx({"v": 62, "w": 7, "x": 131.3, "y": 44.9})


def test_an_unprepared_video_is_planned_at_its_length():
    wall = Wall(scene(ONE), ONE, pictures(*[photo(f"n{n}", "wide") for n in range(3)],
                                          video("v", 62, prepared=False)), horizon=60)
    entry = next(entry for entry in wall.at(0).plan if entry.asset_id == "v")
    assert (entry.start, entry.end, entry.state) == (90, 152, "tentative")


def _show(frames=ONE, **fields) -> Runtime:
    """The Default Scene of photos beneath a Show now of the pool."""
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(Scene(scene_id="show", **{"cycle_seconds": 30, "loop": True,
        "selection": SceneSelection(order="newest_first"), "contributions": tuple(
        Contribution(target=f"frame:{frame}", source_refs=(POOL,)) for frame in frames), **fields}))
    return instance


def test_a_video_outlives_a_show_that_finishes_and_a_scene_played_once():
    for loop in (True, False):
        instance = _show(loop=loop)
        instance.activate("show", "run", 0)
        wall = Wall(instance, ONE, pictures(video("v", 62)))
        before = drawn(wall.at(1))[0]
        if loop:
            run = instance.advance(5).runs[0].run_id
            instance.finish(run, 5)
        for now in (10, 31, 61):
            assert [(layer.assignment_id, layer.end) for layer in drawn(wall.at(now))] == [
                (before.assignment_id, 62)]
        assert drawn(wall.at(63)) == []


def test_a_cancelled_shows_video_goes_at_once():
    instance = _show()
    instance.activate("show", "run", 0)
    wall = Wall(instance, ONE, pictures(video("v", 62)))
    wall.at(1)
    wall.at(35)
    instance.cancel(instance.advance(36).runs[0].run_id, 36)
    assert drawn(wall.at(37)) == []


def test_the_end_a_person_chose_and_a_scenes_ending_cut_a_video():
    instance = _show()
    instance.activate("show", "run", 0, ends_at=40)
    assert shown(Wall(instance, ONE, pictures(video("v", 62))).at(0)) == [("v", 0, 40)]
    ending = _show(loop=False, outro_seconds=10, outro_contributions=(
        Contribution(target="frame:a", kind="black"),))
    ending.activate("show", "run", 0)
    assert drawn(Wall(ending, ONE, pictures(video("v", 62))).at(0))[0].end == 30


def test_skip_withdraws_a_video_for_good_and_a_video_it_brings_plays_to_its_end():
    wall = Wall(scene(ONE), ONE, pictures(video("v", 100), video("w", 50)))
    first = drawn(wall.at(0))[0]
    wall.at(40)
    wall.actions = WallActions(skips=(Skip(
        skip_id=UUID(int=1), frame_id="a", kind="skip", at=70, skipped=first.assignment_id, avoid="v",
        by="console"),))
    layers = drawn(wall.at(70))
    assert first.assignment_id not in {layer.assignment_id for layer in layers}
    assert layers[0].start == 70
    following = layers
    for now in (80, 95, 119):
        kept = drawn(wall.at(now))
        assert [layer for layer in following if layer.end > now] == kept[:len(
            [layer for layer in following if layer.end > now])]
        assert first.assignment_id not in {layer.assignment_id for layer in kept}
        following = kept
    spans = sorted({(layer.start, layer.end) for layer in (*layers, *following)})
    assert all(later[0] == earlier[1] for earlier, later in zip(spans, spans[1:]))


def test_a_player_cut_off_during_a_video_goes_on_from_its_end():
    """The continuation starts as the plan's last picture ends, not at the next turn."""
    projection = Wall(scene(ONE), ONE, [video("v", 62)], horizon=40).at(0)
    proposal = projection.for_player("player")
    assert [layer.end for layer in proposal.layers] == [62]
    continuation, = proposal.continuations
    assert (continuation.start, continuation.seconds) == (62, 30)
