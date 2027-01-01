"""The sitting: one part of a Frame's setup under way (decision 0048 §5). Pure.

`opened(part, house)` and `answered(sitting, answer, house)` say what is asked next, what the Frame
shows, which lamps are asked for, and what to keep. Nothing here knows how: the store keeps the
matches, the console words the asks, the lamps are Home Assistant's.

A step ends in one of four ways: another ask, a match kept, `ended` (the part is done: a word says how)
or `stopped` (a check failed; the word names it). A match is kept the moment it is made, so stopping
anywhere loses nothing.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Final, Literal
from uuid import UUID

from central.frame_setup import drawings
from central.frame_setup.curve import STARTING
from central.frame_setup.model import (
    ACROSS,
    BlackSeen,
    CardDrive,
    CardSeen,
    GreysSeen,
    House,
    HouseLight,
    Kind,
    LitLight,
    LookSeen,
    Match,
    ReachesSeen,
    Seen,
    StateSeen,
    WhiteSeen,
    reach_said,
)
from central.frame_setup.pad import Closeness, Pad, gone, opened_grey, pressed
from central.frame_setup.pad import opened as pad_opened
from central.frame_setup.work_out import (
    MODELLED,
    State,
    Worked,
    drive_of,
    light_at_card,
    light_of,
    work_out,
)
from contracts.drawing import CODE_MAX, DRIVE_MAX, Drawing
from contracts.light_physics import LUMA, Linear, luminance
from contracts.models import Model
from contracts.room_light import RoomLightId

DARK_SUN: Final = -4.0                  # the sun this far under the horizon no longer lights the picture
FULL_RANGE_FIRST: Final = 10            # Full, and the first square seen is at most this code: the range is right
LOW_LEVEL: Final = 0.25                 # a dimmer's lowest evening level, unless it was found on lower than LOW_FOUND
LOW_FOUND: Final = 0.40
COLOUR_STEP: Final = 0.10               # a colour answer's first step, a channel's share; it halves on each turn
COLOUR_LAST: Final = 0.02
COLOUR_ASKS: Final = 10
CROSS_LIMIT: Final = 0.10               # one grey made two ways may differ by this much light
SHORT_START: Final = 0.85               # a short match starts this close
DAYLIGHT_START: Final = 1.0             # daylight starts at full white: brighter than that can't be drawn
TOGETHER_AT: Final = 3                  # the first check comes after this many matched lights
DEEPER_ROOM: Final = 2.5                # the display's own light keeps this much over tonight's
DEEPER_SHARE: Final = 1 / 3             # and falls to no less than this share of full
STEADY_SECONDS: Final = 8.0             # how long the patch's surround stays dark, then bright
MANY_CARDS: Final = (1, 2, 3)
STILL_DIFFER: Final = "still-differ"    # the hint of the plainest picture asked again
NOT_PLAINEST: Final = ("cannot", "differ")      # its answers that leave the display untrue


class Part(StrEnum):
    DISPLAY = "display"
    ROOM = "room"
    GREYS = "greys"
    LIGHTS = "lights"
    PRINT = "print"
    WHITE = "white"
    DAYLIGHT = "daylight"
    DEEPER = "deeper"
    CHECK = "check"
    CHANGED = "changed"


class Ask(StrEnum):
    PLAINEST = "plainest"
    BLACK = "black"
    OWN_LIGHT = "own-light"
    GLANCE = "glance"
    SQUARE = "square"                   # Lighter · Darker · Gone
    COMES_BACK = "comes-back"
    REACHES = "reaches"
    HANG = "hang"
    PAD = "pad"                         # Brighter · Dimmer
    COLOUR = "colour"
    STEADY = "steady"
    ALL_OFF = "all-off"
    WHERE = "where"
    COMPARE = "compare"                 # Same · The card is brighter · The screen is brighter
    NEXT = "next"
    PAPER = "paper"
    PRINT = "print"
    SYMPTOM = "symptom"
    WHITE = "white"
    LOWER = "lower"                     # the display's own light, down until paper meets card


class Answer(Model):
    """`choice`: the button pressed, a word of the ask's (`CHOICES`), `again`, `undo`, `skip`,
    `switched` or `one-switch`. `square`: a square's code (None: none of them). `lights`: those ticked."""
    choice: str
    square: int | None = None
    lights: tuple[RoomLightId, ...] = ()
    direction: int | None = None


CHOICES: Final[dict[Ask, tuple[str, ...]]] = {
    Ask.PLAINEST: ("alike", "differ", "cannot"),
    Ask.BLACK: ("square", "none"),
    Ask.OWN_LIGHT: ("followed", "drifted", "cannot"),
    Ask.GLANCE: ("none", "some"),
    Ask.SQUARE: ("lighter", "darker", "gone"),
    Ask.COMES_BACK: ("no", "yes"),
    Ask.REACHES: ("tick",),
    Ask.HANG: ("yes", "mat"),
    Ask.PAD: ("brighter", "dimmer"),
    Ask.COLOUR: ("orange", "blue", "green", "pink", "same"),
    Ask.STEADY: ("yes", "no"),
    Ask.ALL_OFF: ("yes", "no"),
    Ask.WHERE: ("place", "across", "does-not-reach"),
    Ask.COMPARE: ("same", "card", "screen"),
    Ask.NEXT: ("next",),
    Ask.PAPER: ("matte", "canvas", "glossy"),
    Ask.PRINT: ("right", "off"),
    Ask.SYMPTOM: ("blacks-glow", "too-bright", "too-dim", "wrong-colour"),
    Ask.WHITE: ("square", "none"),
    Ask.LOWER: ("done", "cannot"),
}


