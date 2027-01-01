"""The sitting (decision 0048 §5), answered by a simulated person at a simulated Frame: a display with its
own curve, lamps with their own light, fall, colour and dimming, and an eye that says which of paper and
card is brighter. What the person never knows (the numbers) must come out right."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from uuid import uuid4

import pytest

from central.frame_setup import drawings, flow, reference
from central.frame_setup.curve import GreyCurve
from central.frame_setup.facts import facts, first_due, standings
from central.frame_setup.flow import Answer, SetupRefused
from central.frame_setup.model import (
    ACROSS,
    TRIM_MAX,
    House,
    HouseLight,
    Kind,
    LitLight,
    Match,
    Screen,
    StateSeen,
)
from central.frame_setup.pad import Closeness
from central.frame_setup.setup_file import built_in
from central.frame_setup.tools import ENDINGS, FIRST_EVENING, STEPS, TOOLS, Ask, ToolId
from central.frame_setup.views import step_view
from central.frame_setup.work_out import MODELLED, light_at_card, work_out
from contracts.drawing import drive_at, lit, valid_drawing
from contracts.frame_lighting import AT_FULL, FrameLighting, Paper, WashLight
from contracts.light_physics import close_share, colour_light, luminance
from contracts.node_picture import KELVIN_MIN, NEUTRAL_SOFTWARE, DisplayLight, SoftwarePicture
from contracts.room_light import KelvinColour

WARM, NEUTRAL, DAY = (1.7, .87, .25), (1.0, 1.0, 1.0), (.95, 1.0, 1.15)
SCREEN = Screen(3840, 2160, (400, 0, 3040, 2160), 0.25)
CURVE = GreyCurve(2.4, 0.015)


@dataclass
class Lamp:
    lux: float                              # at the picture's centre, at full
    colour: tuple = WARM                    # as it states it
    truly: tuple = WARM                     # as it is
    place: tuple | None = None
    direction: int = ACROSS
    dimming: float = 1.0
    dimmable: bool = True
    level: float = 0.0
    reaches: bool = True


@dataclass
class World:
    lamps: dict[str, Lamp]
    m: float = 900.0
    curve: GreyCurve = CURVE
    rest: float = 0.0
    sun: tuple | None = (-20.0, 280.0)
    day: float = 0.0
    dims: bool = False                      # the display dims itself on dark pictures
    fine: float = 1.0                       # how truly quarter patterns show
    range_wrong: bool = False
    greyed: bool = False                    # black turns grey under the limited signal
    matches: list[Match] = field(default_factory=list)
    now: float = 1000.0
    signal: str = "auto"
    software: SoftwarePicture = NEUTRAL_SOFTWARE
    hand: dict[str, float] = field(default_factory=dict)
    crushed: bool = False                   # the TV loses its darkest steps whatever the signal
    merges: tuple[str, ...] = ()            # rows whose brightest steps merge: "not-white", "not-colour"
    glows: bool = False                     # it sharpens
    light_changes: str = "start-again"
    presses: int = 0
    asks: list[Ask] = field(default_factory=list)

    def house(self) -> House:
        lights = {key: HouseLight(light=key, name=key, lamp=True, dimmable=lamp.dimmable, fixed=False, measured=False,
                                  on=lamp.level > 0, level=lamp.level, colour=lamp.colour, bulb=f"bulb-{lamp.dimming}-{lamp.dimmable}")
                  for key, lamp in self.lamps.items()}
        lights["room"] = HouseLight("room", "Room", False, False, True, False, True, 1.0, NEUTRAL, "room")
        lights["daylight"] = HouseLight("daylight", "Daylight", False, False, False, True, self.day > 0, 200.0, DAY, MODELLED)
        return House(now=self.now, sun=self.sun, screen=SCREEN, display=DisplayLight(900.0, .0008),
                     signal_range=self.signal, correction=None, software=self.software, lights=lights, matches=tuple(self.matches), light_changes=self.light_changes,
                     lighting=FrameLighting(mat_depth_mm=0, paper=Paper(whiteness=.9, ink_density=2), lights=(
                         WashLight(light="room", lux=900, reference=AT_FULL),)))

    def on_card(self, card: int, levels: dict[str, float]):
        place = drawings.cards(SCREEN)[card]
        total = [self.rest + self.day * c for c in DAY] if self.day else [self.rest] * 3
        for key, level in levels.items():
            lamp = self.lamps[key]
            if not lamp.reaches or level <= 0:
                continue
            share = 1.0 if lamp.place is None else close_share(lamp.place, (place.across_mm, place.up_mm), (0, 0), (1.4, 1.48))
            for c in range(3):
                total[c] += lamp.lux * level ** lamp.dimming * share * lamp.truly[c]
        return tuple(total)

    def shown(self, drive):
        dim = .6 if self.dims else 1.0
        return tuple(self.m * dim * (.0008 + .9992 * self.curve.light(v)) for v in drive)


class Person:
    """Answers each ask from what the World shows."""
    changed_tv = "yes"

    def __init__(self, world: World):
        self.world = world
        self.levels = {key: lamp.level for key, lamp in world.lamps.items()}

    def paper(self, sitting):
        box = drawings.cards(SCREEN)[sitting.card].box
        drawing = flow.drawing_of(sitting, self.world.house())
        assert valid_drawing(drawing)
        beside = box[0] + box[2] + 5 if sitting.card == 2 else box[0] - 5
        return self.world.shown(drive_at(drawing, beside, box[1] + box[3] // 2))

    def against_paper(self, sitting, card) -> str:
        """Leaves the remote alone, and says what there is to see."""
        ratio = luminance(self.paper(sitting)) / luminance(card)
        return "same" if abs(ratio - 1) < .1 else "lowest" if ratio > 1 else "highest"

    def answer(self, sitting) -> Answer:
        world, ask, sent = self.world, sitting.ask, sitting.signal_range or self.world.signal
        on = self.levels if sitting.lamps is None else {key: sitting.lamps.get(key, 0.0) for key in world.lamps}
        card = world.on_card(sitting.card, on)
        if ask is Ask.FIRST:
            return Answer(choice="anyway")
        if ask is Ask.SETTINGS or ask in flow._LOOK_OF:
            return Answer(choice="next", lines={"sharpness": "done"} if ask is Ask.SETTINGS else {})
        if ask is Ask.TV_CHANGED:
            return Answer(choice=self.changed_tv)
        if ask is Ask.PHOTO:
            return Answer(choice="done")
        if ask is Ask.BAND:
            return Answer(choice="even" if world.fine > .95 else "patchy")
        if ask is Ask.BLACK_STILL:
            return Answer(choice="grey" if world.greyed and sent == "limited" else "yes")
        if ask is Ask.BLACK:
            return Answer(choice="none" if world.crushed or (world.range_wrong and sent == "full") else "yes")
        if ask is Ask.DARK:
            return Answer(choice="none" if world.crushed else "yes")
        if ask is Ask.LINES:
            return Answer(choice="glow" if world.glows else "clean")
        if ask is Ask.WHITE:
            return Answer(choice=world.merges[0] if world.merges else "all")
        if ask is Ask.PAPER:
            return Answer(choice=self.against_paper(sitting, card))
        if ask is Ask.GREYS:
            known = facts(world.house()).state.curve
            return Answer(choice="none" if all(abs(known.light(world.curve.drive(v)) / v - 1) < .05 for v in (.05, .25)) else "lighter")
        if ask is Ask.SQUARE:
            drawing = flow.drawing_of(sitting, world.house())
            (x, y, w, h, fill, code, _, _), flat = drawing
            share = sum(lit(fill, a, b) for a in range(2) for b in range(2)) / 4
            ground = share * world.curve.light(code / 255) * (world.fine if share == .25 else 1)
            here = world.curve.light(flat[5] / 65535)
            if abs(here / ground - 1) < .015:
                return Answer(choice="gone")
            return Answer(choice="lighter" if here < ground else "darker")
        if ask is Ask.COMES_BACK:
            return Answer(choice="no")
        if ask is Ask.REACHES:
            return Answer(choice="tick", lights=tuple(k for k, lamp in world.lamps.items() if lamp.level and lamp.reaches))
        if ask is Ask.HANG:
            return Answer(choice="yes")
        if ask is Ask.PAD:
            return Answer(choice="brighter" if luminance(self.paper(sitting)) < luminance(card) else "dimmer")
        if ask is Ask.COLOUR:
            paper = self.paper(sitting)
            r, g, b = (p / c for p, c in zip(paper, card, strict=True))
            if abs(math.log(r / b)) > .04:
                return Answer(choice="orange" if r > b else "blue")
            if abs(math.log(g / math.sqrt(r * b))) > .04:
                return Answer(choice="green" if g > math.sqrt(r * b) else "pink")
            return Answer(choice="same")
        if ask is Ask.HOLDS:
            return Answer(choice="changed" if world.dims else "same")
        if ask is Ask.ALL_OFF:
            return Answer(choice="yes" if world.rest > .5 else "no")
        if ask is Ask.WHERE:
            if sitting.kind is Kind.DAYLIGHT:
                return Answer(choice="place", direction=270)
            lamp = world.lamps[sitting.light]
            if not lamp.reaches:
                return Answer(choice="does-not-reach")
            return Answer(choice="across") if lamp.direction == ACROSS else Answer(choice="place", direction=lamp.direction)
        if ask is Ask.COMPARE:
            ratio = luminance(self.paper(sitting)) / luminance(card)
            return Answer(choice="same" if abs(ratio - 1) < .05 else "card" if ratio < 1 else "screen")
        if ask is Ask.NEXT:
            return Answer(choice="next")
        if ask is Ask.SHADOWS:
            return Answer(choice="right")
        if ask is Ask.DIFFERENCE:
            return Answer(choice="good")
        if ask in (Ask.GLASS, Ask.EVEN, Ask.ANGLE):
            return Answer(choice={Ask.GLASS: "no", Ask.EVEN: "even", Ask.ANGLE: "same"}[ask])
        if ask is Ask.CHANGED:
            return Answer(choice="tv")
        if ask is Ask.WHICH_LAMP:
            return Answer(choice="lamp", lights=("sofa",))
        raise AssertionError(ask)


class AtTheRemote(Person):
    """Turns the TV's own light until the reference grey beside the paper is as light as it. `floor`: how low the
    TV's menu goes, of its light before."""

    def __init__(self, world: World, floor: float = .01):
        super().__init__(world)
        self.floor = floor * world.m

    def against_paper(self, sitting, card) -> str:
        world = self.world
        while (ratio := luminance(self.paper(sitting)) / luminance(card)) > 1.02 or ratio < .98:
            if world.m <= self.floor and ratio > 1:
                return "lowest"
            world.m *= .98 if ratio > 1 else 1.02
        return "same"


