"""A Scene's pace (decision 0054): Each on its own and One video leads, through the real Runtime and
Planner, pass after pass as coordination runs them. In step is tests/test_planner_video.py's."""

from __future__ import annotations

import random
from uuid import UUID

import pytest
from support.house_time import UTC_HOUSE
from test_planner_video import FADE, ONE, Wall, drawn, pictures, shown, video
from test_planner_wall_assignment import POOL, FrameSetup, photo

from central.house_time.model import ClockAt, When
from central.planner import Projection, same_execution
from central.runtime import Child, Contribution, Program, Runtime, Scene, Transition
from central.wall_actions.model import HeldLayer, NeverListed, Pause, Skip, WallActions
from central.wall_plan.selection import SceneSelection
from contracts.models import Layer

OWN = {"kind": "each_on_its_own"}
LONGEST = {"kind": "one_video_leads", "leader": "longest"}
SHORTEST = {"kind": "one_video_leads", "leader": "shortest"}
THREE = {name: FrameSetup("wide") for name in "abc"}
BLACK = Transition(style="fade_out_and_in", seconds=2)


def show(pace: dict, frames=THREE, *, scene_id: str = "show", **fields) -> Runtime:
    instance = Runtime(house=UTC_HOUSE)
    instance.set_scene(paced_scene(pace, frames, scene_id=scene_id, **fields))
    return instance


def paced_scene(pace: dict, frames=THREE, *, scene_id: str = "show", **fields) -> Scene:
    return Scene(scene_id=scene_id, **{
        "pace": pace, "cycle_seconds": 30, "loop": True,
        "selection": SceneSelection(order="newest_first"),
        "contributions": tuple(Contribution(target=f"frame:{frame}", source_refs=(POOL,))
                               for frame in frames), **fields})


def running(pace: dict, photos, frames=THREE, *, horizon: float = 300, ahead: float = 3600,
            ends_at: float | None = None, **fields) -> PacedWall:
    instance = show(pace, frames, **fields)
    instance.activate("show", "run", 0, ends_at=ends_at)
    return PacedWall(instance, frames, photos, horizon=horizon, ahead=ahead)


class PacedWall(Wall):
    """`refused`: Frames whose Player's next offer does not go out, so its latest stays."""

    refused: frozenset[str] = frozenset()

    def at(self, now: float) -> Projection:
        locks, offered, selected = dict(self.locks), self.offered, list(self.selected)
        result = super().at(now)
        if self.refused:
            theirs = {key for key, layer in self.locks.items() if layer.frame_id in self.refused}
            self.locks = {key: layer for key, layer in self.locks.items()
                          if key not in theirs or key in locks}
            self.offered = (self.offered - theirs) | {key for key in offered if key in theirs}
            known = {row.assignment_id for row in selected}
            self.selected = [row for row in self.selected if row.assignment_id in known
                             or row.frame_id not in self.refused]
        return result


def spans(projection: Projection, frame: str, until: float = 200) -> list[tuple[float, float]]:
    return [row[1:] for row in shown(projection, frame, until)]


def fleet(*lengths: float) -> list:
    """Videos of these lengths first, then plain photos."""
    return pictures(*(video(f"v{length:g}", length) for length in lengths))


# --- Each on its own -------------------------------------------------------------------------------

def test_each_frame_moves_on_when_its_own_picture_ends():
    """The owner's case: every Frame running videos of different lengths."""
    clips = [video(f"v{n}", seconds, captured=100 - n)
             for n, seconds in enumerate((62, 45, 20, 33, 71, 18, 50, 27, 90))]
    result = running(OWN, clips).at(0)
    for frame in THREE:
        rows = shown(result, frame, 400)
        assert rows[0][1] == 0
        lengths = {clip.asset_id: clip.duration for clip in clips}
        for (asset, start, end), following in zip(rows, rows[1:]):
            assert end - start == lengths[asset]
            assert following[1] == end


def test_a_photo_shows_for_its_scenes_seconds_after_a_video_with_no_turn_to_rejoin():
    assert shown(running(OWN, fleet(50), ONE).at(0), until=150) == [
        ("v50", 0, 50), ("p00", 50, 80), ("p01", 80, 110), ("p02", 110, 140), ("p03", 140, 170)]


