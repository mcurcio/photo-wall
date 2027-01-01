"""The sitting (decision 0048 §5), answered by a simulated person at a simulated Frame: a display with its
own curve, lamps with their own light, fall, colour and dimming, and an eye that says which of paper and
card is brighter. What the person never knows (the numbers) must come out right."""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from uuid import uuid4

import pytest

from central.frame_setup import drawings, flow
from central.frame_setup.curve import GreyCurve
from central.frame_setup.flow import Answer, Ask, Part, SetupRefused
from central.frame_setup.model import ACROSS, House, HouseLight, Kind, Match, Screen, StateSeen
from central.frame_setup.work_out import MODELLED, light_at_card, work_out
from contracts.drawing import drive_at, lit, valid_drawing
from contracts.frame_lighting import AT_FULL, FrameLighting, Paper, WashLight
from contracts.light_physics import close_share, luminance
from contracts.node_picture import DisplayLight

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
    matches: list[Match] = field(default_factory=list)
    now: float = 1000.0
    signal: str = "auto"
    hand: dict[str, float] = field(default_factory=dict)
    presses: int = 0
    asks: list[Ask] = field(default_factory=list)

    def house(self) -> House:
        lights = {key: HouseLight(light=key, name=key, lamp=True, dimmable=lamp.dimmable, fixed=False, measured=False,
                                  on=lamp.level > 0, level=lamp.level, colour=lamp.colour, bulb=f"bulb-{lamp.dimming}-{lamp.dimmable}")
                  for key, lamp in self.lamps.items()}
        lights["room"] = HouseLight("room", "Room", False, False, True, False, True, 1.0, NEUTRAL, "room")
        lights["daylight"] = HouseLight("daylight", "Daylight", False, False, False, True, self.day > 0, 200.0, DAY, MODELLED)
        return House(now=self.now, sun=self.sun, screen=SCREEN, display=DisplayLight(900.0, .0008),
                     signal_range=self.signal, correction=None, lights=lights, matches=tuple(self.matches),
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

    def __init__(self, world: World):
        self.world = world
        self.levels = {key: lamp.level for key, lamp in world.lamps.items()}

    def paper(self, sitting):
        box = drawings.cards(SCREEN)[sitting.card].box
        drawing = flow.drawing_of(sitting, self.world.house())
        assert valid_drawing(drawing)
        beside = box[0] + box[2] + 5 if sitting.card == 2 else box[0] - 5
        return self.world.shown(drive_at(drawing, beside, box[1] + box[3] // 2))

    def answer(self, sitting) -> Answer:
        world, ask = self.world, sitting.ask
        on = self.levels if sitting.lamps is None else {key: sitting.lamps.get(key, 0.0) for key in world.lamps}
        card = world.on_card(sitting.card, on)
        if ask is Ask.PLAINEST:
            return Answer(choice="alike")
        if ask is Ask.BLACK:
            return Answer(choice="square", square=18 if world.range_wrong and world.signal == "full" else 3)
        if ask is Ask.OWN_LIGHT:
            return Answer(choice="followed")
        if ask is Ask.GLANCE:
            return Answer(choice="none" if world.curve == GreyCurve() else "some")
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
        if ask is Ask.STEADY:
            return Answer(choice="no" if world.dims else "yes")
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
        if ask is Ask.PAPER:
            return Answer(choice="canvas")
        if ask is Ask.PRINT:
            return Answer(choice="right")
        if ask is Ask.WHITE:
            return Answer(choice="square", square=252)
        raise AssertionError(ask)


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


def run(world: World, part: Part, person: Person | None = None, until=lambda sitting: False) -> flow.Outcome:
    person = person or Person(world)
    world.presses, world.asks = 0, []
    outcome = flow.opened(part, world.house())
    apply(world, outcome)
    while outcome.sitting is not None and not until(outcome.sitting):
        sitting = flow.Sitting.model_validate_json(outcome.sitting.model_dump_json(), strict=True)     # as stored
        world.asks.append(sitting.ask)
        for key in world.lamps:
            world.lamps[key].level = (person.levels if sitting.lamps is None else sitting.lamps).get(key, 0.0)
        outcome = flow.answered(sitting, person.answer(sitting), world.house())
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


def test_the_display_part_takes_four_answers_and_leaves_the_greys_for_next():
    world = family_room()
    outcome = run(world, Part.DISPLAY)
    assert world.asks == [Ask.PLAINEST, Ask.BLACK, Ask.OWN_LIGHT, Ask.GLANCE]
    assert (outcome.ended, world.signal) == ("greys-next", "full")
    good = replace(family_room(), curve=GreyCurve())
    assert run(good, Part.DISPLAY).ended == "done"


def test_a_display_that_hides_dark_squares_gets_the_other_signal_range_and_is_asked_again():
    world = replace(family_room(), range_wrong=True)
    run(world, Part.DISPLAY)
    assert world.asks[1:3] == [Ask.BLACK, Ask.BLACK] and world.signal == "limited"


def test_the_grey_squares_find_the_displays_curve():
    world = family_room()
    run(world, Part.DISPLAY)
    assert run(world, Part.GREYS).ended == "done"
    curve = worked(world).state.curve
    for light in (.02, .1, .4, .8):
        assert curve.light(CURVE.drive(light)) == pytest.approx(light, rel=.04)


def test_a_display_that_shows_fine_patterns_wrong_stops_the_greys():
    world = replace(family_room(), fine=.7)
    assert run(world, Part.GREYS).ended == "fine-patterns"
    assert worked(world).state.greys == "untrue" and worked(world).correction is None


def test_the_first_usable_picture_is_right_for_tonights_lamps():
    world = family_room()
    run(world, Part.DISPLAY)
    run(world, Part.GREYS)
    outcome = run(world, Part.ROOM)
    assert outcome.ended == "done" and world.asks[-1] is Ask.STEADY
    levels = {k: lamp.level for k, lamp in world.lamps.items()}
    assert drawn(world, levels, 1) == pytest.approx(1, abs=.05)
    assert world.presses < 30


def test_a_whole_evening_ends_with_every_mix_of_lamps_right_at_the_cards():
    """The goal's own yardstick: white never more than 10 % over the card, any mix, any level."""
    world = family_room()
    for part in (Part.DISPLAY, Part.GREYS, Part.ROOM):
        run(world, part)
    outcome = run(world, Part.LIGHTS)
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


def test_a_display_that_dims_dark_pictures_keeps_no_match_and_refuses_the_lights():
    world = replace(family_room(), dims=True)
    assert run(world, Part.ROOM).ended == "display-dims"
    assert [view.light for view in worked(world).lights if view.light != "daylight"] == ["room"]
    with pytest.raises(SetupRefused, match="display_dims"):
        flow.opened(Part.LIGHTS, world.house())
    world.dims = False                                               # its menu was changed: the room again
    assert run(world, Part.ROOM).ended == "done" and world.asks[-1] is Ask.STEADY
    assert flow.opened(Part.LIGHTS, world.house()).sitting is not None


def test_the_ladder_is_climbed_in_order_and_lamps_wait_for_dark():
    world = family_room()
    with pytest.raises(SetupRefused, match="room_first"):
        flow.opened(Part.LIGHTS, world.house())
    world.sun = (20.0, 180.0)
    with pytest.raises(SetupRefused, match="too_light"):
        flow.opened(Part.ROOM, world.house())


def test_undo_withdraws_the_light_just_matched_and_asks_it_again():
    world = replace(family_room(), curve=GreyCurve())
    run(world, Part.ROOM)
    outcome = run(world, Part.LIGHTS, until=lambda sitting: sitting.ask is Ask.NEXT)
    before = len(world.matches)
    undone = flow.answered(outcome.sitting, Answer(choice="undo"), world.house())
    assert undone.undo and undone.sitting.ask is Ask.WHERE and undone.sitting.light == outcome.sitting.light
    assert len(world.matches) == before
    with pytest.raises(SetupRefused, match="not_an_answer"):
        flow.answered(undone.sitting, Answer(choice="brighter"), world.house())


def test_a_lamp_that_does_not_follow_is_named_until_the_person_says_how():
    world = replace(family_room(), curve=GreyCurve())
    run(world, Part.ROOM)
    outcome = run(world, Part.LIGHTS, until=lambda sitting: sitting.ask is Ask.WHERE)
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


def test_daylight_starts_at_full_white_and_keeps_a_sample():
    world = family_room()
    run(world, Part.DISPLAY)
    run(world, Part.GREYS)
    run(world, Part.ROOM)
    for lamp in world.lamps.values():
        lamp.level = 0.0
    world.sun, world.day, world.rest = (30.0, 200.0), 300.0, 0.0
    assert run(world, Part.DAYLIGHT).ended == "sample"
    assert worked(world).daylight[0].lux == pytest.approx(300, rel=.06)
    world.day = 2000.0                                               # brighter than the screen can go
    run(world, Part.DAYLIGHT)
    assert world.presses == 2 and worked(world).daylight[-1].lux == pytest.approx(900 / 1.15, rel=.02)


def test_deeper_evenings_lowers_the_displays_light_and_every_light_follows():
    world = family_room()
    for part in (Part.DISPLAY, Part.GREYS, Part.ROOM, Part.LIGHTS):
        run(world, part)
    before = {view.light: view.lux for view in worked(world).lights}

    class Turning(Person):
        def answer(self, sitting):
            if sitting.ask is Ask.LOWER:
                on = {key: self.levels[key] for key in world.lamps}
                while luminance(self.paper(sitting)) > luminance(world.on_card(1, on)):
                    world.m *= .97
                return Answer(choice="done")
            if sitting.ask is Ask.GLANCE:
                return Answer(choice="some")
            return super().answer(sitting)

    assert run(world, Part.DEEPER, Turning(world)).ended == "done"
    found = worked(world)
    assert world.m < 600 and found.display.matched_lux == pytest.approx(world.m, rel=.06)
    assert {view.light: view.lux for view in found.lights} == pytest.approx(before, rel=.02)


def test_changed_settings_looked_at_by_day_leave_one_match_for_the_evening():
    world = replace(family_room(), curve=GreyCurve())
    run(world, Part.ROOM)
    world.sun, world.m = (20.0, 180.0), 450.0
    assert run(world, Part.CHANGED).ended == "match-tonight"
    world.sun = (-20.0, 280.0)
    assert run(world, Part.CHANGED).ended == "done"
    assert world.asks[0] is Ask.HANG and worked(world).display.matched_lux == pytest.approx(450, rel=.07)


def test_every_picture_is_a_drawing_a_player_takes():
    screens = (SCREEN, Screen(1920, 1080, (0, 0, 1920, 1080), None), Screen(1080, 1920, (60, 300, 960, 1300), .5))
    for screen in screens:
        for drawing in (drawings.detail(screen), drawings.first_squares(screen), drawings.white(screen),
                        drawings.black(screen), drawings.glance(screen, CURVE), drawings.card_boxes(screen, (1, 2, 3)),
                        drawings.paper(screen, (.5, .5, .5), (1, 2, 3), 2), drawings.steady(screen, (.5,) * 3, bright=True),
                        *(drawings.near_white(screen, row) for row in range(4))):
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
    outcome = run(world, Part.ROOM, until=lambda sitting: sitting.ask is Ask.PAD)
    assert "daylight" not in {lit.light for lit in flow.lit_lights(outcome.sitting, world.house())}


def test_a_new_display_state_is_tied_by_a_room_matched_with_no_lamp_on():
    world = _true_room(rest=30.0)
    for lamp in world.lamps.values():
        lamp.level = 0.0
    assert run(world, Part.ROOM).ended == "done"
    world.m = 450.0
    assert run(world, Part.CHANGED).ended == "done"
    assert worked(world).state.tied and worked(world).display.matched_lux == pytest.approx(450, rel=.07)


def test_any_part_ties_changed_settings_first_once_it_is_dark():
    world = _true_room()
    run(world, Part.ROOM)
    world.sun, world.m = (20.0, 180.0), 450.0
    assert run(world, Part.CHANGED).ended == "match-tonight" and not worked(world).state.tied
    world.sun = (-20.0, 280.0)
    for part in (Part.ROOM, Part.LIGHTS, Part.CHECK):
        assert flow.opened(part, world.house()).sitting.part is Part.CHANGED
    run(world, Part.LIGHTS)
    assert worked(world).state.tied and flow.opened(Part.LIGHTS, world.house()).sitting.part is Part.LIGHTS


def test_settings_that_make_the_display_dim_itself_are_found_by_the_match_after_them():
    world = _true_room()
    run(world, Part.ROOM)
    world.dims = True
    assert run(world, Part.CHANGED).ended == "display-dims"
    assert not worked(world).state.holds
    assert flow.opened(Part.LIGHTS, world.house()).sitting.part is Part.CHANGED, "its menu changed again, then the match"
    world.dims = False
    assert run(world, Part.LIGHTS).ended == "done" and worked(world).state.holds


def test_a_display_that_hides_fine_patterns_is_never_asked_about_its_greys():
    world = family_room()
    assert run(world, Part.DISPLAY, Saying(world, PLAINEST=["cannot"])).ended != "greys-next"
    run(world, Part.ROOM)
    run(world, Part.CHANGED)
    assert Ask.GLANCE not in world.asks and Ask.SQUARE not in world.asks and Ask.PAD in world.asks
    assert run(world, Part.GREYS, Saying(world, PLAINEST=["cannot"])).ended == "fine-patterns"
    assert run(world, Part.GREYS).ended == "done", "found the plainest picture after all: the squares"
    assert world.asks[0] is Ask.PLAINEST and worked(world).state.greys == "matched"


def test_patches_that_still_differ_are_asked_once_more_and_then_the_part_goes_on():
    world = family_room()
    assert run(world, Part.DISPLAY, Saying(world, PLAINEST=["differ"])).ended == "fine-patterns"
    assert world.asks == [Ask.PLAINEST, Ask.PLAINEST, Ask.BLACK, Ask.OWN_LIGHT]
    assert run(world, Part.GREYS, Saying(world, PLAINEST=["differ"])).ended == "fine-patterns"
    assert run(world, Part.GREYS).ended == "done", "alike after all: the squares"


@pytest.mark.parametrize("part", [Part.DISPLAY, Part.ROOM, Part.GREYS, Part.LIGHTS, Part.PRINT, Part.WHITE, Part.CHANGED])
@pytest.mark.parametrize("ask, choice", [(ask, choice) for ask, choices in flow.CHOICES.items() for choice in choices
                                         if choice not in ("square", "place", "tick")
                                         and (ask, choice) != (Ask.SQUARE, "darker")])
def test_no_answer_given_again_and_again_leaves_a_person_where_they_are(part, ask, choice):
    """Each press changes the sitting, and the part ends whatever is said (mutation probe: let "differ"
    always ask again -> the second press changes nothing). A grey square's Darker goes on towards black,
    visibly; Gone beside it leaves it."""
    world = family_room()
    run(world, Part.ROOM)
    person, before = Saying(world, **{"SYMPTOM": ["too-dim"], ask.name: [choice]}), []

    def stands_still(sitting):
        assert sitting not in before[-1:], f"{sitting.ask} {choice} changed nothing"
        before.append(sitting)
        return False
    try:
        run(world, part, person, until=stands_still)
    except SetupRefused as refused:
        assert not before, f"{part} can't start yet, but it asked {before[-1:]}: {refused.code}"


def test_a_square_that_comes_back_twice_is_not_kept():
    world = family_room()
    assert run(world, Part.GREYS, Saying(world, COMES_BACK=["yes"])).ended == "fine-patterns"
    assert world.asks.count(Ask.COMES_BACK) == 2 and worked(world).state.greys == "untrue"
    world = family_room()
    assert run(world, Part.GREYS, Saying(world, COMES_BACK=["yes", "no"])).ended == "done"


def test_a_light_removed_from_the_house_under_a_part_is_passed_over():
    world = _true_room()
    run(world, Part.ROOM)
    outcome = run(world, Part.LIGHTS, until=lambda sitting: sitting.ask is Ask.PAD and sitting.light is not None)
    gone = outcome.sitting.light
    del world.lamps[gone], world.lamps[outcome.sitting.queue[0]]
    after = flow.answered(outcome.sitting, Answer(choice="brighter"), world.house())
    assert after.keep == () and after.sitting.light == outcome.sitting.queue[1]


def test_a_lamp_home_assistant_cannot_dim_keeps_its_one_match():
    world = _true_room()
    run(world, Part.ROOM)
    outcome = run(world, Part.LIGHTS, until=lambda sitting: sitting.low)
    before = len(world.matches)
    after = flow.answered(outcome.sitting, Answer(choice="switched"), world.house())
    assert after.sitting.ask is Ask.NEXT and after.keep == () and len(world.matches) == before


def test_lamps_on_one_switch_are_matched_once():
    world = _true_room()
    run(world, Part.ROOM)
    outcome = run(world, Part.LIGHTS, until=lambda sitting: sitting.ask is Ask.WHERE)
    also = outcome.sitting.queue[0]
    world.lamps[also].level = 1.0
    joined = flow.answered(outcome.sitting, Answer(choice="one-switch"), world.house()).sitting
    assert also in joined.joined and also not in joined.queue


def test_only_a_light_of_its_own_can_be_said_not_to_reach():
    world = _true_room()
    run(world, Part.ROOM)
    world.sun, world.day = (30.0, 200.0), 300.0
    outcome = run(world, Part.DAYLIGHT, until=lambda sitting: sitting.ask is Ask.WHERE)
    if outcome.sitting is not None:
        with pytest.raises(SetupRefused, match="not_an_answer"):
            flow.answered(outcome.sitting, Answer(choice="does-not-reach"), world.house())


def test_a_card_darker_than_the_screens_own_black_ends_the_pad():
    world = _true_room()
    outcome = run(world, Part.ROOM, until=lambda sitting: sitting.ask is Ask.PAD)
    sitting = outcome.sitting
    for _ in range(40):
        if sitting is None or sitting.ask is not Ask.PAD:
            break
        sitting = flow.answered(sitting, Answer(choice="dimmer"), world.house()).sitting
    else:
        raise AssertionError("the pad never ends")


def test_the_paper_chosen_is_kept_with_the_look_at_the_print():
    world = _true_room()
    run(world, Part.ROOM)
    run(world, Part.PRINT)
    assert world.matches[-1].seen.paper == "canvas"