def apply(world: World, outcome: flow.Outcome) -> None:
    if outcome.undo:
        world.matches.pop()
    for seen in outcome.keep:
        world.now += 1
        state = max((m.display_state for m in world.matches), default=-1)
        if isinstance(seen, StateSeen):
            state += 1
        world.matches.append(Match(uuid4(), world.now, state, seen))
    if outcome.signal_range:
        world.signal = outcome.signal_range


def run(world: World, tool: ToolId, person: Person | None = None, until=lambda sitting: False) -> flow.Outcome:
    person = person or Person(world)
    world.presses, world.asks = 0, []
    outcome = flow.opened(tool, world.house())
    apply(world, outcome)
    while outcome.sitting is not None and not until(outcome.sitting):
        sitting = flow.Sitting.model_validate_json(outcome.sitting.model_dump_json(), strict=True)     # as stored
        world.asks.append(sitting.ask)
        for key in world.lamps:
            world.lamps[key].level = (person.levels if sitting.lamps is None else sitting.lamps).get(key, 0.0)
        outcome = flow.answered(sitting, person.answer(sitting), world.house())
        assert outcome.ended is None or outcome.ended in ENDINGS
        apply(world, outcome)
        world.now += 2
        world.presses += 1
        assert world.presses < 400, world.asks[-20:]
    for key in world.lamps:
        world.lamps[key].level = person.levels[key]
    return outcome


def worked(world: World):
    return work_out(world.matches, responses={}, dimming={}, fixed="room", modelled="daylight")


def drawn(world: World, levels: dict[str, float], card: int) -> float:
    """The paper's light the Player will draw at a card, against the card's own."""
    found = worked(world)
    place = drawings.cards(SCREEN)[card]
    lights = [flow.LitLight(light=k, level=v, colour=world.lamps[k].colour, bulb=f"bulb-{world.lamps[k].dimming}-{world.lamps[k].dimmable}") for k, v in levels.items() if v]
    light = luminance(light_at_card(found, lights, (place.across_mm, place.up_mm), {}))
    fixed = sum(view.lux for view in found.lights if view.light == "room")
    return (light + fixed) / luminance(world.on_card(card, levels))


def family_room() -> World:
    return World(lamps={
        "sofa": Lamp(60, level=1.0), "ceiling": Lamp(90, dimming=1.7, level=.3, direction=0),
        "reading": Lamp(40, place=(700.0, -200.0, 500.0), direction=90, truly=(1.55, .9, .3), level=1.0, dimmable=False),
        "hall": Lamp(20, reaches=False, level=1.0), "shelf": Lamp(25, direction=270, dimming=1.7)}, rest=1.5)


def first_evening(world: World) -> None:
    for tool in built_in().paths[FIRST_EVENING]:
        run(world, tool, AtTheRemote(world))


def states(world: World) -> dict[ToolId, str]:
    return {tool: stands.state for tool, stands in standings(facts(world.house())).items()}


# ---- The TV ----

def test_the_first_evening_sets_the_tv_before_photo_wall_and_ends_right_for_tonights_lamps():
    world, path = family_room(), built_in().paths[FIRST_EVENING]
    for tool in path:
        assert first_due(path, facts(world.house())) is tool, "the next one due is the next on the path"
        run(world, tool, AtTheRemote(world))
    assert first_due(path, facts(world.house())) is None
    found = worked(world)
    assert found.display.matched_lux == pytest.approx(60 / luminance(world.on_card(1, _levels(world))) * world.m, rel=.12), (
        "only the ratio is seen: the room is taken for an ordinary evening's")
    assert drawn_as_shown(world, _levels(world)) == pytest.approx(1, abs=.06)
    for light in (.02, .1, .4, .8):
        assert found.state.curve.light(CURVE.drive(light)) == pytest.approx(light, rel=.04)


def _levels(world: World) -> dict[str, float]:
    return {key: lamp.level for key, lamp in world.lamps.items()}


def drawn_as_shown(world: World, levels: dict[str, float]) -> float:
    """White paper as the TV will really show it, against the card: what the eye judges."""
    found = worked(world)
    place = drawings.cards(SCREEN)[1]
    lights = [flow.LitLight(light=k, level=v, colour=world.lamps[k].colour, bulb=f"bulb-{world.lamps[k].dimming}-{world.lamps[k].dimmable}") for k, v in levels.items() if v]
    light = light_at_card(found, lights, (place.across_mm, place.up_mm), {})
    fixed = sum(view.lux for view in found.lights if view.light == "room")
    drive = flow.drive_of(tuple(channel + fixed for channel in light), found.state, found.display.glass)
    return luminance(world.shown(drive)) / luminance(world.on_card(1, levels))


def test_brightness_makes_the_tv_as_bright_as_paper_by_lamplight_and_no_brighter():
    """docs/setup-requirements.md H7 and H8: full white three times paper, four at most; and a person who set it
    25 % too dim still has paper's white, in the color of any lamp from 2200 to 3500 K."""
    world = family_room()
    first_evening(world)
    assert 2.7 < luminance(world.shown((65535,) * 3)) / luminance(world.on_card(1, _levels(world))) <= 4
    for kelvin in (2200, 2700, 3000, 3500):
        warmest = max(colour_light(KelvinColour(kelvin=kelvin)))
        assert .75 / reference.PAPER_LIGHT / warmest >= 1, kelvin