# --- One video leads -------------------------------------------------------------------------------

def test_the_longest_video_leads_and_every_frame_moves_on_together():
    result = running(LONGEST, fleet(62, 20)).at(0)
    for frame in THREE:
        assert spans(result, frame, 150) == [(0, 62), (62, 92), (92, 122), (122, 152)]


def test_a_shortest_video_longer_than_a_photo_still_leads():
    result = running(SHORTEST, fleet(62)).at(0)
    for frame in THREE:
        assert spans(result, frame, 100) == [(0, 62), (62, 92), (92, 122)]


def test_a_photos_seconds_count_when_the_longest_leads():
    assert spans(running(LONGEST, fleet(10)).at(0), "a", 60) == [(0, 30), (30, 60)]


def test_the_shortest_video_leads_whatever_the_photos_seconds():
    result = running(SHORTEST, fleet(62, 20)).at(0)
    for frame in THREE:
        assert spans(result, frame, 100) == [(0, 20), (20, 50), (50, 80), (80, 110)]


@pytest.mark.parametrize("ends_early", ["hold_last", "show_first", "loop"])
def test_what_a_video_that_ends_early_shows(ends_early):
    result = running({**LONGEST, "ends_early": ends_early}, fleet(62, 20)).at(0)
    layers = {layer.variant.asset_id: layer for frame in THREE for layer in drawn(result, frame)}
    assert layers["v20"].ends_early == ends_early
    assert layers["v62"].ends_early == "hold_last"           # the leader does not end early
    assert layers["v20"].position(45) == {"hold_last": 20, "show_first": 0, "loop": 5}[ends_early]


def test_steps_dissolve_together():
    layers = {frame: drawn(running(LONGEST, fleet(62, 20), transition=FADE).at(0), frame)[:3]
              for frame in THREE}
    for of_frame in layers.values():
        assert [(layer.start, layer.end, layer.fade_in, layer.fade_out) for layer in of_frame] == [
            (0, 62, 2, 0), (60, 92, 2, 0), (90, 122, 2, 0)]


def test_a_covered_frame_or_a_quiet_pi_sets_no_length():
    """Only what can be seen sets a step's length (0044)."""
    photos = fleet(62)
    plain = running(LONGEST, photos).at(0)
    leading = next(frame for frame in THREE if shown(plain, frame)[0][0] == "v62")
    wall = running(LONGEST, photos)
    wall.quiet = frozenset({leading})
    assert spans(wall.at(0), leading, 60)[0] == (0, 30)

    covered = running(LONGEST, photos)
    covered.instance.set_scene(paced_scene({"kind": "in_step"}, (leading,), scene_id="over"))
    covered.instance.activate("over", "over", 0, priority=50)
    result = covered.at(0)
    others = [frame for frame in THREE if frame != leading]
    assert all(end - start == 30 for start, end in spans(result, others[0], 60))

    wall = running(LONGEST, photos)
    wall.quiet = frozenset(THREE)
    assert spans(wall.at(0), leading, 60)[0] == (0, 62)       # none can be seen: any may lead


@pytest.mark.parametrize("beneath", THREE)
def test_a_show_beneath_covers_nothing(beneath):
    """Also not on the Frame of the video that leads. Mutation probe: drop the precedence in
    central/planner_paced.py `_covered`."""
    wall = running({"kind": "in_step"}, fleet(62), {beneath: THREE[beneath]})
    wall.frames = THREE
    wall.instance.set_scene(paced_scene(LONGEST, THREE, scene_id="over"))
    wall.instance.activate("over", "over", 0, priority=5)
    top = [layer for frame in THREE for layer in drawn(wall.at(0), frame) if layer.priority == 5]
    assert {layer.end for layer in top if layer.start == 0} == {62}


def test_a_frame_left_out_of_an_offer_joins_the_step_it_missed():
    wall = running(LONGEST, fleet(62, 20))
    wall.refused = frozenset("b")
    wall.at(0)
    wall.refused = frozenset()
    result = wall.at(5)
    assert spans(result, "b", 100) == [(0, 62), (62, 92), (92, 122)]


