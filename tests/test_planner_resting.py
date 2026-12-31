"""A covered show rests (decision 0058): what the Planner says of a Run nobody sees, through the real
Runtime and Planner, with a Player beside them that holds what it is offered and reports what it shows."""

from __future__ import annotations

import pytest
from support.frame_outputs import frame_outputs_of
from support.house_time import UTC_HOUSE
from support.position import LIGHTING
from test_planner_video import FADE, ONE, UNCERTAINTY, drawn, video
from test_planner_wall_assignment import POOL, PROFILES, FrameSetup, photo

from central.catalog import SourcePool
from central.planner import Projection, project, same_execution
from central.planner_resting import RestFacts
from central.runtime import Contribution, Runtime, Scene, Transition
from central.wall_plan.assignment import Reservation
from central.wall_plan.fit_settings import FitSettings
from central.wall_plan.order import PhotoShowing, PoolLines, WallHistory
from central.wall_plan.pace import EachOnItsOwn
from central.wall_plan.selection import SceneSelection
from contracts.continuation import resting_layers, resting_sources
from contracts.models import Layer, OutputBinding, stack_order
from contracts.on_screen import Extent

HOUR = 3600
UNDER, OVER = POOL, "pool:2"
CLIPS = [video(f"v{n}", seconds, captured=100 - n) for n, seconds in enumerate((20, 45, 33, 8, 27, 60))]
PHOTOS = [photo(f"p{n:02}", "wide", captured=100 - n) for n in range(12)]


class House:
    """A background show of photos with another over it. `reads`: whether the Player reads resting shows.
    `fails`: photos and videos it can not show."""

    def __init__(self, frames=ONE, *, reads: bool = True, over=CLIPS, under=PHOTOS, **shows) -> None:
        self.instance, self.frames, self.reads = Runtime(house=UTC_HOUSE), frames, reads
        self.pools = {UNDER: tuple(under), OVER: tuple(over)}
        self.scene("under", UNDER, **{"cycle_seconds": HOUR, **shows.get("beneath", {})})
        self.scene("over", OVER, **{"cycle_seconds": 30, **shows.get("above", {})})
        self.instance.activate("under", "u", 0)
        self.locks: dict[str, Layer] = {}
        self.offered: frozenset[str] = frozenset()
        self.selected: list[PhotoShowing] = []
        self.shown: dict[str, PhotoShowing] = {}
        self.resting: dict[tuple[str, str], Layer] = {}
        self.held: frozenset[tuple[str, str]] = frozenset()
        self.reserved: tuple[Reservation, ...] = ()
        self.fails: set[str] = set()
        self.last: Projection | None = None

    def scene(self, scene_id: str, pool: str, contributions=None, **fields) -> None:
        self.instance.set_scene(Scene(scene_id=scene_id, **{"loop": True, "selection": SceneSelection(
            order="newest_first"), "contributions": contributions or tuple(Contribution(
                target=f"frame:{frame}", source_refs=(pool,)) for frame in self.frames), **fields}))

    def run_id(self, scene_id: str, now: float) -> str:
        return next(run.run_id for run in self.instance.advance(now).runs if run.scene_id == scene_id)

    def at(self, now: float, *, reports: bool = True) -> Projection:
        self.instance.advance(now)
        if reports:
            self.report(now)
        self.locks = {key: layer for key, layer in self.locks.items() if layer.end > now}
        result = project(
            self.instance, now,
            bindings_by_player={"player": tuple(OutputBinding(
                output_id=f"out-{frame}", frame_id=frame, generation=1, lighting=LIGHTING, display_mm=None)
                for frame in self.frames)},
            lines=PoolLines({ref: SourcePool(source_ref=ref, ready=True, candidates=pool)
                             for ref, pool in self.pools.items()}),
            authored_candidates={
                each.asset_id: each for pool in self.pools.values() for each in pool
                if each.asset_id in {picture.variant.asset_id for picture in self.resting.values()}}, locked_assignments=self.locks,
            history=WallHistory(selected=tuple(self.selected), shown=tuple(self.shown.values())),
            horizon_seconds=300, plan_seconds=HOUR, max_clock_uncertainty=UNCERTAINTY,
            settings=FitSettings(), offered=self.offered,
            frame_outputs=frame_outputs_of({
                frame: (PROFILES[setup.shape].width_px, PROFILES[setup.shape].height_px)
                for frame, setup in self.frames.items()}, inches=24, video=True),
            reserved=self.reserved,
            rests=RestFacts(frames=frozenset(self.frames) if self.reads else frozenset(),
                            offered=self.resting, held=self.held))
        proposal = result.for_player("player")
        for layer in proposal.layers:
            before = self.locks.get(layer.assignment_id)
            assert before is None or same_execution(before, layer), "an offered layer never changes"
        self.locks.update({layer.assignment_id: layer for layer in proposal.layers})
        self.offered = frozenset(layer.assignment_id for layer in proposal.layers)
        self.resting = {(show.run_id, show.picture.frame_id): show.picture for show in proposal.resting}
        self.held = frozenset(self.resting)
        self.reserved = tuple(Reservation(
            frame_id=show.picture.frame_id, asset_id=source.variant.asset_id,
            extent=Extent(start=now - 1, end=show.until))
            for show in proposal.resting for source in resting_sources(show))
        by_id = {layer.assignment_id: layer for layer in proposal.layers}
        self.selected += [PhotoShowing(
            assignment_id=s.assignment_id, asset_id=s.asset_id, frame_id=by_id[s.assignment_id].frame_id,
            scene_id=s.scene_id, pass_number=s.pass_number, start=by_id[s.assignment_id].start,
            end=by_id[s.assignment_id].end, fade_in=0, after_end="leave_as_is")
            for s in result.selections if s.asset_id is not None and s.scene_id is not None]
        self.last = result
        return result

    def on_screen(self, now: float, frame: str = "a") -> Layer | None:
        """The topmost offered layer in force that the Player can show."""
        playing = [layer for layer in self.locks.values() if layer.assignment_id in self.offered
                   and layer.frame_id == frame and layer.start <= now < layer.end
                   and (layer.variant is None or layer.variant.asset_id not in self.fails)]
        return max(playing, key=stack_order, default=None)

    def report(self, now: float) -> None:
        for frame in self.frames:
            layer = self.on_screen(now, frame)
            row = next((each for each in self.selected if layer is not None
                        and each.assignment_id == layer.assignment_id), None)
            if row is not None:
                self.shown.setdefault(row.assignment_id, row)