@pytest.mark.parametrize("floor, ended", [(.6, "lowest"), (.01, "done")])
def test_a_tv_whose_light_goes_no_lower_is_matched_by_photo_wall(floor, ended):
    world = replace(family_room(), m=5000.0)
    assert run(world, ToolId.BRIGHTNESS, AtTheRemote(world, floor=floor)).ended == ended
    assert states(world)[ToolId.BRIGHTNESS] == ("limit" if ended == "lowest" else "done")
    assert run(world, ToolId.ROOM).ended == "done"
    assert drawn_as_shown(world, _levels(world)) == pytest.approx(1, abs=.07)


def test_brightness_changed_again_costs_one_match_and_every_lamp_follows():
    world = replace(family_room(), curve=GreyCurve())
    first_evening(world)
    run(world, ToolId.LAMPS)
    before = {view.light: view.lux for view in worked(world).lights}
    world.m *= 1.6
    assert run(world, ToolId.BRIGHTNESS, AtTheRemote(world)).ended == "done"
    assert states(world)[ToolId.ROOM] == states(world)[ToolId.LAMPS] == "again-light"
    assert run(world, ToolId.ROOM).ended == "matches" and world.asks.count(Ask.HANG) == 1
    assert {view.light: view.lux for view in worked(world).lights} == pytest.approx(before, rel=.06)
    assert drawn_as_shown(world, _levels(world)) == pytest.approx(1, abs=.08)
    assert states(world)[ToolId.LAMPS] == "done"


def test_brightness_stopped_half_way_keeps_the_old_values_and_says_so():
    world = replace(family_room(), curve=GreyCurve())
    first_evening(world)
    before = worked(world).display
    run(world, ToolId.BRIGHTNESS, until=lambda sitting: sitting.ask is Ask.PAPER)
    assert worked(world).display == before
    assert states(world)[ToolId.BRIGHTNESS] == "again-light" and states(world)[ToolId.ROOM] == "again-light"
    opened = len([m for m in world.matches if m.kind is Kind.STATE])
    run(world, ToolId.BRIGHTNESS, until=lambda sitting: sitting.ask is Ask.PAPER)
    assert len([m for m in world.matches if m.kind is Kind.STATE]) == opened, "the same unfinished state goes on"


def test_a_room_with_a_lamp_nobody_matched_is_first_matched_without_it():
    """After the TV's light changed, the lamps known from before say by how much; the new one can't."""
    world = replace(family_room(), curve=GreyCurve())
    world.lamps["shelf"].level = 0.0
    first_evening(world)
    run(world, ToolId.LAMPS, until=lambda sitting: sitting.ask is Ask.NEXT)
    known = facts(world.house()).matched
    before = {light: next(view.lux for view in worked(world).lights if view.light == light) for light in known}
    world.m *= 1.6
    run(world, ToolId.BRIGHTNESS, AtTheRemote(world))
    world.lamps["shelf"].level = 1.0
    run(world, ToolId.ROOM)
    assert [match.kind for match in world.matches[-2:]] == [Kind.ANCHOR, Kind.ROOM]
    lit = {lit.light for lit in world.matches[-2].seen.lights}
    assert lit and "shelf" not in lit and worked(world).state.tied
    assert {view.light: view.lux for view in worked(world).lights if view.light in known} == pytest.approx(before, rel=.06)


# The rule the owner gave twice (docs/setup-requirements.md D2, D3): the remote is turned against a picture of
# reference.py, whatever Photo Wall knows, and no answer changes it.

TV_TOOLS = [tool for tool, entry in TOOLS.items() if entry.group == "tv"]


def _walks(tool: ToolId, world: World) -> list[flow.Sitting]:
    """Every sitting `tool` can come to, by every answer to every step."""
    first = flow.opened(tool, world.house())
    apply(world, first)
    found, waiting = [], [(first.sitting, tuple(world.matches))]
    while waiting:
        sitting, matches = waiting.pop()
        if sitting in found:
            continue
        found.append(sitting)
        house = replace(world.house(), matches=matches)
        for choice in STEPS[flow.step_of(sitting)].answers:
            if sitting.ask is Ask.FIRST and choice == "first":
                continue                                        # another tool, which has walks of its own
            outcome = flow.answered(sitting, Answer(choice=choice), house)
            if outcome.sitting is not None:
                after = replace(world, matches=list(matches))
                apply(after, outcome)
                waiting.append((outcome.sitting, tuple(after.matches)))
    return [*found, *(one.model_copy(update={"dark": True}) for one in found if one.ask in (Ask.HOLDS, Ask.HOLDS_FIX))]


@pytest.mark.parametrize("tool", TV_TOOLS)
def test_every_step_of_a_tv_tool_shows_a_reference_picture_that_nothing_photo_wall_knows_changes(tool):
    """Mutation probes: draw BRIGHTNESS's paper with `drive_of` -> the houses differ; answer None at a fix step
    -> no picture."""
    plain, adjusted = family_room(), family_room()
    first_evening(adjusted)
    run(adjusted, ToolId.LAMPS)
    adjusted.software = SoftwarePicture(contrast_percent=150, colour_temperature_kelvin=3000, gamma_tenths=26)
    houses = (plain.house(), adjusted.house(), replace(adjusted.house(), display=DisplayLight(60.0, .02, .05), signal_range="limited"))
    for before in (plain, adjusted):
        for sitting in _walks(tool, before):
            pictures = {flow.drawing_of(sitting, house) for house in houses}
            assert pictures == {reference.picture(tool, flow.step_of(sitting), SCREEN, dark=sitting.dark)}
            for box in next(iter(pictures)):
                assert valid_drawing((box,))
                codes = [channel / 257 for channel in box[5:8]] if box[4] == drawings.Fill.FLAT else [0]
                assert all(code == int(code) for code in codes), "a color between two codes would be dithered"


def test_no_tv_tool_sets_anything_of_photo_walls_but_the_signals_range():
    for tool in TV_TOOLS:
        world = replace(family_room(), crushed=True, merges=("not-white",), glows=True, dims=True, fine=.7)
        first_evening(world)
        kept = len(world.matches)
        outcome = flow.opened(tool, world.house())
        while outcome.sitting is not None:
            apply(world, outcome)
            outcome = flow.answered(outcome.sitting, Person(world).answer(outcome.sitting), world.house())
            assert not outcome.neutral and (outcome.signal_range is None or tool is ToolId.BLACK)
        assert not any(match.kind in (Kind.ROOM, Kind.ANCHOR) for match in world.matches[kept:]), "no card is matched"


@pytest.mark.parametrize("tool, asks", [
    (ToolId.GREY_BAND, [Ask.BAND, Ask.BAND_FIX, Ask.BAND, Ask.LINES, Ask.LINES_FIX, Ask.LINES]),
    (ToolId.WHITES, [Ask.WHITE, Ask.CONTRAST_FIX, Ask.WHITE]),
    (ToolId.BRIGHTNESS, [Ask.HANG, Ask.PAPER, Ask.DARK, Ask.DARK_FIX, Ask.DARK, Ask.HOLDS, Ask.PHOTO]),
    (ToolId.HOLDS, [Ask.HANG, Ask.HOLDS_FIX, Ask.HOLDS]),
])
def test_a_fault_is_turned_out_once_with_its_picture_up_and_then_accepted(tool, asks):
    world = replace(family_room(), crushed=True, merges=("not-white",), glows=True, dims=True, fine=.7)
    run(world, ToolId.TV_SETTINGS)
    run(world, tool)
    assert [ask for ask in world.asks if ask is not Ask.FIRST] == asks


def test_white_and_a_color_that_merge_are_each_turned_once():
    world = family_room()
    outcome = run(world, ToolId.WHITES, Saying(world, WHITE=["not-white", "not-colour", "not-white"]))
    assert outcome.ended == "white-clips"
    assert [ask for ask in world.asks if ask in flow._LOOK_OF] == [Ask.CONTRAST_FIX, Ask.COLOUR_FIX]


