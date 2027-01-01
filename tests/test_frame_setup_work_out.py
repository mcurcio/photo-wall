"""What was seen becomes the values a Frame draws with (decision 0048 §6): a simulated room whose
lamps, display curve and card positions are known, matched perfectly, comes back as itself."""
from __future__ import annotations

import math
from uuid import uuid4

import pytest

from central.display_setup.daylight import clear_sky_lux
from central.frame_setup.curve import GreyCurve, correction_for, fitted
from central.frame_setup.daylight import daylight_now
from central.frame_setup.model import (
    ACROSS,
    CardDrive,
    CardSeen,
    Dimming,
    GreysSeen,
    Kind,
    LitLight,
    LookSeen,
    Match,
    ReachesSeen,
    StateSeen,
    TrimSeen,
    TypedSeen,
)
from central.frame_setup.pad import Closeness
from central.frame_setup.work_out import (
    MODEL_LUX,
    MODELLED,
    DaylightSeen,
    State,
    dimming_found,
    drive_of,
    light_of,
    share_at,
    software_trimmed,
    work_out,
)
from contracts.display_correction import IDENTITY_CORRECTION, tone_at
from contracts.display_curve import display_decoded
from contracts.drawing import DRIVE_MAX
from contracts.frame_lighting import AT_FULL, CloseLight, FarLight, WashLight
from contracts.light_physics import close_share, luminance
from contracts.node_picture import SoftwarePicture

M, BLACK = 900.0, 0.0008
TRUE = GreyCurve(2.35, 0.02)
PLACES = {1: (0.0, 180.0), 2: (-330.0, -150.0), 3: (330.0, -150.0)}
WARM, COOL = (1.7, .87, .25), (.95, 1.0, 1.15)
SCREEN = State(M, BLACK, TRUE, None)


class Room:
    """A house of lamps with known light on each card, and the matches a perfect eye would keep."""

    def __init__(self, curve=TRUE, m=M):
        self.at, self.state, self.rows = 0.0, 0, []
        self.screen = State(m, BLACK, curve, None)
        self.lamps: dict[str, tuple[float, tuple, tuple | None, float]] = {}   # lux at centre, colour, place, dimming
        self.rest = (0.0, 0.0, 0.0)
        self.keep(StateSeen(reason="first", matched_lux=m, black=BLACK, glass=0.0,
                            lights=(WashLight(light="room", lux=m, reference=AT_FULL),)))

    def keep(self, seen):
        self.at += 1
        self.rows.append(Match(uuid4(), self.at, self.state, seen))
        return self.rows[-1]

    def light(self, on: dict[str, float], card: int):
        total = list(self.rest)
        for lamp, level in on.items():
            lux, colour, place, dimming = self.lamps[lamp]
            share = 1.0 if place is None else close_share(place, PLACES[card], (0.0, 0.0), (1.4, 1.48))
            for channel in range(3):
                total[channel] += lux * level ** dimming * share * colour[channel]
        return tuple(total)

    def see(self, kind, on, cards=(1,), **more):
        lights = tuple(LitLight(light=lamp, level=level, colour=self.lamps[lamp][1], bulb=more.pop("bulb", lamp))
                       for lamp, level in on.items())
        drives = tuple(CardDrive(card=card, across_mm=PLACES[card][0], up_mm=PLACES[card][1], drive=tuple(
            round(value * DRIVE_MAX) for value in drive_of(self.light(on, card), self.screen, 0.0))) for card in cards)
        return self.keep(CardSeen(kind=kind, cards=drives, closeness=Closeness.CLOSE, lights=lights, **more))

    def greys(self):
        self.keep(GreysSeen(answer="matched", points=tuple((self.screen.curve.drive(light), light)
                                                           for light in (.5, .25, .0625, .015625))))

    def worked(self, **more):
        return work_out(self.rows, **{"responses": {}, "dimming": {}, "fixed": "room", "modelled": None, **more})

    def drawn(self, worked, on, card):
        """The luma the worked-out lights draw at a card."""
        total = 0.0
        for view in worked.lights:
            if view.light in on or view.light == "room":
                level = on.get(view.light, 1.0) ** worked.dimming.get(view.light, 1.0)
                total += view.lux * level * share_at(view, *PLACES[card])
        return total