# --- Whatever the pace -----------------------------------------------------------------------------

@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_a_runs_first_picture_alone_awaits_a_grant(pace):
    wall = running(pace, fleet(62, 20))
    first = wall.at(0)
    assert {cue.interval_end for cue in first.cues} and len(first.cues) == 3
    assert all([layer.awaits_grant for layer in drawn(first, frame)[:2]] == [True, False] for frame in THREE)
    later = wall.at(31)
    assert not later.cues and not any(layer.awaits_grant for frame in THREE for layer in drawn(later, frame))


@pytest.mark.parametrize("pace", [OWN, LONGEST])
def test_a_run_that_finishes_lets_a_begun_picture_end_and_takes_back_the_rest(pace):
    wall = running(pace, fleet(62), ONE)
    before = drawn(wall.at(1))
    run = wall.instance.advance(5).runs[0].run_id
    wall.instance.finish(run, 5)
    for now in (10, 31, 61):
        assert [layer.assignment_id for layer in drawn(wall.at(now))] == [before[0].assignment_id]
    assert drawn(wall.at(63)) == []


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_the_end_a_person_chose_cuts_a_video_and_a_cancelled_shows_goes(pace):
    assert spans(running(pace, fleet(62), ONE, ends_at=40).at(0), "a") == [(0, 40)]
    wall = running(pace, fleet(62), ONE)
    wall.at(1)
    wall.at(35)
    wall.instance.cancel(wall.instance.advance(36).runs[0].run_id, 36)
    assert drawn(wall.at(37)) == []


def test_a_scenes_own_length_ends_a_photo_and_lets_a_video_play_out():
    """A step that begins before the Run's end: its video plays to its end, a photo stops with the Run
    (75 s is over at the end of the third 30 s, as In step)."""
    wall = running(LONGEST, pictures(*(photo(f"q{n}", "wide") for n in range(3)), video("v62", 62)), duration_seconds=75)
    result = wall.at(0)
    lasts = {rows[-1][0]: rows[-1][1:] for rows in (shown(result, frame) for frame in THREE)}
    assert lasts.pop("v62") == (30, 92)
    assert set(lasts.values()) == {(30, 90)}


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_an_ending_covers_a_picture_that_would_play_on(pace):
    wall = running(pace, fleet(62), ONE, outro_seconds=4, outro_contributions=(
        Contribution(target="frame:a", kind="black", after_end="keep_nothing"),))
    wall.at(1)
    wall.instance.finish(wall.instance.advance(5).runs[0].run_id, 5)
    end = drawn(wall.at(6))[0].end
    wall.at(end + 0.5)
    assert drawn(wall.at(end + 1)) == []


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_a_child_scenes_pictures_go_when_it_ends(pace):
    child = paced_scene(pace, ONE, scene_id="kid", cycle_seconds=10, loop=False)
    wall = running(pace, fleet(), ONE, children=(Child(scene=child, delay_seconds=20),), loop=False)
    inside = drawn(wall.at(21))
    assert len({layer.run_id for layer in inside if layer.start <= 21}) == 2
    assert len({layer.run_id for layer in drawn(wall.at(31))}) <= 1


def test_a_runs_last_photo_takes_a_short_rest_and_fades_out():
    result = running(OWN, fleet(50), ONE, transition=FADE, duration_seconds=90).at(0)
    layers = drawn(result)
    assert [(layer.start, layer.end, layer.fade_out) for layer in layers] == [(0, 50, 0), (48, 90, 2)]


def skip(wall: PacedWall, frame: str, at: float, layer: Layer, *, number: int = 1,
         prefer: str | None = None) -> None:
    wall.actions = WallActions(skips=(*wall.actions.skips, Skip(
        skip_id=UUID(int=number), frame_id=frame, kind="previous" if prefer else "skip", at=at,
        skipped=layer.assignment_id, avoid=layer.variant.asset_id, prefer=prefer, by="console")))


def test_each_on_its_own_a_skip_starts_the_next_picture_for_its_whole_length():
    wall = running(OWN, fleet(62, 45), ONE)
    first = drawn(wall.at(0))[0]
    skip(wall, "a", 10, first)
    result = wall.at(10)
    assert spans(result, "a", 100)[:3] == [(10, 40), (40, 70), (70, 100)]
    assert "v62" not in {row[0] for row in shown(result, until=60)}
    assert drawn(wall.at(11)) == drawn(result)