def test_the_full_signal_is_kept_when_its_dark_squares_show():
    world = family_room()
    assert run(world, ToolId.BLACK).ended == "done"
    assert (world.asks, world.signal) == ([Ask.FIRST, Ask.BLACK], "full")


def test_a_tv_that_hides_dark_squares_gets_the_other_signal_unless_black_turns_grey():
    world = replace(family_room(), range_wrong=True)
    assert run(world, ToolId.BLACK).ended == "done"
    assert world.asks.count(Ask.BLACK) == 2 and world.signal == "limited"
    world = replace(family_room(), range_wrong=True, greyed=True)
    assert run(world, ToolId.BLACK).ended == "dark-later"
    assert world.signal == "full" and states(world)[ToolId.BLACK] == "limit"
    run(world, ToolId.BRIGHTNESS, AtTheRemote(world))
    assert states(world)[ToolId.BLACK] == "done", "Brightness came back to them"


def test_patches_send_back_to_the_settings_once_and_are_then_accepted():
    world = replace(family_room(), fine=.7)
    assert run(world, ToolId.GREY_BAND).ended == "patchy"
    assert world.asks == [Ask.FIRST, Ask.BAND, Ask.BAND_FIX, Ask.BAND, Ask.LINES]
    assert states(world)[ToolId.GREY_BAND] == "patchy" and states(world)[ToolId.GREYS] == "skipped"
    first_evening(world)
    assert first_due(built_in().paths[FIRST_EVENING], facts(world.house())) is None, "the evening still ends"


def test_a_tv_that_dims_itself_is_named_and_its_matches_still_count():
    world = replace(family_room(), dims=True)
    assert run(world, ToolId.HOLDS).ended == "drifts"
    assert world.asks == [Ask.FIRST, Ask.HANG, Ask.HOLDS_FIX, Ask.HOLDS]
    run(world, ToolId.ROOM)
    assert worked(world).state.drifts and worked(world).room_at is not None
    assert flow.opened(ToolId.LAMPS, world.house()).sitting is not None


def test_a_change_of_picture_mode_asks_the_tvs_looks_again_and_one_match():
    world = replace(family_room(), curve=GreyCurve())
    first_evening(world)
    run(world, ToolId.LAMPS)
    world.m *= .5
    assert run(world, ToolId.CHANGED).ended == "changed-tv"
    now = states(world)
    assert {now[tool] for tool in (ToolId.BLACK, ToolId.GREY_BAND, ToolId.WHITES, ToolId.HOLDS)} == {"look-again"}
    assert {now[tool] for tool in (ToolId.BRIGHTNESS, ToolId.ROOM, ToolId.LAMPS)} == {"again-tv"}
    assert (now[ToolId.TV_SETTINGS], now[ToolId.GREYS]) == ("look-again", "look-again"), "another mode has settings of its own"
    path = built_in().paths[FIRST_EVENING]
    for tool in path[:path.index(ToolId.ROOM) + 1]:
        assert first_due(path, facts(world.house())) is tool
        run(world, tool, AtTheRemote(world))
    now = states(world)
    assert {now[tool] for tool in (ToolId.BLACK, ToolId.GREY_BAND, ToolId.HOLDS, ToolId.BRIGHTNESS, ToolId.ROOM, ToolId.LAMPS)
            } == {"done"}


def test_settings_changed_from_the_checklist_ask_once_and_only_when_something_rests_on_them():
    world = family_room()
    run(world, ToolId.TV_SETTINGS)
    assert world.asks == [Ask.SETTINGS] and world.matches[-1].seen.lines == {"sharpness": "done"}
    run(world, ToolId.ROOM)
    run(world, ToolId.TV_SETTINGS)
    assert world.asks == [Ask.SETTINGS, Ask.TV_CHANGED] and states(world)[ToolId.ROOM] == "again-tv"


# ---- Photo Wall ----

def test_the_grey_squares_find_the_displays_curve():
    world = family_room()
    assert run(world, ToolId.GREYS).ended == "done"
    curve = worked(world).state.curve
    for light in (.02, .1, .4, .8):
        assert curve.light(CURVE.drive(light)) == pytest.approx(light, rel=.04)
    assert run(world, ToolId.GREYS).ended == "done" and worked(world).state.curve == curve, "no boxes: the curve stands"


def test_a_grey_made_two_ways_that_differs_stops_the_greys():
    world = replace(family_room(), fine=.7)
    assert run(world, ToolId.GREYS).ended == "patchy"
    assert worked(world).state.greys == "untrue" and worked(world).correction is None


def test_the_first_usable_picture_is_right_for_tonights_lamps():
    world = family_room()
    run(world, ToolId.GREYS)
    assert run(world, ToolId.ROOM).ended == "done"
    assert drawn(world, _levels(world), 1) == pytest.approx(1, abs=.05)
    assert world.presses < 30


def test_a_whole_evening_ends_with_every_mix_of_lamps_right_at_the_cards():
    """The goal's own yardstick: white never more than 10 % over the card, any mix, any level."""
    world = family_room()
    run(world, ToolId.GREYS)
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS)
    assert outcome.ended == "matches"
    found = worked(world)
    assert set(found.standing) == {"sofa", "ceiling", "reading", "shelf", "room", "daylight"}
    assert found.dimming["bulb-1.7-True"] == pytest.approx(1.7, abs=.15)   # one dimmer asked twice
    for levels in ({"sofa": 1.0}, {"ceiling": .3}, {"ceiling": .6, "reading": 1.0}, {"shelf": .5, "sofa": .4},
                   {"sofa": 1.0, "ceiling": 1.0, "reading": 1.0, "shelf": 1.0}):
        assert drawn(world, levels, 1) == pytest.approx(1, abs=.10), levels
        for card in (2, 3):
            assert .75 < drawn(world, levels, card) < 1.15, (levels, card)
    assert world.asks.count(Ask.HANG) == 1
    tint = next(view.tint for view in found.lights if view.light == "reading")
    assert tint is None or tint.red < tint.blue                      # the bulb is less warm than it says


def test_a_lamp_that_changed_is_matched_again_with_the_room():
    world = _true_room()
    run(world, ToolId.ROOM)
    run(world, ToolId.LAMPS)
    world.lamps["sofa"].lux = 100.0
    assert run(world, ToolId.CHANGED, Saying(world, CHANGED=["lamp"])).ended == "changed-lamp"
    assert (states(world)[ToolId.LAMPS], states(world)[ToolId.ROOM]) == ("again-lamp", "again-lamp")
    lamps = []
    run(world, ToolId.LAMPS, until=lambda sitting: lamps.append(sitting.light) is not None)
    assert {light for light in lamps if light} == {"sofa"}, "only that lamp"
    assert (states(world)[ToolId.LAMPS], states(world)[ToolId.ROOM]) == ("done", "done")
    assert drawn(world, {"sofa": 1.0}, 1) == pytest.approx(1, abs=.08)


def test_daylight_starts_at_full_white_and_keeps_a_sample():
    world = family_room()
    run(world, ToolId.GREYS)
    run(world, ToolId.ROOM)
    for lamp in world.lamps.values():
        lamp.level = 0.0
    world.sun, world.day, world.rest = (30.0, 200.0), 300.0, 0.0
    assert run(world, ToolId.DAYLIGHT).ended == "sample"
    assert worked(world).daylight[0].lux == pytest.approx(300, rel=.06)
    world.day = 2000.0                                               # brighter than the screen can go
    run(world, ToolId.DAYLIGHT)
    assert worked(world).daylight[-1].lux == pytest.approx(900 / 1.15, rel=.02)


# ---- Look and check ----