def of(projection: Projection, run_id: str, frame: str = "a") -> list[Layer]:
    return [layer for layer in drawn(projection, frame) if layer.run_id == run_id]


def resting(projection: Projection):
    return projection.for_player("player").resting


def covered_house(**given) -> tuple[House, str]:
    """The top show on since 100, seen, and the one beneath at rest."""
    house = House(**given)
    house.at(0)
    house.at(60)
    house.instance.activate("over", "o", 100)
    for now in (100, 130, 160):
        house.at(now)
    return house, house.run_id("under", 160)


def test_short_videos_over_hour_long_photos_the_show_beneath_leaves_the_plan():
    """The owner's case. Mutation probe: `_covered` answers False -> the hour-long photo stays."""
    house, under = covered_house()
    result = house.last
    assert of(result, under) == []
    show, = resting(result)
    assert (show.run_id, show.until, show.dark) == (under, None, None)
    assert show.picture.variant.asset_id == "p01", "the next one, not the one it showed"
    over = {layer.run_id for layer in drawn(result)}
    assert over == {house.run_id("over", 160)}
    assert max(layer.end for layer in drawn(result)) < 160 + 300 + 120, "no longer than what is seen"


def test_it_rests_only_once_its_player_holds_its_picture_and_has_shown_the_one_above():
    house = House()
    house.at(0)
    house.instance.activate("over", "o", 100)
    under = house.run_id("under", 100)
    first = house.at(100)
    assert of(first, under), "nothing above was seen yet"
    house.fails = {clip.asset_id for clip in CLIPS}
    for now in (130, 160, 190):
        assert of(house.at(now), under), "its Player cannot show what is above"
    house.fails = set()
    result = house.at(220)
    assert resting(result) and of(result, under), "asked for, not held yet"
    assert not of(house.at(250), under)


def test_a_player_that_does_not_read_resting_shows_is_planned_as_before():
    house, under = covered_house(reads=False)
    assert of(house.last, under)
    assert not resting(house.last)


def test_the_picture_stays_the_same_while_it_rests_and_no_other_frame_takes_it():
    frames = {"a": FrameSetup("wide"), "b": FrameSetup("wide")}
    house = House(frames, above={"contributions": (Contribution(target="frame:a", source_refs=(OVER,)),)},
                  beneath={"cycle_seconds": 60})
    house.at(0)
    house.instance.activate("over", "o", 100)
    pictures, on_b = set(), set()
    for now in range(100, 1300, 30):
        result = house.at(now)
        pictures |= {show.picture.assignment_id for show in resting(result)}
        if now > 460:
            on_b |= {layer.variant.asset_id for layer in drawn(result, "b")}
    assert len(pictures) == 1
    show, = resting(house.last)
    assert show.picture.variant.asset_id not in on_b
    assert len(on_b) == len(PHOTOS) - 1


def test_at_a_known_end_its_next_picture_begins_as_the_one_above_goes():
    house = House(above={"transition": FADE}, over=PHOTOS[6:], under=PHOTOS[:6])
    house.at(0)
    house.instance.activate("over", "o", 100, ends_at=400)
    under = house.run_id("under", 100)
    laid = None
    for now in range(100, 460, 20):
        result = house.at(now)
        layers = of(result, under)
        if 160 <= now < 338:
            assert layers == [], now
        elif now > 340:
            assert len([each for each in layers if each.start < 1000]) == 1
            assert laid is None or layers[0] == laid, "laid once"
            laid = layers[0]
    end = max(layer.end - layer.fade_out for layer in house.locks.values() if layer.run_id != under) if any(
        layer.run_id != under for layer in house.locks.values()) else 400
    assert laid.start == pytest.approx(min(end, 400), abs=2.01)
    assert (laid.fade_in, laid.media_origin, laid.variant.asset_id) == (0, laid.start, "p01")