def test_one_video_leads_a_skip_keeps_the_step_also_when_its_leader_goes():
    wall = running(LONGEST, fleet(62, 20))
    first = wall.at(0)
    leading = next(frame for frame in THREE if shown(first, frame)[0][0] == "v62")
    skip(wall, leading, 10, drawn(first, leading)[0])
    result = wall.at(10)
    assert spans(result, leading, 100) == [(10, 62), (62, 92), (92, 122)]
    for frame in THREE:
        if frame != leading:
            assert drawn(result, frame) == [layer for layer in drawn(result, frame)
                                            if layer.assignment_id in wall.offered]
            assert spans(result, frame, 100) == [(0, 62), (62, 92), (92, 122)]


def test_a_skip_keeps_the_step_of_a_lone_frame():
    """Mutation probe: in central/planner_paced.py `_steps`, drop `*each.withdrawn` -> it lasts 30 s."""
    wall = running(LONGEST, fleet(62), ONE, horizon=40)        # nothing after it is offered yet
    skip(wall, "a", 10, drawn(wall.at(0))[0])
    assert spans(wall.at(10), "a", 90) == [(10, 62), (62, 92)]


@pytest.mark.parametrize(("pace", "chosen"), [(LONGEST, "fits"), (SHORTEST, "reaches")])
def test_a_fixed_step_is_filled_without_cutting_or_ending_early(pace, chosen):
    """With 38 s of a 48 s step left: the longest leads, so a video that ends in time; the shortest
    leads, so one that reaches the end. Mutation probe: let any video through
    (central/wall_plan/assignment.py `_finishes`)."""
    clips = [video("lead", 48, captured=9), *([video("long", 90, captured=8), video("fits", 20, captured=7)]
             if chosen == "fits" else [video("short", 9, captured=8), video("reaches", 90, captured=7)])]
    wall = running(pace, clips[:1], ONE, horizon=20, ahead=48)
    wall.at(0)
    wall.photos = clips
    skip(wall, "a", 10, drawn(wall.at(1))[0])
    assert shown(wall.at(10), until=11) == [(chosen, 10, 48)]


def test_a_skip_and_never_show_leave_the_other_pictures():
    """One video leads: only the picture skipped goes. Never show leaves the one on screen."""
    wall = running(LONGEST, fleet(62, 20))
    before = drawn(wall.at(0), "b")
    skip(wall, "b", 10, before[0])
    assert drawn(wall.at(10), "b")[1:len(before)] == before[1:]
    wall = running(LONGEST, fleet(62), ONE)
    before = drawn(wall.at(0))
    listed = before[0].variant.asset_id
    wall.actions = WallActions(never={listed: NeverListed(entry_id=UUID(int=1), listed_at=5)})
    assert drawn(wall.at(5))[:len(before)] == before


def test_each_on_its_own_what_followed_a_never_shown_video_is_laid_anew():
    clips = pictures(photo("first", "wide"), video("v45", 45))
    wall = running(OWN, clips, ONE)
    before = drawn(wall.at(0))
    assert before[1].variant.asset_id == "v45"
    wall.actions = WallActions(never={"v45": NeverListed(entry_id=UUID(int=1), listed_at=5)})
    assert spans(wall.at(5), "a", 100) == [(0, 30), (30, 60), (60, 90), (90, 120)]


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
@pytest.mark.parametrize("asked", ["skip", "previous"])
def test_a_skip_or_previous_during_a_dissolve_starts_at_the_press(pace, asked):
    """The incoming picture is the one skipped, and its turn starts after the press. Mutation probe: in
    central/planner_paced.py `_stand`, withdraw by `each.turn` -> a picture already part-faded, and
    not the one asked for."""
    wall = running(pace, fleet(), ONE, transition=FADE)
    wall.at(0)
    outgoing, incoming = drawn(wall.at(29))[:2]
    assert incoming.start == 28
    skip(wall, "a", 29, incoming, prefer=outgoing.variant.asset_id if asked == "previous" else None)
    picture = drawn(wall.at(29))[0]
    assert picture.start == 29
    if asked == "previous":
        assert picture.variant.asset_id == outgoing.variant.asset_id
    else:
        assert picture.variant.asset_id != incoming.variant.asset_id