def test_small_steps_on_a_photo_move_the_picture_and_stop_at_their_limit():
    world = _true_room()
    run(world, ToolId.ROOM)
    before = worked(world).display.matched_lux
    sitting = flow.opened(ToolId.DIFFERENCE, world.house()).sitting
    if sitting.ask is Ask.FIRST:
        sitting = flow.answered(sitting, Answer(choice="anyway"), world.house()).sitting
    for _ in range(TRIM_MAX):
        outcome = flow.answered(sitting, Answer(choice="dimmer"), world.house())
        apply(world, outcome)
        sitting = outcome.sitting
    assert worked(world).trim.brighter == -TRIM_MAX and worked(world).display.matched_lux == pytest.approx(before * 2 ** .5)
    past = flow.answered(sitting, Answer(choice="dimmer"), world.house())
    assert past.keep == () and past.sitting.hint == "at-limit"
    run(world, ToolId.ROOM)
    assert worked(world).trim.brighter == 0 and worked(world).display.matched_lux == pytest.approx(before), "the room judges it"


def test_before_is_the_photo_as_bright_as_the_tv_makes_it():
    world = _true_room()
    run(world, ToolId.ROOM)
    sitting = flow._begun(flow.opened(ToolId.DIFFERENCE, world.house()).sitting, (), facts(world.house())).sitting
    plain = flow.answered(sitting, Answer(choice="swap"), world.house()).sitting
    assert plain.plain_lux == pytest.approx(max(world.on_card(1, _levels(world))), rel=.08)
    assert flow.drawing_of(plain, world.house()) is None
    with pytest.raises(SetupRefused, match="not_an_answer"):
        flow.answered(plain, Answer(choice="dimmer"), world.house())
    assert flow.answered(plain, Answer(choice="swap"), world.house()).sitting.plain_lux is None


def test_a_lamp_seen_in_the_glass_is_taken_off_until_it_is_looked_at_again():
    world = _true_room()
    run(world, ToolId.ROOM)
    run(world, ToolId.SEAT, Saying(world, GLASS=["yes"]))
    assert worked(world).display.glass > 0
    run(world, ToolId.SEAT, Saying(world, GLASS=["no"]))
    assert worked(world).display.glass == 0


# ---- Any tool, any time ----

def test_a_tool_offers_the_one_it_works_better_after_and_takes_no_for_an_answer():
    world = family_room()
    outcome = flow.opened(ToolId.BRIGHTNESS, world.house())
    assert (outcome.sitting.ask, outcome.sitting.other) == (Ask.FIRST, ToolId.TV_SETTINGS)
    apply(world, outcome)
    assert flow.answered(outcome.sitting, Answer(choice="first"), world.house()).sitting.tool is ToolId.TV_SETTINGS
    assert flow.answered(outcome.sitting, Answer(choice="anyway"), world.house()).sitting.ask is Ask.HANG
    first_evening(world)
    assert flow.opened(ToolId.BRIGHTNESS, world.house()).sitting.ask is not Ask.FIRST, "all done: straight in"


def test_only_a_tool_with_nothing_to_judge_is_refused():
    world = family_room()
    world.sun = (20.0, 180.0)
    refused = {tool for tool in TOOLS if _refuses(tool, world)}
    assert refused == {ToolId.BRIGHTNESS, ToolId.ROOM, ToolId.LAMPS}
    world.sun = (-20.0, 180.0)
    assert {tool for tool in TOOLS if _refuses(tool, world)} == {ToolId.DAYLIGHT}


def _refuses(tool: ToolId, world: World) -> bool:
    try:
        flow.opened(tool, world.house())
    except SetupRefused:
        return True
    return False


_ANSWERS = sorted({(ask, choice) for ask, step in flow._STEP_OF.items() for choice in STEPS[step].answers}
                  | {(Ask.BAND, choice) for choice in STEPS["band"].answers} | {(Ask.HOLDS, c) for c in STEPS["holds"].answers}
                  | {(Ask.PAD, choice) for choice in STEPS["room"].answers}
                  | {(Ask.COMPARE, choice) for choice in STEPS["lamp-compare"].answers})


@pytest.mark.parametrize("tool", list(ToolId))
@pytest.mark.parametrize("ask, choice", [pair for pair in _ANSWERS if pair[1] != "tick" and pair != (Ask.SQUARE, "darker")])
def test_no_answer_given_again_and_again_leaves_a_person_where_they_are(tool, ask, choice):
    """Each press changes the sitting, and the tool ends whatever is said (mutation probe: let "patchy" always
    send back to the settings -> it never ends). A grey square's Darker goes on towards black, visibly; Gone beside
    it leaves it. A trim's small steps end at their limit, and say so once; Show before goes to and fro."""
    world = family_room()
    if tool is ToolId.DAYLIGHT:
        world.sun, world.day = (30.0, 200.0), 300.0
    person, before, trims = Saying(world, **{ask.name: [choice]}), [], ask in (Ask.DIFFERENCE, Ask.SHADOWS)
    if ask is Ask.FIRST and choice == "first":
        return                                                      # the other tool, which has this test of its own

    def stands_still(sitting):
        if trims and sitting.ask is ask:
            return len(before) > 2 * TRIM_MAX + 3 or before.append(sitting) is not None
        assert sitting not in before[-1:], f"{sitting.ask} {choice} changed nothing"
        before.append(sitting)
        return False
    run(world, tool, person, until=stands_still)


@pytest.mark.parametrize("tool", list(ToolId))
def test_cant_tell_never_ends_the_evening(tool):
    world = family_room()
    if tool is ToolId.DAYLIGHT:
        world.sun, world.day = (30.0, 200.0), 300.0
    unsure = {ask.name: ["cant-tell"] for ask, step in {**flow._STEP_OF, Ask.BAND: "band", Ask.HOLDS: "holds"}.items()
              if "cant-tell" in STEPS[step].answers}
    assert run(world, tool, Saying(world, **unsure)).ended in (
        "done", "unsure", "matches", "sample", "changed-tv", "greys-off"), tool


def test_undo_withdraws_the_light_just_matched_and_asks_it_again():
    world = replace(family_room(), curve=GreyCurve())
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS, until=lambda sitting: sitting.ask is Ask.NEXT)
    before = len(world.matches)
    undone = flow.answered(outcome.sitting, Answer(choice="undo"), world.house())
    assert undone.undo and undone.sitting.ask is Ask.WHERE and undone.sitting.light == outcome.sitting.light
    assert len(world.matches) == before
    with pytest.raises(SetupRefused, match="not_an_answer"):
        flow.answered(undone.sitting, Answer(choice="brighter"), world.house())


def test_a_lamp_that_does_not_follow_is_named_until_the_person_says_how():
    world = replace(family_room(), curve=GreyCurve())
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS, until=lambda sitting: sitting.ask is Ask.WHERE)
    world.lamps["sofa"].level, world.lamps["shelf"].level = 1.0, 0.0
    for key in ("ceiling", "reading", "hall"):
        world.lamps[key].level = 0.0
    world.lamps["reading"].level = 1.0
    sitting = outcome.sitting
    assert sitting.light == "sofa"
    assert [light.light for light in flow.not_following(sitting, world.house())] == ["reading"]
    joined = flow.answered(sitting, Answer(choice="one-switch"), world.house()).sitting
    assert flow.not_following(joined, world.house()) == ()
    assert {lit.light for lit in flow.lit_lights(joined, world.house())} == {"sofa", "reading"}


def test_every_picture_is_a_drawing_a_player_takes():
    screens = (SCREEN, Screen(1920, 1080, (0, 0, 1920, 1080), None), Screen(1080, 1920, (60, 300, 960, 1300), .5))
    for screen in screens:
        for drawing in (drawings.even(screen), drawings.black(screen), drawings.glance(screen, CURVE),
                        drawings.card_boxes(screen, (1, 2, 3)), drawings.paper(screen, (.5, .5, .5), (1, 2, 3), 2),
                        *(reference.picture(tool, step, screen, dark=dark) for tool in TV_TOOLS
                          for step in (flow.StepId.HANG, flow.StepId.DARK, flow.StepId.TV_CHANGED) for dark in (False, True))):
            assert valid_drawing(drawing)
            assert all(x + w <= screen.width and y + h <= screen.height for x, y, w, h, *_ in drawing)