def test_it_comes_back_beneath_the_last_fade_out_of_the_one_above():
    """Mutation probe: leave the fade-out out of `comes_back`: a moment of black."""
    house = House(above={"transition": Transition(style="fade_out_and_in", seconds=4)}, over=PHOTOS[6:],
                  under=PHOTOS[:6])
    house.at(0)
    house.instance.activate("over", "o", 100, ends_at=400)
    under = house.run_id("under", 100)
    for now in range(100, 400, 30):
        house.at(now)
    above = max((layer for layer in house.locks.values() if layer.run_id != under), key=lambda each: each.end)
    assert above.fade_out == 2
    assert of(house.last, under)[0].start == above.end - 2


@pytest.mark.parametrize("stop", ["cancel", "finish"])
def test_stopped_by_a_person_it_goes_on_with_its_next_picture(stop):
    house, under = covered_house()
    getattr(house.instance, stop)(house.run_id("over", 170), 170)
    result = house.at(170)
    if stop == "cancel":
        layer = of(result, under)[0]
        assert (layer.start, layer.variant.asset_id) == (170, "p01")
        assert of(house.at(200), under)[0] == layer, "and keeps it"
        assert not resting(house.last)
        return
    above = max(layer.end for layer in drawn(result) if layer.run_id != under)
    now = 170
    while not of(house.last, under):
        now += 10
        house.at(now)
        assert now < above
    assert of(house.last, under)[0].start == above, "a video plays to its end first"


def test_shown_by_its_player_alone_it_is_uncovered_from_when_it_was():
    """Everything above fails: the Player shows the resting picture; Central hears of it and lays that
    picture from when it began."""
    house, under = covered_house()
    house.fails = {clip.asset_id for clip in CLIPS}
    show, = resting(house.last)
    (alone, _), = resting_layers(show, 200.0, held={show.picture.assignment_id}, start=200, end=230)
    house.shown[alone.assignment_id] = PhotoShowing(
        assignment_id=alone.assignment_id, asset_id=alone.variant.asset_id, frame_id="a", scene_id="under",
        pass_number=1, start=alone.start, end=alone.end, fade_in=0, after_end="leave_as_is")
    layer = of(house.at(230), under)[0]
    assert (layer.start, layer.variant.asset_id) == (200, "p01")
    for now in (260, 290, 320):
        assert of(house.at(now), under)[0] == layer
    house.fails = set()
    house.at(350)
    house.at(380)
    assert not of(house.at(410), under), "seen above again: it rests again"


def test_under_black_the_dark_is_stated_and_ends_when_the_black_does():
    house = House()
    house.scene("night", OVER, contributions=(Contribution(target="frame:a", kind="black"),),
                cycle_seconds=HOUR)
    house.at(0)
    house.instance.activate("night", "n", 100)
    under = house.run_id("under", 100)
    for now in (100, 130, 160):
        result = house.at(now)
    assert of(result, under) == []
    show, = resting(result)
    assert show.dark is not None and (show.dark.start, show.dark.until) == (100, None)


def test_a_png_above_covers_nothing():
    clear = [each.model_copy(update={"variant": each.variant.model_copy(update={"media_type": "image/png"})})
             for each in PHOTOS[6:]]
    house, under = covered_house(over=clear, under=PHOTOS[:6])
    assert of(house.last, under)
    assert not resting(house.last)


def test_too_few_photos_to_keep_one_aside_it_is_planned_as_if_seen():
    house, under = covered_house(under=PHOTOS[:1])
    assert of(house.last, under)
    assert not resting(house.last)


def test_a_show_that_moves_each_frame_on_its_own_rests_too():
    house, under = covered_house(beneath={"pace": EachOnItsOwn(), "cycle_seconds": 600})
    assert of(house.last, under) == []
    assert resting(house.last)
    house.instance.cancel(house.run_id("over", 170), 170)
    layer = of(house.at(170), under)[0]
    assert (layer.start, layer.variant.asset_id) == (170, resting_asset(house, under))


def resting_asset(house: House, under: str) -> str:
    return next(row.asset_id for row in reversed(house.selected) if row.scene_id == "under" and row.start >= 170)


@pytest.mark.parametrize("transition", [Transition(), FADE, Transition(style="fade_out_and_in", seconds=2)])
def test_however_it_comes_and_goes_no_offered_layer_changes_and_no_gap_opens(transition):
    """The top show starts and stops at odd instants; `House.at` asserts that no offered layer changes."""
    house = House(above={"transition": transition}, beneath={"cycle_seconds": 40, "transition": transition})
    now, step, live = 0.0, 0, None
    while now < 2400:
        house.at(now)
        assert house.on_screen(now + 0.01) is not None, now
        step += 1
        if step % 9 == 4 and live is None:
            live = house.instance.activate("over", f"o{step}", now)
        elif step % 9 == 0 and live is not None:
            house.instance.cancel(house.run_id("over", now), now)
            live = None
            house.at(now)
        now += 12.7