def evening() -> Room:
    room = Room()
    room.lamps = {"sofa": (60.0, WARM, None, 1.0), "reading": (45.0, WARM, (500.0, 300.0, 400.0), 1.0),
                  "wall": (30.0, WARM, None, 1.8)}
    room.greys()
    return room


def test_a_light_on_a_card_and_the_drive_that_draws_it_are_each_others_inverse():
    for lux in (3.0, 40.0, 700.0):
        drive = tuple(round(v * DRIVE_MAX) for v in drive_of((lux, lux / 2, lux / 4), SCREEN, 0.015))
        assert light_of(drive, SCREEN, 0.015) == pytest.approx((lux, lux / 2, lux / 4), rel=2e-3)


def test_greys_come_back_and_correct_the_display_to_the_players_curve():
    points = [(TRUE.drive(light), light) for light in (.5, .25, .0625, .0156)]
    curve = fitted(points)
    for light in (.01, .05, .3, .7):
        assert curve.light(TRUE.drive(light)) == pytest.approx(light, rel=.01)
    correction = correction_for(curve)
    for signal in (.2, .5, .9):
        assert TRUE.light(tone_at(correction.tone[0], signal)) == pytest.approx(display_decoded(signal), rel=.02)
    assert correction_for(GreyCurve()) == IDENTITY_CORRECTION
    assert correction_for(GreyCurve(2.21)) == IDENTITY_CORRECTION          # a good display needs nothing


def test_nothing_is_worked_out_before_a_display_state_opened():
    assert work_out([], responses={}, dimming={}, fixed=None, modelled=None) is None


def test_the_room_match_sizes_every_light_that_was_on_and_retires_the_placeholder():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0, "wall": .5})
    worked = room.worked()
    assert room.drawn(worked, {"sofa": 1.0, "wall": .5}, 1) == pytest.approx(luminance(room.light({"sofa": 1.0, "wall": .5}, 1)), rel=.01)
    assert {view.light for view in worked.lights} == {"sofa", "wall"}      # not "room": it drew at the matched light
    assert all(standing.matched_at is None for standing in worked.standing.values())
    assert worked.display.matched_lux == M                                 # its own input, never moved


def test_lights_matched_alone_add_up_and_the_check_says_so():
    room = evening()
    room.rest = (2.0, 2.0, 2.0)
    room.see(Kind.ROOM, {"sofa": 1.0, "reading": 1.0, "wall": .3})
    room.see(Kind.REST, {})
    room.see(Kind.LIGHT, {"sofa": 1.0}, (1, 2, 3), light="sofa", direction=ACROSS)
    room.see(Kind.LIGHT, {"reading": 1.0}, (1, 2, 3), light="reading", direction=60)
    room.see(Kind.LIGHT, {"wall": 1.0}, (1, 2, 3), light="wall", direction=0)
    room.see(Kind.LIGHT, {"wall": .25}, light="wall", low=True)
    room.see(Kind.TOGETHER, {"sofa": 1.0, "reading": 1.0, "wall": 1.0})
    worked = room.worked()
    assert worked.dimming["wall"] == pytest.approx(1.8, abs=.02)
    assert not worked.together.failed and abs(worked.together.off) < .02
    assert not worked.room.failed and abs(worked.room.off) < .02           # at a level nobody matched it at
    assert worked.rest == pytest.approx(2.0, rel=.02)
    for on in ({"sofa": 1.0}, {"wall": .4}, {"reading": 1.0, "wall": .6}):
        for card in (1, 2, 3):
            assert room.drawn(worked, on, card) == pytest.approx(luminance(room.light(on, card)), rel=.10), (on, card)
    kinds = {view.light: type(view) for view in worked.lights}
    assert kinds["sofa"] is WashLight and kinds["wall"] is FarLight and kinds["reading"] is CloseLight
    assert worked.standing["wall"].low and not worked.standing["sofa"].low