class Saying(Person):
    """Answers some asks with a set word, in turn (the last one again), and the rest as it sees them."""

    def __init__(self, world: World, **words: list[str]):
        super().__init__(world)
        self.words = words

    def answer(self, sitting) -> Answer:
        said = self.words.get(sitting.ask.name)
        if said is None:
            return super().answer(sitting)
        return Answer(choice=said.pop(0) if len(said) > 1 else said[0])


def _true_room(**more) -> World:
    return replace(family_room(), curve=GreyCurve(), **more)


def test_a_measured_light_is_no_lamp_of_tonights_match():
    world = _true_room(sun=None, day=5.0)
    outcome = run(world, ToolId.ROOM, until=lambda sitting: sitting.ask is Ask.PAD)
    assert "daylight" not in {lit.light for lit in flow.lit_lights(outcome.sitting, world.house())}


class Switching(Person):
    """Someone changes a lamp once, at the third press of a card match."""

    def __init__(self, world: World, levels: dict[str, float]):
        super().__init__(world)
        self.change, self.pads, self.hints = levels, 0, []

    def answer(self, sitting) -> Answer:
        self.hints.append(sitting.hint)
        self.pads += sitting.ask is Ask.PAD
        if self.pads == 3 and self.change:
            self.levels |= self.change
            for key, level in self.change.items():
                self.world.lamps[key].level = level
            self.change = {}
        return super().answer(sitting)


@pytest.mark.parametrize("tool", [ToolId.ROOM])
def test_a_lamp_that_changes_during_a_match_begins_it_again_and_only_the_new_light_is_kept(tool):
    world = _true_room()
    lamp = next(key for key, one in world.lamps.items() if one.level > 0)
    person = Switching(world, {lamp: 0.0})
    assert run(world, tool, person).ended == "done"
    told = [hint == "light-changed" for hint in person.hints]
    assert sum(now and not before for before, now in zip([False, *told], told, strict=False)) == 1 and not told[-1]
    kept = [match.seen for match in world.matches if match.kind is Kind.ROOM]
    assert len(kept) == 1 and lamp not in {lit.light for lit in kept[0].lights}


@pytest.mark.parametrize("ask", [Ask.COMPARE, Ask.COLOUR, Ask.WHERE])
def test_a_lamp_that_changes_at_any_question_of_a_daylight_match_begins_it_again(ask):
    """Each is the answer before the match is kept, or on the way to it."""
    world = replace(_true_room(sun=(30.0, 180.0), day=100.0))
    lamp = next(key for key, one in world.lamps.items() if one.level > 0)
    outcome = run(world, ToolId.DAYLIGHT, until=lambda sitting: sitting.ask is ask)
    assert outcome.sitting is not None
    world.lamps[lamp].level = 0.0
    words = {Ask.COMPARE: "same", Ask.COLOUR: "same", Ask.WHERE: "across"}
    again = flow.answered(outcome.sitting, Answer(choice=words[ask]), world.house())
    assert not again.keep and again.sitting is not None
    assert (again.sitting.ask, again.sitting.card, again.sitting.hint, again.sitting.moved) == (
        Ask.PAD, 1, "light-changed", (flow.LampMoved(light=lamp, how="off", was=1.0, now=0.0),))
    back = flow.answered(again.sitting, Answer(choice="carry-on"), world.house())
    assert back.light_changes == "carry-on" and not back.keep
    assert back.sitting == outcome.sitting, "where it was, the card and all its answers"
    kept = flow.answered(back.sitting, Answer(choice=words[ask]), replace(world.house(), light_changes="carry-on"))
    assert kept.sitting is None or kept.sitting.hint != "light-changed"
    if kept.sitting is not None and kept.sitting.under is not None:
        assert kept.sitting.closeness is Closeness.ROUGH, "settled in the light before"


def test_where_light_changes_are_ignored_no_lamp_begins_a_match_again():
    """The match is kept under the lights at its last answer."""
    world = _true_room()
    world.light_changes = "carry-on"
    lamp = next(key for key, one in world.lamps.items() if one.level > 0)
    person = Switching(world, {lamp: .5})
    assert run(world, ToolId.ROOM, person).ended == "done" and "light-changed" not in person.hints
    [kept] = [match.seen for match in world.matches if match.kind is Kind.ROOM]
    assert {lit.light: lit.level for lit in kept.lights}[lamp] == .5


@pytest.mark.parametrize("choice", ["carry-on", "start-again"])
@pytest.mark.parametrize(("was", "now"), [(1.0, .7), (1.0, .5), (1.0, .3), (.3, 1.0)])
def test_a_match_that_carried_on_is_as_bright_as_the_card_in_the_new_light(choice, was, now):
    """The lamp changes when the pad has nearly closed in. Mutation probe: keep the old turns in pad.py `anew` -> the
    brightness of the old light is kept."""
    def made(change):
        world = _true_room()
        world.light_changes = choice
        lamp = next(key for key, one in world.lamps.items() if one.level > 0)
        world.lamps[lamp].level = was if change else now
        person = Person(world)
        at = run(world, ToolId.ROOM, person, until=lambda sitting: sitting.pad is not None and bool(sitting.pad.turns)).sitting
        if change:
            world.lamps[lamp].level = person.levels[lamp] = now
            if choice == "start-again":                         # the button in the step
                at = flow.answered(at, person.answer(at), world.house()).sitting
                at = flow.answered(at, Answer(choice="carry-on"), world.house()).sitting
                world.light_changes = "carry-on"
        for _ in range(60):
            if at.ask is not Ask.PAD:
                return at.pad.kept
            at = flow.answered(at, person.answer(at), world.house()).sitting
        raise AssertionError("never ends")
    assert made(True) == pytest.approx(made(False), rel=.08)


def test_the_way_back_is_gone_once_the_new_match_is_made():
    world = _true_room()
    lamp = next(key for key, one in world.lamps.items() if one.level > 0)
    at = run(world, ToolId.ROOM, until=lambda sitting: sitting.ask is Ask.PAD).sitting
    at = flow.answered(at, Answer(choice="dimmer"), world.house()).sitting
    with pytest.raises(SetupRefused, match="not_an_answer"):        # nothing began it again
        flow.answered(at, Answer(choice="carry-on"), world.house())
    world.lamps[lamp].level = .5
    again = flow.answered(at, Answer(choice="dimmer"), world.house()).sitting
    assert again.before is not None and again.before.pad == at.pad
    pressed = flow.answered(again, Answer(choice="dimmer"), world.house()).sitting
    assert (pressed.before, pressed.hint) == (again.before, "light-changed"), "a pad is pressed without looking"
    world.lamps[lamp].level = .2
    twice = flow.answered(pressed, Answer(choice="dimmer"), world.house()).sitting
    assert twice.before == again.before, "the match that had got somewhere, not the one just begun"
    over = flow.answered(twice, Answer(choice="close-enough"), world.house()).sitting
    assert over.before is None and over.hint is None


def test_the_step_says_what_each_lamp_did():
    world = _true_room()
    at = run(world, ToolId.ROOM, until=lambda sitting: sitting.ask is Ask.PAD).sitting
    lamp = next(iter(world.lamps))
    def said(**how):
        moved = (flow.LampMoved(**({"light": lamp, "was": .8, "now": .3} | how)),)
        return step_view(at.model_copy(update={"hint": "light-changed", "moved": moved}), world.house(), built_in(), None).hint
    assert said(how="level").startswith(f"{lamp} went from 80 % to 30 % while you matched")
    assert said(how="off").startswith(f"{lamp} went off ") and said(how="on").startswith(f"{lamp} went on ")
    assert said(how="colour").startswith(f"{lamp} changed color ")
    assert said(how="off", light="gone").startswith("A lamp changed while")


def test_a_change_of_colour_counts_by_how_it_looks():
    def lit_at(colour):
        return (LitLight(light="sofa", level=1.0, colour=colour_light(colour), bulb="b"),)

    def moved(one, other):
        return bool(flow._moved(lit_at(one), lit_at(other)))

    kelvin = [KelvinColour(kelvin=value) for value in (2049, 2051, 2700, 3000, 5000, 5100)]
    assert not moved(kelvin[0], kelvin[1]) and not moved(kelvin[4], kelvin[5])
    assert moved(kelvin[2], kelvin[3])