def test_one_video_leads_a_late_skip_runs_through_the_next_step():
    wall = running(LONGEST, fleet(62))
    first = wall.at(0)
    skip(wall, "b", 50, drawn(first, "b")[0])
    for now in (50, 55, 63):
        assert (50, 92) in spans(wall.at(now), "b")
    assert spans(wall.at(64), "b", 150)[-2:] == [(92, 122), (122, 152)]


@pytest.mark.parametrize("pace", [OWN, LONGEST])
def test_previous_brings_the_picture_asked_for(pace):
    wall = running(pace, fleet(62), ONE)
    wall.at(0)
    second = drawn(wall.at(70))[0]
    skip(wall, "a", 71, second, prefer="v62")
    asset, start, end = shown(wall.at(71), until=72)[0]
    assert (asset, start, end) == ("v62", 71, 133 if pace == OWN else 92)


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_never_show_replaces_a_coming_picture(pace):
    wall = running(pace, fleet(62, 20), ONE)
    before = drawn(wall.at(0))
    listed = before[2].variant.asset_id
    wall.actions = WallActions(never={listed: NeverListed(entry_id=UUID(int=1), listed_at=5)})
    after = drawn(wall.at(5))
    assert after[:2] == before[:2]
    assert listed not in {layer.variant.asset_id for layer in after}
    assert after[2].start == before[2].start
    if pace != OWN:
        assert after[2].end == before[2].end and after[3:] == before[3:]


def _pause(layer: Layer, started: float, ends: float, ended: float | None = None) -> WallActions:
    return WallActions(pauses=(Pause(
        pause_id=UUID(int=9), frame_ids=(layer.frame_id,), started_at=started, ends_at=ends,
        ended_at=ended, by="console", held=(HeldLayer(
            frame_id=layer.frame_id, asset_id=layer.variant.asset_id, layer=layer),)),))


def test_a_paused_frame_leaves_the_steps_and_carry_on_joins_the_one_playing():
    wall = running(LONGEST, fleet(62))
    first = drawn(wall.at(0), "b")[0]
    wall.actions = _pause(first, 10, 500)
    result = wall.at(10)
    assert [(layer.start, layer.end) for layer in drawn(result, "b")] == [(10, 500)]
    assert spans(result, "a", 100) == [(0, 62), (62, 92), (92, 122)]
    wall.at(65)
    wall.actions = _pause(first, 10, 500, ended=70)
    result = wall.at(70)
    assert spans(result, "b", 130) == [(70, 92), (92, 122), (122, 152)]


@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST])
def test_a_pause_never_starts_a_later_show_early(pace):
    """A Schedule due after the pause starts at its own time. Mutation probe: let the pause hold a Run
    not started by its end (central/planner_paced.py `_stand`)."""
    wall = running({"kind": "in_step"}, fleet(), ONE)
    wall.instance.set_scene(paced_scene(pace, ONE, scene_id="evening"))
    wall.instance.create_program(Program(program_id="p", name="p", scene_id="evening", priority="special-event", when=When(
        days=("mon", "tue", "wed", "thu", "fri", "sat", "sun"), start=ClockAt(time="00:20"),
        end=ClockAt(time="00:40"))), 0)
    wall.at(1000)
    wall.actions = _pause(drawn(wall.at(1001))[0], 1002, 1062)
    evening = [layer for layer in drawn(wall.at(1002)) if layer.priority > 0]
    assert evening and min(layer.start for layer in evening) == 1200