class Sitting(Model):
    """The part, what is asked now, and what the match being made holds so far. `lamps`: the levels
    asked of the lamps by light (None: they are left as they are). `queue`: the lights still to match."""
    part: Part
    ask: Ask
    kind: Kind | None = None            # the card match being made
    light: RoomLightId | None = None
    low: bool = False
    card: int = 1
    hung: tuple[int, ...] = (1,)
    pad: Pad | None = None
    colour: Linear = (1.0, 1.0, 1.0)    # the paper's, at luminance 1
    colour_step: float = COLOUR_STEP
    colour_last: str | None = None
    colour_asks: int = 0
    draft: tuple[CardDrive, ...] = ()
    closeness: Closeness | None = None
    direction: int | None = None
    lamps: dict[RoomLightId, float] | None = None
    began: dict[RoomLightId, float] = {}       # each lamp's level when the sitting began (0: off)
    queue: tuple[RoomLightId, ...] = ()
    switched: tuple[RoomLightId, ...] = ()      # lamps the person switched, whatever Home Assistant says
    joined: tuple[RoomLightId, ...] = ()        # lamps on one switch with `light`
    row: int = 0                        # the square, or the row of near-white squares
    greys: tuple[tuple[float, float], ...] = ()     # each square's drive and light
    seen_codes: tuple[int | None, ...] = ()
    tried: tuple[tuple[str, int | None], ...] = ()  # signal ranges and the first square seen in each
    hint: str | None = None             # why the ask is put again
    bright: bool = False                # the steady patch's surround
    phase_at: float = 0.0
    checked: bool = False               # the first together check is behind us
    returned: bool = False              # a square came back once: the greys were asked again
    paper: Literal["matte", "canvas", "glossy"] | None = None
    drifted: bool = False               # the display's own light drifted once: the plainest picture was asked again


@dataclass(frozen=True)
class Outcome:
    """What an answer leads to. `sitting` None: over, `ended` saying how. `keep`: matches to append, in
    order. `undo`: withdraw the newest match this sitting kept. Effects on settings are few and named:
    `neutral` (Photo Wall's contrast, gamma and colour temperature), `signal_range`, `paper`."""
    sitting: Sitting | None
    keep: tuple[Seen, ...] = ()
    undo: bool = False
    ended: str | None = None
    neutral: bool = False
    signal_range: str | None = None
    paper: Literal["matte", "canvas", "glossy"] | None = None


class SetupRefused(Exception):
    """An opening or answer refused. code: too_light, no_sun, no_daylight, room_first, display_dims,
    nothing_matched, not_an_answer."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _Facts:
    """What the standing matches say, worked out once a step."""
    house: House
    worked: Worked | None
    has: Callable[[Kind], bool] = field(repr=False)

    @property
    def state(self) -> State:
        if self.worked is not None:
            return self.worked.state
        return State(self.house.display.matched_lux, self.house.display.black, STARTING, True, None)

    @property
    def tied(self) -> bool:
        """The display's state is the first, or a match ties it to the one before: else its light is a guess."""
        return self.worked is None or self.worked.state.tied

    @property
    def untrue(self) -> bool:
        """The display does not show the fine picture truly, by the last word on it: the plainest picture
        could not be found or its patches still differed, or a grey made two ways differed."""
        said = False
        for match in self.house.matches:
            if isinstance(match.seen, LookSeen) and match.kind is Kind.PLAINEST:
                said = match.seen.answer in NOT_PLAINEST
            elif isinstance(match.seen, GreysSeen):
                said = match.seen.answer == "untrue"
        return said

    @property
    def glass(self) -> float:
        return self.house.display.glass if self.worked is None else self.worked.display.glass

    @property
    def matched(self) -> tuple[RoomLightId, ...]:
        return () if self.worked is None else tuple(
            light for light, stands in self.worked.standing.items() if stands.matched_at is not None)


def facts(house: House) -> _Facts:
    worked = work_out(house.matches, responses=house.responses, dimming=house.dimming, fixed=fixed_light(house), modelled=modelled_light(house))
    current = max((match.display_state for match in house.matches), default=0)
    here = {match.kind for match in house.matches if match.display_state == current}
    return _Facts(house, worked, here.__contains__)


def fixed_light(house: House) -> RoomLightId | None:
    """The house's light nobody reports (the first)."""
    return next((light.light for light in house.lights.values() if light.fixed), None)


def modelled_light(house: House) -> RoomLightId | None:
    """The daylight no Sensor measures, unless the Frame already sees a measured one."""
    seen = {view.light for view in house.lighting.lights}
    if any(light.measured and light.bulb != MODELLED and light.light in seen for light in house.lights.values()):
        return None
    return next((light.light for light in house.lights.values() if light.bulb == MODELLED), None)


def is_dark(house: House) -> bool:
    """Dark enough for lamps alone; a house with no place set is taken at the person's word."""
    return house.sun is None or house.sun[0] <= DARK_SUN


# ---- Opening a part ----

def opened(part: Part, house: House, *, began: Mapping[RoomLightId, float] | None = None) -> Outcome:
    """The part's first ask. SetupRefused where it can't start. `began`: the lamps' levels before the part
    this one takes over from, whose steps they still stand at."""
    known = facts(house)
    lamps = {light.light: (light.level or 0.0) if light.on else 0.0 for light in house.lights.values() if light.lamp}
    start = Sitting(part=part, ask=Ask.HANG, began=lamps if began is None else dict(began))
    first = () if known.worked is not None else (_first_state(house),)
    if part in (Part.ROOM, Part.LIGHTS, Part.DEEPER) and not is_dark(house):
        raise SetupRefused("too_light")
    if part is Part.DISPLAY and not _has_cards(house):
        return Outcome(start.model_copy(update={"ask": Ask.PLAINEST}), keep=first, neutral=True)
    if part in (Part.CHANGED, Part.ROOM, Part.LIGHTS, Part.DEEPER, Part.CHECK) and _can_tie(known) and is_dark(house):
        return Outcome(start.model_copy(update={"part": Part.CHANGED}))     # looked at by day: the match is left
    if part in (Part.DISPLAY, Part.CHANGED):
        # Settings touched after a match: a new state, tied to the old one by a match at the end.
        opens = (*first, *((StateSeen(reason="changed"),) if _has_cards(house) else ()))
        return Outcome(start.model_copy(update={"part": Part.CHANGED if part is Part.CHANGED else Part.DISPLAY,
                                                "ask": Ask.PLAINEST if part is Part.DISPLAY else Ask.BLACK}),
                       keep=opens, neutral=part is Part.DISPLAY)
    if part is Part.ROOM:
        return Outcome(start.model_copy(update={"ask": Ask.REACHES}), keep=first)
    if part is Part.GREYS and known.untrue:
        return Outcome(start.model_copy(update={"ask": Ask.PLAINEST}), keep=first)      # it must show them first
    if part is Part.GREYS:
        return Outcome(_square(start, 0, known), keep=first)
    if part is Part.LIGHTS:
        if known.worked is None or not _has_cards(house):
            raise SetupRefused("room_first")
        if not known.state.holds:
            raise SetupRefused("display_dims")
        queue = _unmatched(house, known)
        return Outcome(start.model_copy(update={"hung": MANY_CARDS, "queue": queue}), keep=first)
    if part is Part.PRINT:
        return Outcome(start.model_copy(update={"ask": Ask.PAPER}), keep=first)
    if part is Part.WHITE:
        return Outcome(start.model_copy(update={"ask": Ask.WHITE}), keep=first)
    if part is Part.DAYLIGHT:
        if house.sun is not None and house.sun[0] <= 0:
            raise SetupRefused("no_sun")
        if not known.state.holds:
            raise SetupRefused("display_dims")
        if modelled_light(house) is None and not any(light.measured for light in house.lights.values()):
            raise SetupRefused("no_daylight")
        new = known.worked is None or not known.worked.daylight
        return Outcome(start.model_copy(update={"hung": MANY_CARDS if new else (1,)}), keep=first)
    if part is Part.DEEPER:
        if not known.state.holds:
            raise SetupRefused("display_dims")
        if not known.matched and (known.worked is None or known.worked.room_at is None):
            raise SetupRefused("nothing_matched")
        return Outcome(start, keep=first)
    if known.worked is None or not _has_cards(house):
        raise SetupRefused("nothing_matched")
    if not known.state.holds:
        raise SetupRefused("display_dims")
    return Outcome(start)