def test_the_lights_not_yet_matched_are_what_the_room_match_leaves_over():
    room = evening()
    on = {"sofa": 1.0, "reading": 1.0, "wall": 1.0}
    room.see(Kind.ROOM, on)
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    worked = room.worked()
    assert room.drawn(worked, on, 1) == pytest.approx(luminance(room.light(on, 1)), rel=.02)
    assert worked.standing["sofa"].matched_at and worked.standing["reading"].matched_at is None
    assert worked.room is None                                             # nothing to check against yet


def test_a_matched_light_brighter_than_the_whole_room_was_is_a_failed_check():
    room = evening()
    room.see(Kind.ROOM, {"sofa": .5, "wall": .1})
    room.lamps["sofa"] = (150.0, WARM, None, 1.0)
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    worked = room.worked()
    assert worked.room.failed


def test_greys_redone_later_rework_every_light_and_ask_for_no_match_again():
    """The one reason to keep the drive: an evening matched on a wrong curve is right once the greys
    are. Mutation probe: keep a strength per light -> the sum stays off."""
    room = Room(curve=GreyCurve(2.7))
    room.lamps = evening().lamps
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    room.see(Kind.LIGHT, {"wall": 1.0}, light="wall", direction=ACROSS)
    room.see(Kind.TOGETHER, {"sofa": 1.0, "wall": 1.0})
    wrong = room.worked()
    room.greys()
    right = room.worked()
    assert abs(right.together.off) < .01 and wrong.together.failed
    assert next(v.lux for v in right.lights if v.light == "sofa") == pytest.approx(60, rel=.02)


def test_a_display_that_hides_fine_patterns_gets_its_curve_from_lights_that_must_add_up():
    room = Room(curve=GreyCurve(2.6))
    room.lamps = evening().lamps
    room.keep(GreysSeen(answer="untrue"))
    for lamp in room.lamps:
        room.see(Kind.LIGHT, {lamp: 1.0}, light=lamp, direction=ACROSS)
    room.see(Kind.TOGETHER, dict.fromkeys(room.lamps, 1.0))
    worked = room.worked()
    assert worked.state.curve.power == pytest.approx(2.6, abs=.06) and worked.state.unchecked
    room.see(Kind.TOGETHER, dict.fromkeys(room.lamps, 1.0))
    assert not room.worked().state.unchecked


def test_a_display_that_changes_its_own_light_keeps_its_matches_and_says_so():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0})
    room.keep(LookSeen(kind=Kind.STEADY, answer="no"))
    worked = room.worked()
    assert {view.light for view in worked.lights} == {"sofa"} and worked.state.drifts
    room.keep(LookSeen(kind=Kind.STEADY, answer="unsure"))
    assert room.worked().state.drifts, "nothing follows from a look that could not be told"
    room.keep(LookSeen(kind=Kind.STEADY, answer="yes"))
    assert not room.worked().state.drifts


def test_photo_walls_own_settings_move_by_what_a_trim_changed():
    typed = SoftwarePicture(contrast_percent=50, colour_temperature_kelvin=6000, gamma_tenths=23)
    once = software_trimmed(typed, None, TrimSeen(warmer=1, shadows=2))
    assert (once.colour_temperature_kelvin, once.gamma_tenths) == (5800, 21)
    assert software_trimmed(once, TrimSeen(warmer=1, shadows=2), TrimSeen()) == typed
    assert software_trimmed(typed, None, None) == typed