@pytest.mark.parametrize("pace", [LONGEST, SHORTEST])
def test_carry_on_of_a_whole_paused_show_plays_on_at_once(pace):
    """Every Frame paused, so no step is playing: photo lengths up to what was already offered.
    Mutation probe: in central/planner_paced.py `_steps`, one step to it -> a photo for 230 s."""
    wall = running(pace, fleet())
    first = wall.at(5)
    held = tuple(HeldLayer(frame_id=frame, asset_id=drawn(first, frame)[0].variant.asset_id,
                           layer=drawn(first, frame)[0]) for frame in THREE)
    pause = Pause(pause_id=UUID(int=9), frame_ids=tuple(THREE), started_at=10, ends_at=250, by="console", held=held)
    wall.actions = WallActions(pauses=(pause,))
    wall.at(10)
    wall.actions = WallActions(pauses=(pause.model_copy(update={"ended_at": 20}),))
    for now in (20, 21, 60):
        for frame in THREE:
            assert {end - start for start, end in spans(wall.at(now), frame, 240) if end <= 200} == {30}


def test_each_on_its_own_fills_from_a_pauses_end_to_what_was_offered():
    wall = running(OWN, fleet(62), ONE)
    first = drawn(wall.at(0))[0]
    wall.actions = _pause(first, 10, 100)
    assert spans(wall.at(10), "a", 170) == [(10, 100), (100, 122), (122, 152), (152, 182)]
    wall.actions = _pause(first, 10, 100, ended=20)
    assert spans(wall.at(20), "a", 100)[:3] == [(20, 50), (50, 80), (80, 100)]


def test_the_wall_plans_limit_shortens_a_paced_plan():
    clips = [video(f"c{n}", 1.5, captured=100 - n) for n in range(40)]
    result = running(OWN, clips, {f"f{n}": FrameSetup("wide") for n in range(8)}, ahead=3600).at(0)
    assert [d.reason for d in result.diagnostics if d.code == "plan_shortened"] == ["slots"]
    assert result.cut is not None and all(entry.start < result.cut for entry in result.plan)
    assert all(layers for layers in (drawn(result, f"f{n}") for n in range(8)))


# --- Cut off from Central ----------------------------------------------------------------------------

def test_a_cut_off_player_repeats_whole_steps():
    wall = running(LONGEST, fleet(62, 20), horizon=100)
    result = wall.at(0)
    lists = {each.output_id: each for each in result.for_player("player").continuations}
    layers = {layer.assignment_id: layer for layer in result.for_player("player").layers}
    assert len(lists) == 3
    for each in lists.values():
        assert each.keeps_steps and each.start == max(layer.end for layer in layers.values())
        assert [layers[name].end - layers[name].start for name in each.photos] == [62, 30, 30]
    own = running(OWN, fleet(62), ONE, horizon=100).at(0).for_player("player").continuations
    assert [each.keeps_steps for each in own] == [False]


def test_a_picture_a_skip_brought_is_no_whole_step():
    wall = running(LONGEST, fleet(62, 20), horizon=100)
    skip(wall, "b", 10, drawn(wall.at(0), "b")[0])
    result = wall.at(10)
    brought = drawn(result, "b")[0]
    listed = next(each for each in result.for_player("player").continuations if each.output_id == "out-b")
    assert brought.start == 10 and brought.assignment_id not in listed.photos and listed.photos


# --- Walls at random -------------------------------------------------------------------------------

@pytest.mark.parametrize("pace", [OWN, LONGEST, SHORTEST, {**LONGEST, "ends_early": "loop"}],
                         ids=["own", "longest", "shortest", "loop"])