def _first_state(house: House) -> StateSeen:
    tone, matrix = (None, None) if house.correction is None else house.correction
    return StateSeen(reason="first", matched_lux=house.display.matched_lux, black=house.display.black,
                     glass=house.display.glass, tone=tone, matrix=matrix, lights=house.lighting.lights)


def _has_cards(house: House) -> bool:
    return any(isinstance(match.seen, CardSeen) and match.seen.cards for match in house.matches)


def _can_tie(known: _Facts) -> bool:
    """The display's settings changed, no match ties the new state to the old one yet, and light known
    from before can."""
    return not known.tied and known.worked is not None and (known.worked.room_at is not None or bool(known.matched))


def _reaching(house: House) -> list[HouseLight]:
    """The lights that may reach this Frame: every one not said not to."""
    said = reach_said(house.matches)
    return [light for light in house.lights.values()
            if not light.fixed and not light.measured and said.get(light.light, (True, 0.0))[0]]


def _unmatched(house: House, known: _Facts) -> tuple[RoomLightId, ...]:
    """The lights to match, those on now first, brightest first; every one again when all are matched."""
    lights = sorted(_reaching(house), key=lambda light: (not light.on, -(light.level or 0.0)))
    left = tuple(light.light for light in lights if light.light not in known.matched)
    return left or tuple(light.light for light in lights)


# ---- Answering ----

def answered(sitting: Sitting, answer: Answer, house: House) -> Outcome:
    """What `answer` to the sitting's ask leads to; SetupRefused("not_an_answer") for another ask's."""
    if sitting.kind is Kind.LIGHT and sitting.light not in house.lights:
        return _next_light(sitting, facts(house))               # removed from the house meanwhile
    if answer.choice == "undo":
        return _undone(sitting, house)
    if answer.choice == "again":
        return Outcome(_restarted(sitting, facts(house)))
    if answer.choice == "switched" and sitting.low:             # Home Assistant can't dim it: one level is all
        return Outcome(sitting.model_copy(update={"ask": Ask.NEXT, "pad": None, "low": False}))
    if answer.choice == "switched":
        waiting = tuple(light.light for light in not_following(sitting, house))
        return Outcome(sitting.model_copy(update={"switched": (*sitting.switched, *waiting)}))
    if answer.choice == "one-switch" and sitting.light is not None:
        waiting = tuple(light.light for light in not_following(sitting, house) if light.light != sitting.light)
        return Outcome(sitting.model_copy(update={"joined": (*sitting.joined, *waiting),
                                                  "switched": (*sitting.switched, *waiting),
                                                  "queue": tuple(light for light in sitting.queue if light not in waiting)}))
    if answer.choice == "skip" and sitting.part is Part.LIGHTS and sitting.kind is not Kind.ROOM:
        return _next_light(sitting, facts(house))
    if answer.choice not in CHOICES[sitting.ask]:
        raise SetupRefused("not_an_answer")
    return _STEPS[sitting.ask](sitting, answer, facts(house))


def not_following(sitting: Sitting, house: House) -> tuple[HouseLight, ...]:
    """The asked lamps Home Assistant does not state at their asked level, and the lights it can't set
    that should be off or on: those the person has not said they switched."""
    if sitting.lamps is None:
        return ()
    waiting = []
    for light, level in sitting.lamps.items():
        lamp = house.lights.get(light)
        if lamp is None or light in sitting.switched:
            continue
        if not lamp.lamp:
            waiting.append(lamp)
        elif lamp.on != (level > 0) or (level > 0 and lamp.dimmable and abs((lamp.level or 0.0) - level) > .03):
            waiting.append(lamp)
    return tuple(waiting)