def test_one_match_after_the_displays_settings_changed_moves_every_light_with_it():
    room = evening()
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    room.see(Kind.LIGHT, {"wall": 1.0}, light="wall", direction=ACROSS)
    before = room.worked()
    room.state, room.screen = 1, State(M / 3, BLACK, TRUE, None)
    room.keep(StateSeen(reason="light"))
    assert room.worked().display.matched_lux == M                          # not known yet
    room.see(Kind.ANCHOR, {"sofa": 1.0})
    after = room.worked()
    assert after.display.matched_lux == pytest.approx(M / 3, rel=.01)
    assert [v.lux for v in after.lights] == pytest.approx([v.lux for v in before.lights], rel=.01)


def test_a_colour_shift_is_the_lights_own_then_its_bulbs_then_the_frames():
    room = evening()
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS, bulb="hue")
    seen = room.rows[-1].seen
    card = seen.cards[0]
    red, green, blue = light_of(card.drive, SCREEN, 0.0)
    shifted = tuple(round(v * DRIVE_MAX) for v in drive_of((red * .9, green, blue * 1.2), SCREEN, 0.0))
    room.rows[-1] = Match(uuid4(), room.at, 0, seen.model_copy(update={
        "coloured": True, "cards": (card.model_copy(update={"drive": shifted}),)}))
    room.see(Kind.LIGHT, {"reading": 1.0}, light="reading", direction=60, bulb="hue")
    room.see(Kind.LIGHT, {"wall": 1.0}, light="wall", direction=0, bulb="other")
    tints = {view.light: view.tint for view in room.worked().lights}
    assert tints["sofa"].blue / tints["sofa"].red == pytest.approx(1.2 / .9, rel=.02)
    assert tints["reading"] == tints["wall"] == tints["sofa"]


def test_a_number_typed_by_hand_wins_until_a_newer_match():
    room = evening()
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    hand = WashLight(light="sofa", lux=12, reference=AT_FULL)
    room.keep(TypedSeen(lights=(hand,), changed_lights=("sofa",), matched_lux=500.0))
    typed = room.worked()
    assert next(v for v in typed.lights if v.light == "sofa") == hand
    assert typed.display.matched_lux == 500 and typed.standing["sofa"].matched_at is None
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    assert next(v for v in room.worked().lights if v.light == "sofa").lux == pytest.approx(60, rel=.02)


def test_a_light_said_not_to_reach_the_frame_leaves_it_until_it_is_matched():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0, "wall": 1.0})
    room.keep(ReachesSeen(reach=("sofa",), not_reach=("wall",)))
    assert "wall" not in {view.light for view in room.worked().lights}
    room.see(Kind.LIGHT, {"wall": 1.0}, light="wall", direction=0)
    assert "wall" in {view.light for view in room.worked().lights}


def test_daylight_is_what_the_card_shows_less_the_lamps_and_its_fall_comes_from_three_cards():
    room = evening()
    room.see(Kind.LIGHT, {"sofa": 1.0}, light="sofa", direction=ACROSS)
    room.lamps["daylight"] = (300.0, COOL, (-900.0, 200.0, 700.0), 1.0)
    on = {"sofa": 1.0, "daylight": 1.0}
    match = room.see(Kind.DAYLIGHT, on, (1, 2, 3), light="daylight", direction=280, sun=(35.0, 180.0))
    room.rows[-1] = Match(match.match_id, match.at, 0, match.seen.model_copy(update={"lights": tuple(
        lit.model_copy(update={"measured": True, "bulb": MODELLED}) if lit.light == "daylight" else lit
        for lit in match.seen.lights)}))
    worked = room.worked(modelled="daylight")
    assert worked.daylight[0].lux == pytest.approx(luminance(room.light({"daylight": 1.0}, 1)), rel=.03)
    view = next(v for v in worked.lights if v.light == "daylight")
    assert isinstance(view, CloseLight) and view.across_mm < 0 and view.reference.lux == MODEL_LUX
    assert share_at(view, *PLACES[1]) * view.lux == pytest.approx(MODEL_LUX, rel=.02)