def test_a_dimmed_lamp_is_back_only_at_its_level():
    lamp = replace(_true_room().house().lights["daylight"], measured=False, dimmable=True, on=True, level=1.0)
    assert not flow.as_asked(lamp, .3) and flow.as_asked(replace(lamp, level=.31), .3)
    assert flow.as_asked(replace(lamp, dimmable=False), .3) and not flow.as_asked(replace(lamp, on=False), .3)


def test_a_lamp_that_drifts_a_little_does_not_begin_the_match_again():
    world = _true_room()
    lamp = next(key for key, one in world.lamps.items() if one.level > 0)
    person = Switching(world, {lamp: world.lamps[lamp].level - .02})
    assert run(world, ToolId.ROOM, person).ended == "done"
    assert "light-changed" not in person.hints


def test_lamps_that_come_back_after_each_lamp_do_not_begin_the_room_match_again():
    world = _true_room()
    person = Switching(world, {})
    run(world, ToolId.LAMPS, person)
    assert world.asks and "light-changed" not in person.hints


def test_a_new_display_state_is_tied_by_a_room_matched_with_no_lamp_on():
    world = _true_room(rest=30.0)
    for lamp in world.lamps.values():
        lamp.level = 0.0
    assert run(world, ToolId.ROOM).ended == "done"
    run(world, ToolId.CHANGED)
    world.m = 450.0
    assert run(world, ToolId.ROOM).ended in ("done", "matches")
    assert worked(world).state.tied and worked(world).display.matched_lux == pytest.approx(450, rel=.07)


def test_a_square_that_comes_back_twice_is_not_kept():
    world = family_room()
    assert run(world, ToolId.GREYS, Saying(world, COMES_BACK=["yes"])).ended == "patchy"
    assert world.asks.count(Ask.COMES_BACK) == 2 and worked(world).state.greys == "untrue"
    world = family_room()
    assert run(world, ToolId.GREYS, Saying(world, COMES_BACK=["yes", "no"])).ended == "done"


def test_a_light_removed_from_the_house_under_a_part_is_passed_over():
    world = _true_room()
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS, until=lambda sitting: sitting.ask is Ask.PAD and sitting.light is not None)
    gone = outcome.sitting.light
    del world.lamps[gone], world.lamps[outcome.sitting.queue[0]]
    after = flow.answered(outcome.sitting, Answer(choice="brighter"), world.house())
    assert after.keep == () and after.sitting.light == outcome.sitting.queue[1]


def test_a_lamp_home_assistant_cannot_dim_keeps_its_one_match():
    world = _true_room()
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS, until=lambda sitting: sitting.low)
    before = len(world.matches)
    after = flow.answered(outcome.sitting, Answer(choice="switched"), world.house())
    assert after.sitting.ask is Ask.NEXT and after.keep == () and len(world.matches) == before


def test_lamps_on_one_switch_are_matched_once():
    world = _true_room()
    run(world, ToolId.ROOM)
    outcome = run(world, ToolId.LAMPS, until=lambda sitting: sitting.ask is Ask.WHERE)
    also = outcome.sitting.queue[0]
    world.lamps[also].level = 1.0
    joined = flow.answered(outcome.sitting, Answer(choice="one-switch"), world.house()).sitting
    assert also in joined.joined and also not in joined.queue


def test_only_a_light_of_its_own_can_be_said_not_to_reach():
    world = _true_room()
    run(world, ToolId.ROOM)
    world.sun, world.day = (30.0, 200.0), 300.0
    outcome = run(world, ToolId.DAYLIGHT, until=lambda sitting: sitting.ask is Ask.WHERE)
    if outcome.sitting is not None:
        with pytest.raises(SetupRefused, match="not_an_answer"):
            flow.answered(outcome.sitting, Answer(choice="does-not-reach"), world.house())


def test_a_card_darker_than_the_screens_own_black_ends_the_pad():
    world = _true_room()
    outcome = run(world, ToolId.ROOM, until=lambda sitting: sitting.ask is Ask.PAD)
    sitting = outcome.sitting
    for _ in range(40):
        if sitting is None or sitting.ask is not Ask.PAD:
            break
        sitting = flow.answered(sitting, Answer(choice="dimmer"), world.house()).sitting
    else:
        raise AssertionError("the pad never ends")


# ---- What a review found ----

def test_a_band_still_patchy_has_the_lamps_find_the_displays_curve():
    world = replace(family_room(), fine=.7, curve=GreyCurve(2.9, 0.0))
    first_evening(world)
    assert states(world)[ToolId.GREYS] == "skipped"
    outcome = run(world, ToolId.LAMPS)
    assert outcome.ended == "matches" and worked(world).state.curve.power == pytest.approx(2.9, abs=.15)
    # The band shown evenly later takes that word back: the greys can be read.
    world.fine = 1.0
    run(world, ToolId.GREY_BAND)
    assert states(world)[ToolId.GREYS] == "to-do"


def test_a_signal_is_only_tried_until_black_is_kept():
    world = replace(family_room(), signal="limited")
    run(world, ToolId.ROOM)
    kept = len(world.matches)
    outcome = run(world, ToolId.BLACK, until=lambda sitting: sitting.ask is Ask.BLACK)
    assert outcome.sitting.signal_range == "full" and world.signal == "limited" and len(world.matches) == kept
    run(world, ToolId.BLACK)
    assert world.signal == "full" and states(world)[ToolId.ROOM] == "again-light"


def test_photo_walls_own_settings_go_to_neutral_with_the_first_match_after_the_tv_was_set():
    world = family_room()
    run(world, ToolId.BRIGHTNESS, AtTheRemote(world))
    assert run(world, ToolId.ROOM).neutral
    assert not run(world, ToolId.ROOM).neutral


def test_brightness_starts_over_when_no_lamp_it_knew_is_left():
    world = World(lamps={"sofa": Lamp(60, level=1.0)}, rest=1.5, curve=GreyCurve())
    first_evening(world)
    world.lamps = {"new": Lamp(60, level=1.0)}
    world.m *= .5
    run(world, ToolId.CHANGED)
    first_evening(world)
    assert states(world)[ToolId.BRIGHTNESS] == "done" and worked(world).state.tied
    assert first_due(built_in().paths[FIRST_EVENING], facts(world.house())) is None
    assert drawn_as_shown(world, _levels(world)) == pytest.approx(1, abs=.08)


def test_a_match_of_the_room_ties_the_tv_when_its_lamps_are_known_and_a_later_one_is_checked():
    world = replace(family_room(), curve=GreyCurve())
    first_evening(world)
    run(world, ToolId.LAMPS)
    before = {view.light: view.lux for view in worked(world).lights}
    world.m *= .6
    run(world, ToolId.CHANGED)
    assert run(world, ToolId.ROOM).ended == "matches"
    assert states(world)[ToolId.ROOM] == states(world)[ToolId.LAMPS] == "done"
    assert {view.light: view.lux for view in worked(world).lights} == pytest.approx(before, rel=.06)
    world.lamps["sofa"].lux *= .3                                           # nobody said so: the sum tells
    assert run(world, ToolId.ROOM).ended == "off"


def test_a_lamp_said_to_have_changed_ties_nothing():
    world = replace(family_room(), curve=GreyCurve())
    first_evening(world)
    run(world, ToolId.LAMPS)
    world.lamps["sofa"].lux *= 3
    run(world, ToolId.CHANGED, Saying(world, CHANGED=["lamp"]))
    run(world, ToolId.CHANGED)
    run(world, ToolId.ROOM)
    assert worked(world).state.tied
    tie = next(match.seen for match in world.matches[::-1] if match.kind is Kind.ANCHOR)
    assert tie.lights and "sofa" not in {lit.light for lit in tie.lights}