@pytest.mark.parametrize("seed", range(12))
def test_random_paced_walls_keep_what_was_offered(pace, seed):
    """Videos of any length among photos, passes at odd instants, refused offers, Skips, Previous,
    Never show, pauses: no offered layer goes but by an action, none comes back as another picture
    under its id, each Frame's pictures follow each other with no gap, and at One video leads Frames
    no action touched change together.

    Mutation probe: in central/planner_paced.py `_Filler.add`, name a picture without its turn -> an
    id comes back as another picture."""
    dice = random.Random(seed)
    frames = {name: FrameSetup("wide") for name in "abcd"[:dice.choice((1, 2, 3, 4))]}
    transition = dice.choice((Transition(), FADE, BLACK))
    lead = transition.seconds if transition.style == "cross_fade" else 0
    clips = [video(f"m{n:02}", round(dice.uniform(dice.choice((5, 32)), 130), 1), captured=1000 - n)
             if dice.random() < 0.5 else photo(f"m{n:02}", "wide", captured=1000 - n) for n in range(30)]
    wall = running(pace, clips, frames, transition=transition, horizon=dice.choice((60, 300)), ahead=600)
    pressing = seed % 3 != 0
    ever: dict[str, Layer] = {}
    standing: dict[str, dict[str, Layer]] = {frame: {} for frame in frames}
    touched: set[str] = set()
    now, number = 0.0, 0
    while now < 400:
        wall.refused = frozenset(frame for frame in frames if len(frames) > 1 and now > 0
                                 and dice.random() < 0.15)
        projection = wall.at(now)
        for frame in frames:
            layers = drawn(projection, frame)
            by_id = {layer.assignment_id: layer for layer in layers}
            for key, layer in standing[frame].items():
                assert layer.end <= now or key in by_id, (now, frame, "gone", layer)
            for key, layer in by_id.items():
                if frame not in wall.refused:
                    assert same_execution(ever.setdefault(key, layer), layer), (now, frame, "another")
            assert layers and layers[0].start <= now, (now, frame, "nothing on screen")
            for earlier, later in zip(layers, layers[1:]):
                assert later.start <= earlier.end + 0.01, (now, frame, "gap", earlier, later)
                assert later.start >= earlier.end - lead - 0.01, (now, frame, "overlap", earlier, later)
            if frame not in wall.refused:
                standing[frame] = by_id
        if pace is not OWN:
            ends = [{layer.end for layer in drawn(projection, frame) if layer.end > now}
                    for frame in frames if frame not in touched]
            assert all(each == ends[0] for each in ends), (now, "out of step", ends)
        if pressing and dice.random() < 0.3:
            number += 1
            frame = dice.choice([name for name in frames if name not in wall.refused] or ["a"])
            pressed = _press(wall, dice, now, frame, number)
            if pressed:
                touched.add(frame)
                standing[frame] = {}
                if pressed == "never":
                    standing = {name: {} for name in frames}
            now = round(now + dice.uniform(0.1, 1), 2)
        else:
            now = round(now + dice.uniform(1, 25), 2)


def _press(wall: PacedWall, dice: random.Random, now: float, frame: str, number: int) -> str | None:
    """One action on what `frame`'s Player holds, as Central records it."""
    layers = sorted((layer for key, layer in wall.locks.items() if key in wall.offered
                     and layer.frame_id == frame), key=lambda layer: layer.start)
    on_screen = next((layer for layer in reversed(layers) if layer.start <= now < layer.end), None)
    if on_screen is None:
        return None
    paused = next((pause for pause in wall.actions.pauses if pause.ended_at is None
                   and frame in pause.frame_ids and pause.ends_at > now), None)
    if paused is not None:
        wall.actions = wall.actions.model_copy(update={"pauses": tuple(
            pause.model_copy(update={"ended_at": now}) if pause is paused else pause
            for pause in wall.actions.pauses)})
        return "carry on"
    ask = dice.choice(("skip", "previous", "never", "pause"))
    if ask == "pause":
        wall.actions = wall.actions.model_copy(update={"pauses": (*wall.actions.pauses, Pause(
            pause_id=UUID(int=number), frame_ids=(frame,), started_at=now,
            ends_at=now + dice.choice((20, 300)), by="console", held=(HeldLayer(
                frame_id=frame, asset_id=on_screen.variant.asset_id, layer=on_screen),)),)})
    elif ask == "never":
        if len(wall.actions.never) > 3:
            return None
        coming = [layer for layer in layers if layer.start > now] or [on_screen]
        wall.actions = wall.actions.model_copy(update={"never": {
            **wall.actions.never, dice.choice(coming[:3]).variant.asset_id: NeverListed(
                entry_id=UUID(int=number), listed_at=now)}})
    else:
        before = [row.asset_id for row in wall.selected if row.frame_id == frame and row.end <= now]
        prefer = before[-1] if ask == "previous" and before and (
            before[-1] != on_screen.variant.asset_id) else None
        actions = wall.actions
        skip(wall, frame, now, on_screen, number=number, prefer=prefer)
        wall.actions = actions.model_copy(update={"skips": wall.actions.skips})
    return ask