def test_the_glass_is_taken_off_once_a_lamp_is_seen_in_it():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0})
    room.keep(LookSeen(kind=Kind.GLASS, answer="yes"))
    assert room.worked().display.glass == .015
    assert math.isclose(room.worked().lights[0].lux, 60 / (1 - .015 / .9), rel_tol=.02)


def test_a_bulbs_dimming_comes_from_the_newest_frame_that_found_it():
    room = evening()
    room.see(Kind.LIGHT, {"wall": 1.0}, light="wall", direction=ACROSS)
    room.see(Kind.LIGHT, {"wall": .25}, light="wall", low=True)
    found = dimming_found(room.rows, {})["wall"]
    assert found.power == pytest.approx(1.8, abs=.02)
    newer, older = Dimming(1.3, found.at + 1), Dimming(1.3, found.at - 1)
    assert room.worked(dimming={"wall": newer}).dimming["wall"] == 1.3
    assert room.worked(dimming={"wall": older, "sofa": newer}).dimming == {"wall": found.power, "sofa": 1.3}


def test_the_last_word_on_whether_a_light_reaches_counts():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0, "wall": 1.0})
    room.keep(ReachesSeen(reach=("sofa",), not_reach=("wall",)))
    room.keep(ReachesSeen(reach=("sofa", "wall"), not_reach=()))
    assert {view.light for view in room.worked().lights} == {"sofa", "wall"}


def test_a_frame_keeps_the_sixteen_brightest_of_more_lights():
    room = Room()
    room.lamps = {f"lamp-{at:02d}": (10.0 + at, WARM, None, 1.0) for at in range(18)}
    for lamp in room.lamps:
        room.see(Kind.LIGHT, {lamp: 1.0}, light=lamp, direction=ACROSS)
    assert [view.light for view in room.worked().lights] == ["room", *sorted(room.lamps)[3:]]


def test_the_newest_word_on_the_glass_counts():
    room = evening()
    room.see(Kind.ROOM, {"sofa": 1.0})
    room.keep(TypedSeen(glass=.002))
    room.keep(LookSeen(kind=Kind.GLASS, answer="yes"))
    assert room.worked().display.glass == .015
    room.keep(LookSeen(kind=Kind.GLASS, answer="unsure"))
    assert room.worked().display.glass == .015
    room.keep(LookSeen(kind=Kind.GLASS, answer="no"))
    assert room.worked().display.glass == 0
    room.keep(TypedSeen(glass=.001))
    assert room.worked().display.glass == .001


def test_a_low_suns_match_is_not_carried_to_noon_in_full():
    def sun(at: float) -> tuple[float, float]:
        return (2.0 + at / 200, 120.0)
    low = DaylightSeen(at=0.0, lux=100.0, sun=(2.0, 120.0))
    noon = daylight_now([low], (), sun, 9600.0)
    assert 100 < noon <= 100 * clear_sky_lux(50.0) / clear_sky_lux(10.0) * 1.001
    assert daylight_now([DaylightSeen(at=0.0, lux=100.0, sun=None)], (), sun, 9600.0) == daylight_now((), (), sun, 9600.0)


def test_a_number_typed_after_a_trim_ends_that_step_alone():
    room = evening()
    bare = room.worked().display.matched_lux
    room.keep(TrimSeen(brighter=2, warmer=1, shadows=-1))
    assert room.worked().display.matched_lux < bare
    room.keep(TypedSeen(matched_lux=500.0))
    assert room.worked().trim == TrimSeen(warmer=1, shadows=-1) and room.worked().display.matched_lux == 500.0
    room.keep(TypedSeen(kelvin=True))
    assert room.worked().trim == TrimSeen(shadows=-1)
    room.keep(TypedSeen(gamma=True))
    assert room.worked().trim == TrimSeen()