def test_a_step_that_would_be_cut_short_is_not_taken():
    world = replace(family_room(), software=replace(NEUTRAL_SOFTWARE, colour_temperature_kelvin=KELVIN_MIN + 100))
    run(world, ToolId.ROOM)
    asked = flow.opened(ToolId.DIFFERENCE, world.house())
    while asked.sitting.ask is not Ask.DIFFERENCE:
        asked = flow.answered(asked.sitting, Answer(choice="anyway"), world.house())
    warmer = flow.answered(asked.sitting, Answer(choice="warmer"), world.house())
    assert warmer.keep == () and warmer.sitting.hint == "at-limit"
    assert flow.answered(asked.sitting, Answer(choice="cooler"), world.house()).keep


def test_by_day_the_first_evening_waits_for_the_tv_and_goes_past_nothing():
    world = replace(family_room(), sun=(30.0, 180.0))
    path = built_in().paths[FIRST_EVENING]
    for tool in path[:path.index(ToolId.BRIGHTNESS)]:
        run(world, tool)
    assert first_due(path, facts(world.house())) is ToolId.BRIGHTNESS


def test_the_settings_behind_a_fault_keep_what_was_said_and_ask_whether_anything_changed():
    world = replace(family_room(), curve=GreyCurve())
    run(world, ToolId.GREY_BAND, Saying(world, BAND=["patchy", "even"]))
    assert Ask.TV_CHANGED not in world.asks and states(world)[ToolId.TV_SETTINGS] == "to-do", "nothing rests on it yet"
    first_evening(world)
    said = world.matches[-1]

    class Untouched(Saying):
        changed_tv = "no"

        def answer(self, sitting):
            if sitting.ask is Ask.BAND_FIX:
                return Answer(choice="next", lines={"noise": "greyed-out"})
            return super().answer(sitting)

    run(world, ToolId.GREY_BAND, Untouched(world, BAND=["patchy", "even"]))
    assert Ask.TV_CHANGED in world.asks and states(world)[ToolId.BRIGHTNESS] == "done"
    lists = [match.seen for match in world.matches if match.kind is Kind.SETTINGS]
    assert lists[-1].lines == {"sharpness": "done", "noise": "greyed-out"} and said in world.matches
    run(world, ToolId.GREY_BAND, Saying(world, BAND=["patchy", "even"]))
    assert states(world)[ToolId.BRIGHTNESS] == "again-light"


# ---- What the review of the TV's tools found (pull request 245) ----

def test_a_turned_setting_that_moves_the_greys_makes_them_due_and_no_other_look():
    for tool, person in ((ToolId.WHITES, {"WHITE": ["not-white", "all"]}), (ToolId.GREY_BAND, {"LINES": ["glow", "clean"]}),
                         (ToolId.BRIGHTNESS, {"DARK": ["none", "yes"]})):
        world = _true_room()
        first_evening(world)
        run(world, tool, Saying(world, **person))
        now = states(world)
        assert now[ToolId.GREYS] == "look-again", tool
        assert {now[one] for one in (ToolId.HOLDS, ToolId.BLACK, ToolId.GREY_BAND, ToolId.WHITES)} == {"done"}, tool
    world = _true_room(signal="limited")
    run(world, ToolId.GREYS)
    run(world, ToolId.BLACK)
    assert world.signal == "full" and states(world)[ToolId.GREYS] == "look-again"


def test_a_setting_turned_counts_when_the_person_stops_before_the_next_question_and_no_takes_it_back():
    """Mutation probe: keep the mark only with "yes" -> the stopped one reads done."""
    for tool, person, due in ((ToolId.WHITES, {"WHITE": ["not-white"]}, ToolId.GREYS), (ToolId.HOLDS, {}, ToolId.BLACK),
                              (ToolId.TV_SETTINGS, {}, ToolId.BLACK)):
        world = _true_room()
        first_evening(world)
        before = states(world)
        asked = run(world, tool, Saying(world, **person), until=lambda sitting: sitting.ask is Ask.TV_CHANGED)
        assert states(world)[due] == "look-again", tool
        apply(world, flow.answered(asked.sitting, Answer(choice="no"), world.house()))
        assert states(world) == before, tool
        assert world.matches[-1].kind is Kind.SETTINGS, "what was said of the list stays"


@pytest.mark.parametrize("tool, ask", [(ToolId.GREY_BAND, Ask.LINES), (ToolId.BRIGHTNESS, Ask.DARK), (ToolId.BRIGHTNESS, Ask.HOLDS)])
def test_a_tool_left_before_its_last_look_is_still_to_do(tool, ask):
    world = family_room()
    run(world, tool, until=lambda sitting: sitting.ask is ask)
    assert states(world)[tool] == "to-do"
    run(world, tool)
    assert standings(facts(world.house()))[tool].settled


def test_photo_walls_own_settings_go_to_neutral_whatever_tool_makes_the_first_match():
    world = _true_room()
    run(world, ToolId.BRIGHTNESS, AtTheRemote(world))
    outcome, neutral = flow.opened(ToolId.LAMPS, world.house()), []
    person = Person(world)
    while outcome.sitting is not None:
        apply(world, outcome)
        neutral.append(outcome.neutral)
        for key, lamp in world.lamps.items():
            lamp.level = (person.levels if outcome.sitting.lamps is None else outcome.sitting.lamps).get(key, 0.0)
        outcome = flow.answered(outcome.sitting, person.answer(outcome.sitting), world.house())
    assert neutral.count(True) == 1


def test_the_first_evening_never_comes_back_to_a_look_it_has_had():
    """The settings that every look rests on are turned before the looks, whatever the TV does wrong."""
    world = replace(family_room(), dims=True, glows=True, crushed=True, merges=("not-white",), range_wrong=True)
    path, done = built_in().paths[FIRST_EVENING], []
    while (tool := first_due(path, facts(world.house()))) is not None:
        assert tool not in done, tool
        run(world, tool, AtTheRemote(world))
        done.append(tool)
    assert done == [tool for tool in path]


def test_a_fault_left_as_it_is_does_not_read_as_done():
    world = replace(family_room(), glows=True, crushed=True, merges=("not-colour",))
    assert [run(world, tool).ended for tool in (ToolId.GREY_BAND, ToolId.WHITES, ToolId.BLACK)] == ["glows", "white-clips", "dark-later"]
    assert run(world, ToolId.BRIGHTNESS, AtTheRemote(world)).ended == "dark-lost"
    now = states(world)
    assert {now[tool] for tool in (ToolId.GREY_BAND, ToolId.WHITES, ToolId.BLACK, ToolId.BRIGHTNESS)} == {"limit"}
    assert run(world, ToolId.BLACK).ended == "dark-lost", "Brightness has been there: it promises nothing more"


@pytest.mark.parametrize("words", [{"BLACK": ["cant-tell"]}, {"BLACK": ["none", "cant-tell"]},
                                   {"BLACK": ["none", "yes"], "BLACK_STILL": ["cant-tell"]}])
def test_who_cant_tell_at_black_keeps_the_signal_and_every_match(words):
    world = _true_room(range_wrong=True)
    first_evening(world)
    assert world.signal == "limited"
    before = states(world)
    assert run(world, ToolId.BLACK, Saying(world, **words)).ended == "unsure"
    assert world.signal == "limited" and states(world) == {**before, ToolId.BLACK: "unsure"}


def test_a_match_the_screen_could_not_reach_or_that_was_hard_to_judge_does_not_claim_paper():
    world = _true_room(m=20.0)
    assert run(world, ToolId.ROOM).ended == "beyond"
    world = _true_room(m=20.0)
    assert run(world, ToolId.BRIGHTNESS).ended == "highest" and run(world, ToolId.ROOM).ended == "highest"
    world = _true_room()
    assert run(world, ToolId.ROOM, Saying(world, PAD=["close-enough"])).ended == "rough"


def test_brightness_looks_again_whether_the_tv_holds_at_its_new_light():
    world = family_room()
    run(world, ToolId.HOLDS)
    assert states(world)[ToolId.HOLDS] == "done"
    world.dims = True
    assert run(world, ToolId.BRIGHTNESS, AtTheRemote(world)).ended == "drifts"
    assert states(world)[ToolId.HOLDS] == "drifts" and states(world)[ToolId.BRIGHTNESS] == "done"