def _plainest(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    """Patches that differ are looked at once more, after advice on what else to switch off; twice, the
    display does not show them truly and the part goes on without them."""
    if answer.choice == "differ" and sitting.hint != STILL_DIFFER:
        return Outcome(sitting.model_copy(update={"hint": STILL_DIFFER}))
    seen = LookSeen(kind=Kind.PLAINEST, answer=answer.choice)
    if sitting.part is Part.GREYS:
        if answer.choice in NOT_PLAINEST:
            return Outcome(None, keep=(seen,), ended="fine-patterns")
        return Outcome(_square(sitting, 0, known), keep=(seen,))
    return Outcome(sitting.model_copy(update={"ask": Ask.BLACK, "hint": None}), keep=(seen,), signal_range="full")


def _black(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    first = answer.square if answer.choice == "square" else None
    if answer.choice == "square" and first not in drawings.BLACK_CODES:
        raise SetupRefused("not_an_answer")
    current = known.house.signal_range
    tried = (*sitting.tried, (current, first))
    following = {"ask": Ask.OWN_LIGHT if sitting.part is Part.DISPLAY else Ask.GLANCE, "hint": None, "tried": ()}

    def kept(code: int | None, signal_range: str) -> Outcome:
        seen, changed = BlackSeen(first=code, signal_range=signal_range), None if signal_range == current else signal_range
        if sitting.part is not Part.DISPLAY and known.untrue:       # no fine picture to judge the greys by
            return replace(_after_greys(sitting, (seen,), known), signal_range=changed)
        return Outcome(sitting.model_copy(update=following), keep=(seen,), signal_range=changed)

    if first is not None and first <= FULL_RANGE_FIRST:
        return kept(first, current)
    if len(tried) < 2:
        other = "limited" if current != "limited" else "full"
        return Outcome(sitting.model_copy(update={"tried": tried, "hint": "range-changed"}), signal_range=other)
    signal_range, code = min(tried, key=lambda one: 999 if one[1] is None else one[1])
    return kept(code, signal_range)


def _own_light(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    seen = LookSeen(kind=Kind.OWN_LIGHT, answer=answer.choice)
    if answer.choice == "drifted" and not sitting.drifted:
        return Outcome(sitting.model_copy(update={"ask": Ask.PLAINEST, "hint": "drifted", "drifted": True}))
    if known.untrue:
        return _after_greys(sitting, (seen, GreysSeen(answer="untrue")), known)
    return Outcome(sitting.model_copy(update={"ask": Ask.GLANCE, "hint": None}), keep=(seen,))


def _glance(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    seen = GreysSeen(answer="none" if answer.choice == "none" else "some")
    if seen.answer == "some" and sitting.part in (Part.CHANGED, Part.DEEPER):
        return Outcome(_square(sitting, 0, known), keep=(seen,))
    return _after_greys(sitting, (seen,), known)


def _after_greys(sitting: Sitting, keep: tuple[Seen, ...], known: _Facts) -> Outcome:
    """The greys are settled: a changed display ties itself to its old state, every other part ends."""
    if sitting.part in (Part.DISPLAY, Part.CHANGED) and _can_tie(known):
        if not is_dark(known.house):
            return Outcome(None, keep=keep, ended="match-tonight")
        return Outcome(_hang(sitting, (1,)), keep=keep)
    last = keep[-1] if keep else None
    return Outcome(None, keep=keep, ended="greys-next" if isinstance(last, GreysSeen) and last.answer == "some"
                   else "fine-patterns" if isinstance(last, GreysSeen) and last.answer == "untrue" else "done")


# -- the grey squares --

CROSS_AFTER: Final = 1                  # the cross-check follows square 2, whose light it makes another way
CROSS_ROW: Final = len(drawings.SQUARES)


def _pattern(sitting: Sitting) -> tuple[drawings.Fill, int, float]:
    """The square's pattern, its lit pixels' code, and the light it gives."""
    fill, of, share = drawings.CROSS if sitting.row == CROSS_ROW else drawings.SQUARES[sitting.row]
    if of is None:
        return fill, CODE_MAX, share
    drive, light = sitting.greys[of]
    code = max(1, round(drive * CODE_MAX))
    return fill, code, share * light * (code / CODE_MAX / drive) ** STARTING.power


def _square(sitting: Sitting, row: int, known: _Facts) -> Sitting:
    sitting = sitting.model_copy(update={"ask": Ask.SQUARE, "row": row, "greys": sitting.greys if row else (), "hint": None})
    return sitting.model_copy(update={"pad": opened_grey(_pattern(sitting)[2])})


def _squares(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    assert sitting.pad is not None
    pad = gone(sitting.pad) if answer.choice == "gone" else pressed(sitting.pad, brighter=answer.choice == "lighter")
    if pad.kept is None:
        return Outcome(sitting.model_copy(update={"pad": pad}))
    found = STARTING.drive(pad.kept)
    if sitting.row == CROSS_ROW:
        two = sitting.greys[CROSS_AFTER]
        light_here, light_there = STARTING.light(found) / drawings.CROSS[2], STARTING.light(two[0]) / two[1]
        if abs(light_here / light_there - 1) > CROSS_LIMIT:
            return _after_greys(sitting, (GreysSeen(answer="untrue"),), known)
        return Outcome(_square(sitting, CROSS_AFTER + 1, known))
    sitting = sitting.model_copy(update={"greys": (*sitting.greys, (found, _pattern(sitting)[2]))})
    if sitting.row == CROSS_AFTER:
        return Outcome(_square(sitting, CROSS_ROW, known))
    if sitting.row + 1 < len(drawings.SQUARES):
        return Outcome(_square(sitting, sitting.row + 1, known))
    return Outcome(sitting.model_copy(update={"ask": Ask.COMES_BACK, "pad": None}),
                   keep=(GreysSeen(answer="matched", points=sitting.greys),))


def _comes_back(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    """A square that comes back is asked once more; twice, the display does not hold still for it."""
    if answer.choice == "yes" and not sitting.returned:
        return Outcome(_square(sitting, 0, known).model_copy(update={"hint": "came-back", "returned": True}), undo=True)
    if answer.choice == "yes":
        return replace(_after_greys(sitting, (GreysSeen(answer="untrue"),), known), undo=True)
    return _after_greys(sitting, (), known)


# -- cards --

def _reaches(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    """Ticked lights reach; an unticked one that is on does not. A light that is off was not judged."""
    ticked = tuple(light for light in answer.lights if light in known.house.lights)
    here = [light for light in known.house.lights.values() if not light.fixed and not light.measured]
    not_reach = tuple(light.light for light in here if light.on and light.light not in ticked)
    return Outcome(_hang(sitting, (1,)), keep=(ReachesSeen(reach=ticked, not_reach=not_reach),))


def _hang(sitting: Sitting, hung: tuple[int, ...]) -> Sitting:
    return sitting.model_copy(update={"ask": Ask.HANG, "hung": hung, "hint": None, "pad": None, "draft": ()})


def _hung(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    """The cards hang (on the mat, when it hides the box: the box is only where they go)."""
    if sitting.part is Part.LIGHTS:
        reach = {light.light: 0.0 for light in _reaching(known.house)}
        return Outcome(sitting.model_copy(update={"ask": Ask.ALL_OFF, "lamps": reach}))
    if sitting.part is Part.DEEPER:
        return Outcome(sitting.model_copy(update={"ask": Ask.LOWER}))
    kind = {Part.ROOM: Kind.ROOM, Part.DAYLIGHT: Kind.DAYLIGHT, Part.DISPLAY: Kind.ANCHOR, Part.CHANGED: Kind.ANCHOR}.get(
        sitting.part)
    if kind is None:
        by_day = known.house.sun is not None and known.house.sun[0] > 0
        kind = Kind.DAYLIGHT if by_day else Kind.ROOM
    light = None
    if kind is Kind.DAYLIGHT:
        light = modelled_light(known.house) or next(
            (one.light for one in known.house.lights.values() if one.measured), None)
    return Outcome(_match(sitting, kind, known, light=light, lamps=_known_lamps(known) if kind is Kind.ANCHOR else None))


def _known_lamps(known: _Facts) -> dict[RoomLightId, float]:
    """The lamps a tie to the old display state is made under: those on now whose light is known, as they
    are; with none on, the first one matched, at full."""
    rooms = [match.seen for match in known.house.matches if isinstance(match.seen, CardSeen) and match.kind is Kind.ROOM]
    sized = {*known.matched, *((lit.light for lit in rooms[-1].lights) if rooms else ())}
    lamps = {light.light: (light.level or 0.0) if light.on and light.light in sized else 0.0
             for light in _reaching(known.house)}
    if not any(lamps.values()):
        lamps |= {light: 1.0 for light in list(lamps) if light in sized and light == next(iter(known.matched or sized))}
    return lamps


def _match(sitting: Sitting, kind: Kind, known: _Facts, *, light: RoomLightId | None = None, low: bool = False,
           lamps: dict[RoomLightId, float] | None = None, card: int = 1) -> Sitting:
    """A card match opens at card `card`, its paper lit as the lights are thought to light it."""
    if lamps != sitting.lamps:
        sitting = sitting.model_copy(update={"switched": ()})
    sitting = sitting.model_copy(update={
        "ask": Ask.PAD, "kind": kind, "light": light, "low": low, "card": card, "lamps": lamps, "draft": (),
        "closeness": None, "colour_step": COLOUR_STEP, "colour_last": None, "colour_asks": 0, "hint": None})
    expected = _expected(sitting, known, card)
    shine = luminance(expected)
    colour = (1.0, 1.0, 1.0) if shine <= 0 else tuple(channel / shine for channel in expected)
    sitting = sitting.model_copy(update={"colour": colour})
    top, bottom = _top(sitting, known), _bottom(known)
    pad = Pad(value=DAYLIGHT_START * top, top=top, bottom=bottom) if kind is Kind.DAYLIGHT else pad_opened(
        shine if shine > 0 else top / 3, top, bottom=bottom)
    return sitting.model_copy(update={"pad": pad})


def _top(sitting: Sitting, known: _Facts) -> float:
    """The brightest paper of this colour the screen can show, lux: its strongest channel at full."""
    full = light_of((DRIVE_MAX,) * 3, known.state, known.glass)[0]
    return full / max(sitting.colour)


def _bottom(known: _Facts) -> float:
    """The darkest paper the screen can show, lux: its black, and never nothing."""
    return max(light_of((0, 0, 0), known.state, known.glass)[0], known.state.matched_lux * 1e-4)


def lit_lights(sitting: Sitting, house: House) -> tuple[LitLight, ...]:
    """The lights on while this match is made: as asked, or as they are."""
    out = []
    for light in house.lights.values():
        asked = None if sitting.lamps is None else sitting.lamps.get(
            sitting.light if sitting.light and light.light in sitting.joined else light.light, 0.0)
        if light.measured:
            if sitting.kind is Kind.DAYLIGHT and light.on and light.level:
                out.append(LitLight(light=light.light, level=light.level, colour=light.colour, bulb=light.bulb, measured=True))
            continue
        level = asked if asked is not None else (1.0 if light.level is None else light.level) if light.on else 0.0
        if level > 0 and not light.fixed:
            out.append(LitLight(light=light.light, level=min(1.0, level if light.dimmable or not light.lamp else 1.0),
                                colour=light.colour, bulb=light.bulb))
    if sitting.lamps is None:
        reaching = {light.light for light in _reaching(house)}
        out = [lit for lit in out if lit.measured or lit.light in reaching]
    return tuple(out)


def _expected(sitting: Sitting, known: _Facts, card: int) -> Linear:
    """The light thought to fall on the card now, rgb lux."""
    lights = lit_lights(sitting, known.house)
    place = drawings.cards(known.house.screen)[card]
    if known.worked is None:
        return (0.0, 0.0, 0.0)
    light = light_at_card(known.worked, lights, (place.across_mm, place.up_mm), known.house.responses)
    if luminance(light) <= 0 and lights:
        colour = lights[0].colour           # nothing known of it yet: its stated colour, a third of full white
        third = known.state.matched_lux / 6
        light = (colour[0] * third, colour[1] * third, colour[2] * third)
    rest = known.worked.rest
    if rest and sitting.kind is not Kind.DAYLIGHT:
        light = (light[0] + rest, light[1] + rest, light[2] + rest)
    return light


def paper_light(sitting: Sitting) -> Linear:
    """The light the paper on the screen is drawn under: the pad's, or what card 1 was matched at."""
    value = sitting.pad.value if sitting.pad is not None and sitting.pad.kept is None else (
        sitting.pad.kept if sitting.pad is not None and sitting.pad.kept is not None else 0.0)
    return (sitting.colour[0] * value, sitting.colour[1] * value, sitting.colour[2] * value)


def _drawn(sitting: Sitting, known: _Facts) -> CardDrive:
    place = drawings.cards(known.house.screen)[sitting.card]
    drive = drive_of(paper_light(sitting), known.state, known.glass)
    red, green, blue = (round(value * DRIVE_MAX) for value in drive)
    return CardDrive(card=sitting.card, drive=(red, green, blue), across_mm=place.across_mm, up_mm=place.up_mm)


def _pad(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    assert sitting.pad is not None
    pad = pressed(sitting.pad, brighter=answer.choice == "brighter")
    sitting = sitting.model_copy(update={"pad": pad})
    if pad.kept is None:
        return Outcome(sitting)
    if sitting.closeness is None or pad.closeness is not Closeness.CLOSE:
        sitting = sitting.model_copy(update={"closeness": pad.closeness})
    if sitting.card == 1 and _asks_colour(sitting, known):
        return Outcome(sitting.model_copy(update={"ask": Ask.COLOUR}))
    return _seen_at(sitting, known)


def _asks_colour(sitting: Sitting, known: _Facts) -> bool:
    """The room as it is, daylight, and the first lamp of each kind of bulb; never a dim second match, a
    check, or a match the screen could not reach."""
    if sitting.low or sitting.closeness is Closeness.BEYOND:
        return False
    if sitting.kind in (Kind.ROOM, Kind.DAYLIGHT):
        return sitting.part is not Part.LIGHTS
    if sitting.kind is not Kind.LIGHT or sitting.light is None:
        return False
    bulb = known.house.lights[sitting.light].bulb
    return not any(isinstance(match.seen, CardSeen) and match.seen.coloured and match.kind is Kind.LIGHT
                   and any(lit.bulb == bulb for lit in match.seen.lights) for match in known.house.matches)


def _colour(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    """One step of the paper's colour away from what the person says it leans to. It halves on each
    turn, as the pad's does, and ends at "the same" or after COLOUR_ASKS."""
    asks = sitting.colour_asks + 1
    if answer.choice == "same" or asks > COLOUR_ASKS:
        return _seen_at(sitting.model_copy(update={"colour_asks": asks}), known)
    opposite = {"orange": "blue", "blue": "orange", "green": "pink", "pink": "green"}
    step = max(COLOUR_LAST, sitting.colour_step / 2) if sitting.colour_last == opposite[answer.choice] else sitting.colour_step
    up, down = 1 + step, 1 / (1 + step)
    gains = {"orange": (down, 1.0, up), "blue": (up, 1.0, down), "green": (1.0, down, 1.0), "pink": (1.0, up, 1.0)}
    turned = [channel * gain for channel, gain in zip(sitting.colour, gains[answer.choice], strict=True)]
    shine = sum(weight * channel for weight, channel in zip(LUMA, turned, strict=True))
    return Outcome(sitting.model_copy(update={
        "colour": tuple(channel / shine for channel in turned), "colour_step": step, "colour_last": answer.choice,
        "colour_asks": asks}))


def _seen_at(sitting: Sitting, known: _Facts) -> Outcome:
    """The card's match is made: the next card, or the match is kept."""
    sitting = sitting.model_copy(update={"draft": (*sitting.draft, _drawn(sitting, known))})
    return _other_card(sitting, known)


def _other_card(sitting: Sitting, known: _Facts) -> Outcome:
    done = {card.card for card in sitting.draft}
    cards = sitting.hung if sitting.kind in (Kind.LIGHT, Kind.DAYLIGHT) and not sitting.low else (1,)
    left = [card for card in cards if card not in done]
    if left and sitting.closeness is not Closeness.BEYOND:
        # Compared against card 1's paper, wherever a short match at another card left it.
        first = sitting.draft[0]
        light = luminance(light_of(first.drive, known.state, known.glass))
        kept = Pad(value=light, top=_top(sitting, known), bottom=_bottom(known), kept=light, closeness=Closeness.CLOSE)
        return Outcome(sitting.model_copy(update={"ask": Ask.COMPARE, "card": left[0], "pad": kept}))
    if sitting.kind is Kind.DAYLIGHT and len(sitting.hung) > 1 and sitting.direction is None:
        return Outcome(sitting.model_copy(update={"ask": Ask.WHERE}))
    return _kept(sitting, known)


def _compare(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "same":
        return _seen_at(sitting, known)
    assert sitting.pad is not None and sitting.pad.kept is not None
    brighter = answer.choice == "card"
    value = min(sitting.pad.top, sitting.pad.kept / SHORT_START if brighter else sitting.pad.kept * SHORT_START)
    pad = Pad(value=value, top=sitting.pad.top, bottom=sitting.pad.bottom, step=.2, direction=1 if brighter else -1)
    return Outcome(sitting.model_copy(update={"ask": Ask.PAD, "pad": pad}))


def _kept(sitting: Sitting, known: _Facts) -> Outcome:
    """The card match goes to the store, and the part goes on."""
    assert sitting.kind is not None
    seen = CardSeen(kind=sitting.kind, cards=sitting.draft,  # type: ignore[arg-type]
                    closeness=sitting.closeness or Closeness.CLOSE, lights=lit_lights(sitting, known.house),
                    light=sitting.light, low=sitting.low, coloured=sitting.colour_asks > 0, direction=sitting.direction,
                    sun=known.house.sun)
    after = _with(known, seen)
    if sitting.part is Part.LIGHTS:
        return _light_kept(sitting, seen, after)
    if (sitting.kind is Kind.ROOM or sitting.kind is Kind.ANCHOR) and not (known.has(Kind.STEADY) and known.state.holds):
        return Outcome(sitting.model_copy(update={"ask": Ask.STEADY, "phase_at": known.house.now}), keep=(seen,))
    return _checked(sitting, (seen,), after)


def _checked(sitting: Sitting, keep: tuple[Seen, ...], after: _Facts) -> Outcome:
    """A match that stands: deeper evenings look at the greys again, every other part ends with its word."""
    if sitting.part is Part.DEEPER and after.tied and not after.untrue:
        return Outcome(sitting.model_copy(update={"ask": Ask.GLANCE}), keep=keep)
    return Outcome(None, keep=keep, ended=_verdict(sitting, after))


def _with(known: _Facts, seen: Seen) -> _Facts:
    """The facts once `seen` is kept."""
    house = known.house
    match = _match_of(seen, house)
    return facts(replace(house, matches=(*house.matches, match)))


def _match_of(seen: Seen, house: House) -> Match:
    return Match(UUID(int=0), house.now + 1e-3, max((one.display_state for one in house.matches), default=0), seen)


def _verdict(sitting: Sitting, after: _Facts) -> str:
    """How a check came out, as the word the console explains."""
    worked = after.worked
    if worked is None or sitting.kind is Kind.DAYLIGHT:
        return "sample"
    if sitting.kind is Kind.ANCHOR and not after.tied:
        return "off"                        # nothing known from before to tie it to
    if sitting.kind is Kind.ROOM and worked.room is not None:
        return "off" if worked.room.failed else "matches"
    return "done"


def _steady(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    seen = LookSeen(kind=Kind.STEADY, answer=answer.choice)
    if answer.choice == "no":
        return Outcome(None, keep=(seen,), ended="display-dims")
    if sitting.part is Part.ROOM:
        return Outcome(None, keep=(seen,), ended="done")
    return _checked(sitting, (seen,), _with(known, seen))


# -- each light --

def _all_off(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "yes":
        return Outcome(_match(sitting, Kind.REST, known, lamps=sitting.lamps))
    none = CardSeen(kind=Kind.REST, cards=(), closeness=Closeness.CLOSE, lights=())
    turned = _turn_to(sitting, sitting.queue, _with(known, none))
    return replace(turned, keep=(none, *turned.keep))


def _turn_to(sitting: Sitting, queue: tuple[RoomLightId, ...], known: _Facts) -> Outcome:
    """The next light by itself, or the end of the lights: together, then the room again."""
    queue = tuple(light for light in queue if light in known.house.lights)
    if queue:
        lamps = {light.light: 1.0 if light.light == queue[0] else 0.0 for light in _reaching(known.house)}
        return Outcome(sitting.model_copy(update={
            "ask": Ask.WHERE, "kind": Kind.LIGHT, "light": queue[0], "queue": queue[1:], "lamps": lamps, "low": False,
            "direction": None, "joined": (), "switched": (), "pad": None, "draft": (), "hint": None}))
    return _room_again(sitting, known)


def _room_again(sitting: Sitting, known: _Facts) -> Outcome:
    """The lamps go back to what drove them, and the room as it then is is matched."""
    return Outcome(_match(sitting, Kind.ROOM, known, lamps=None))


def _where(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "does-not-reach":
        if sitting.kind is not Kind.LIGHT or sitting.light is None:
            raise SetupRefused("not_an_answer")
        seen = ReachesSeen(reach=(), not_reach=(sitting.light,))
        turned = _turn_to(sitting, sitting.queue, _with(known, seen))
        return replace(turned, keep=(seen, *turned.keep))
    direction = ACROSS if answer.choice == "across" else answer.direction
    if direction is None or (answer.choice == "place" and not 0 <= direction < 360):
        raise SetupRefused("not_an_answer")
    sitting = sitting.model_copy(update={"direction": direction})
    if sitting.kind is Kind.DAYLIGHT:
        return _kept(sitting, known)
    return Outcome(_match(sitting, Kind.LIGHT, known, light=sitting.light, lamps=sitting.lamps).model_copy(
        update={"direction": direction, "joined": sitting.joined}))


def _light_kept(sitting: Sitting, seen: CardSeen, after: _Facts) -> Outcome:
    if sitting.kind is Kind.REST:
        turned = _turn_to(sitting, sitting.queue, after)
        return replace(turned, keep=(seen, *turned.keep))
    if sitting.kind is Kind.LIGHT:
        assert sitting.light is not None
        level = _low_level(sitting, after)
        if not sitting.low and level is not None:
            asked = {light: level if light == sitting.light else 0.0 for light in sitting.lamps or {}}
            low = _match(sitting, Kind.LIGHT, after, light=sitting.light, low=True, lamps=asked)
            return Outcome(low, keep=(seen,))
        return Outcome(sitting.model_copy(update={"ask": Ask.NEXT, "pad": None}), keep=(seen,))
    if sitting.kind is Kind.TOGETHER:
        worked = after.worked
        if (worked is not None and worked.together is not None and worked.together.failed and not _untrue_greys(after)
                and not _greys_answered_for(after)):
            return Outcome(None, keep=(seen,), ended="greys-off")
        turned = _turn_to(sitting.model_copy(update={"checked": True}), sitting.queue, after)
        return replace(turned, keep=(seen, *turned.keep))
    return Outcome(None, keep=(seen,), ended=_verdict(sitting, after))


def _untrue_greys(known: _Facts) -> bool:
    """The first together match sets this display's curve, so it can't fail against it."""
    return known.state.greys == "untrue" and known.state.unchecked


def _greys_answered_for(known: _Facts) -> bool:
    """The greys were looked at again after lights together did not add up: they are not the reason."""
    together = [match.at for match in known.house.matches if match.kind is Kind.TOGETHER]
    greys = [match.at for match in known.house.matches if match.kind is Kind.GREYS]
    return bool(together and greys) and greys[-1] > together[0]


def _low_level(sitting: Sitting, known: _Facts) -> float | None:
    """The level a dimmer is matched at again: once for each kind of bulb, and never where a measured
    response is known. None: no second match."""
    assert sitting.light is not None
    lamp = known.house.lights[sitting.light]
    if not lamp.dimmable or sitting.light in known.house.responses or sitting.joined:
        return None
    if any(isinstance(match.seen, CardSeen) and match.seen.low and any(lit.bulb == lamp.bulb for lit in match.seen.lights)
           for match in known.house.matches):
        return None
    found = sitting.began.get(sitting.light, 0.0)
    return found if 0 < found < LOW_FOUND else LOW_LEVEL


def _next(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    return _next_light(sitting, known)


def _next_light(sitting: Sitting, known: _Facts) -> Outcome:
    """The together check when it is due (after the third matched light and after the last), then the
    next light."""
    matched = [light for light in _reaching(known.house) if light.light in known.matched]
    last = not sitting.queue
    due = len(matched) >= 2 and (last or (len(matched) >= TOGETHER_AT and not sitting.checked))
    if due and sitting.kind is not Kind.TOGETHER:
        on = {light.light: 1.0 if light.light in known.matched else 0.0 for light in _reaching(known.house)}
        return Outcome(_match(sitting, Kind.TOGETHER, known, lamps=on))
    return _turn_to(sitting, sitting.queue, known)


# -- the rest --

def _paper(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    return Outcome(sitting.model_copy(update={"ask": Ask.PRINT, "paper": answer.choice}),
                   paper=answer.choice)  # type: ignore[arg-type]


def _print(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "off":
        return Outcome(sitting.model_copy(update={"ask": Ask.SYMPTOM}))
    return Outcome(None, keep=(LookSeen(kind=Kind.PRINT, answer="right", paper=sitting.paper),), ended="done")


def _symptom(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    return Outcome(None, keep=(LookSeen(kind=Kind.PRINT, answer=answer.choice, paper=sitting.paper),), ended=answer.choice)


def _whites(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "square" and answer.square not in drawings.WHITE_CODES:
        raise SetupRefused("not_an_answer")
    codes = (*sitting.seen_codes, answer.square if answer.choice == "square" else None)
    if len(codes) < 4:
        return Outcome(sitting.model_copy(update={"seen_codes": codes, "row": sitting.row + 1}))
    clipped = any(code is None or code < 247 for code in codes)
    return Outcome(None, keep=(WhiteSeen(lightest=codes),), ended="white-clips" if clipped else "done")  # type: ignore[arg-type]


def _lower(sitting: Sitting, answer: Answer, known: _Facts) -> Outcome:
    if answer.choice == "cannot":
        return Outcome(None, ended="stopped")
    state = StateSeen(reason="deeper")
    after = _with(known, state)
    return Outcome(_match(sitting, Kind.ANCHOR, after, lamps=_known_lamps(known)), keep=(state,))


_STEPS: Final[dict[Ask, Callable[[Sitting, Answer, _Facts], Outcome]]] = {
    Ask.PLAINEST: _plainest, Ask.BLACK: _black, Ask.OWN_LIGHT: _own_light, Ask.GLANCE: _glance, Ask.SQUARE: _squares,
    Ask.COMES_BACK: _comes_back, Ask.REACHES: _reaches, Ask.HANG: _hung, Ask.PAD: _pad, Ask.COLOUR: _colour,
    Ask.STEADY: _steady, Ask.ALL_OFF: _all_off, Ask.WHERE: _where, Ask.COMPARE: _compare, Ask.NEXT: _next,
    Ask.PAPER: _paper, Ask.PRINT: _print, Ask.SYMPTOM: _symptom, Ask.WHITE: _whites, Ask.LOWER: _lower,
}


# ---- Again and Undo ----

def _restarted(sitting: Sitting, known: _Facts) -> Sitting:
    """The match being made, from its start."""
    if sitting.ask in (Ask.PAD, Ask.COLOUR, Ask.COMPARE) and sitting.kind is not None:
        again = _match(sitting, sitting.kind, known, light=sitting.light, low=sitting.low, lamps=sitting.lamps)
        return again.model_copy(update={"direction": sitting.direction, "joined": sitting.joined})
    if sitting.ask is Ask.SQUARE:
        return _square(sitting, 0, known)
    raise SetupRefused("not_an_answer")


def _undone(sitting: Sitting, house: House) -> Outcome:
    """The light just kept is withdrawn (its low match with it) and matched again."""
    if sitting.ask is not Ask.NEXT or sitting.light is None:
        raise SetupRefused("not_an_answer")
    turned = _turn_to(sitting, (sitting.light, *sitting.queue), facts(house))
    return replace(turned, undo=True)


# ---- What the Frame shows ----

def drawing_of(sitting: Sitting, house: House) -> Drawing | None:
    """The sitting's picture; None: the Frame's own (photos)."""
    known = facts(house)
    screen, ask = house.screen, sitting.ask
    if ask in (Ask.REACHES, Ask.PAPER, Ask.PRINT, Ask.SYMPTOM):
        return None
    if ask is Ask.PLAINEST:
        return drawings.detail(screen)
    if ask is Ask.BLACK:
        return drawings.first_squares(screen)
    if ask is Ask.OWN_LIGHT:
        return drawings.white(screen)
    if ask in (Ask.GLANCE, Ask.COMES_BACK):
        return drawings.glance(screen, known.state.curve)
    if ask is Ask.SQUARE:
        assert sitting.pad is not None
        fill, code, _ = _pattern(sitting)
        return drawings.square(screen, fill, code, STARTING.drive(sitting.pad.value))
    if ask is Ask.WHITE:
        return drawings.near_white(screen, sitting.row)
    if ask is Ask.HANG:
        return drawings.card_boxes(screen, sitting.hung)
    if ask in (Ask.ALL_OFF, Ask.WHERE, Ask.NEXT):
        return drawings.black(screen)
    if ask is Ask.LOWER:
        return drawings.paper(screen, _deeper_drive(sitting, known), (1,), 1)
    drive = drive_of(paper_light(sitting), known.state, known.glass)
    if ask is Ask.STEADY:
        return drawings.steady(screen, drive, bright=sitting.bright)
    return drawings.paper(screen, drive, sitting.hung, sitting.card)


def _deeper_drive(sitting: Sitting, known: _Facts) -> Linear:
    """Paper as it will be drawn once the display's own light is low enough: turning that light down until
    this meets the card leaves DEEPER_ROOM over tonight's light, and no less than DEEPER_SHARE of full."""
    light = _expected(sitting.model_copy(update={"kind": Kind.ROOM}), known, 1)
    target = max(DEEPER_ROOM * luminance(light), DEEPER_SHARE * known.state.matched_lux)
    return drive_of(light, replace(known.state, matched_lux=min(target, known.state.matched_lux)), known.glass)


def refreshed(sitting: Sitting, now: float) -> Sitting:
    """The sitting as time alone changes it: the steady patch's surround turns every STEADY_SECONDS."""
    if sitting.ask is Ask.STEADY and now - sitting.phase_at >= STEADY_SECONDS:
        return sitting.model_copy(update={"bright": not sitting.bright, "phase_at": now})
    return sitting


__all__ = ["CHOICES", "Answer", "Ask", "Outcome", "Part", "SetupRefused", "Sitting", "answered", "drawing_of", "facts",
           "fixed_light", "is_dark", "lit_lights", "modelled_light", "not_following", "opened", "refreshed"]
