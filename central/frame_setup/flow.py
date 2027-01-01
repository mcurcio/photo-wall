"""The sitting: one tool of a Frame's setup in use (decisions 0048 §5, 0066). Pure.

`opened(tool, house)` and `answered(sitting, answer, house)` say what is asked next, what the Frame
shows, which lamps are asked for, and what to keep. Nothing here knows how: the store keeps the
matches, the setup file words the steps (`step_of` names the one a sitting is at), the lamps are Home
Assistant's.

A step leads to another ask, to matches kept, or to the tool's end (`ended`, a word that says how). No
answer stops the setup: one that could not be told keeps the standard setting and goes on, and a look that
failed is taken once more, with other advice, then accepted. A match is kept the moment it is made, so
stopping anywhere loses nothing.

A tool that may have changed the TV opens a display state (work_out.py) before it is judged by: the old
values stay in use until Tonight's room ties the new state. The TV's own tools match no card and set no value of
Photo Wall's but the signal's range.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final, Literal
from uuid import UUID

from central.display_setup.meter_colour import SRGB_TO_XYZ
from central.frame_setup import drawings, reference
from central.frame_setup.curve import STARTING
from central.frame_setup.facts import (
    Facts,
    better_first,
    facts,
    has_cards,
    lacks,
    modelled_light,
    reaching,
    standings,
)
from central.frame_setup.model import (
    ACROSS,
    LOOKS_DUE,
    TRIM_MAX,
    BlackSeen,
    CardDrive,
    CardSeen,
    ChangedSeen,
    GreysSeen,
    House,
    HouseLight,
    Kind,
    LightChanges,
    LineSaid,
    LitLight,
    LookSeen,
    Match,
    ReachesSeen,
    Seen,
    SettingsSeen,
    StateSeen,
    TrimSeen,
    WhiteSeen,
)
from central.frame_setup.pad import Closeness, Pad, anew, enough, gone, opened_grey, pressed
from central.frame_setup.pad import opened as pad_opened
from central.frame_setup.tools import STEPS, TOOLS, Ask, StepId, ToolId
from central.frame_setup.work_out import can_trim, drive_of, light_at_card, light_of
from contracts.drawing import CODE_MAX, DRIVE_MAX, Drawing
from contracts.light_physics import LUMA, Linear, luminance
from contracts.models import Model
from contracts.node_picture import MATCHED_LUX_MIN
from contracts.room_light import RoomLightId

LOW_LEVEL: Final = 0.25                 # a dimmer's lowest evening level, unless it was found on lower than LOW_FOUND
LOW_FOUND: Final = 0.40
COLOUR_STEP: Final = 0.10               # a colour answer's first step, a channel's share; it halves on each turn
COLOUR_LAST: Final = 0.02
COLOUR_ASKS: Final = 10
CROSS_LIMIT: Final = 0.10               # one grey made two ways may differ by this much light
SHORT_START: Final = 0.85               # a short match starts this close
DAYLIGHT_START: Final = 1.0             # daylight starts at full white: brighter than that can't be drawn
TOGETHER_AT: Final = 3                  # the first check comes after this many matched lights
STEADY_SECONDS: Final = 8.0             # how long the picture round the card stays as it is, then dark
MANY_CARDS: Final = (1, 2, 3)
AGAIN: Final = "again"
AT_LIMIT: Final = "at-limit"
LIGHT_CHANGED: Final = "light-changed"
LEVEL_MOVED: Final = .03                # a lamp this far from its level, a share of full, gives other light
COLOUR_MOVED: Final = .01               # its colour this far off in CIE 1976 u'v' (about 250 K at 2700 K) is easily seen


class Answer(Model):
    """`choice`: the button pressed, one of the step's (tools.py `STEPS`), or `place`, `lamp`,
    `again`, `undo`, `skip`, `switched`, `one-switch`, `carry-on`. `lights`: those ticked, or
    the lamp picked. `lines`: what was said of the checklist's lines."""
    choice: str
    lights: tuple[RoomLightId, ...] = ()
    direction: int | None = None
    lines: dict[str, LineSaid] = {}


class LampMoved(Model):
    """How a lamp changed under a match; `was`, `now`: its level, for a `level` change."""
    light: RoomLightId
    how: Literal["on", "off", "level", "colour"]
    was: float
    now: float


class Sitting(Model):
    """The tool, what is asked now, and what the match being made holds so far. `lamps`: the levels
    asked of the lamps by light (None: they are left as they are). `queue`: the lights still to match."""
    tool: ToolId
    ask: Ask
    other: ToolId | None = None         # FIRST: the tool offered before this one
    again: bool = False                 # a look taken once more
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
    under: tuple[LitLight, ...] | None = None   # the lamps at the match's first answer, where they are left as they are
    closeness: Closeness | None = None
    direction: int | None = None
    lamps: dict[RoomLightId, float] | None = None
    began: dict[RoomLightId, float] = {}       # each lamp's level when the sitting began (0: off)
    queue: tuple[RoomLightId, ...] = ()
    switched: tuple[RoomLightId, ...] = ()      # lamps the person switched, whatever Home Assistant says
    joined: tuple[RoomLightId, ...] = ()        # lamps on one switch with `light`
    row: int = 0                        # the grey square
    greys: tuple[tuple[float, float], ...] = ()     # each square's drive and light
    fixed: tuple[Ask, ...] = ()         # the faults whose settings were gone through: each once
    outcome: str | None = None          # how this tool ends, when a step before its last one settled that
    signal_range: str | None = None     # the one being tried: the sitting's own, the display's stands until it is kept
    moved: tuple[LampMoved, ...] = ()           # the lamps whose change began this match again
    before: Sitting | None = None       # where the match was when that began it again, until its pad ends
    hint: str | None = None             # why the ask is put again, or what the last answer calls for
    dark: bool = False                  # Does it hold? has turned the picture round the card dark
    phase_at: float = 0.0
    checked: bool = False               # the first together check is behind us
    returned: bool = False              # a square came back once: the greys were asked again
    found: bool = False                 # something was seen from the seat
    plain_lux: float | None = None      # "before": the photo as bright as this TV draws it, nothing corrected


@dataclass(frozen=True)
class Outcome:
    """What an answer leads to. `sitting` None: over, `ended` saying how. `keep`: matches to append, in
    order. `undo`: withdraw the newest match this sitting kept. Effects on settings are few and named:
    `neutral` (Photo Wall's contrast, gamma and colour temperature, but for a trim), `signal_range` (to keep),
    `light_changes` (the Frame's choice from now on)."""
    sitting: Sitting | None
    keep: tuple[Seen, ...] = ()
    undo: bool = False
    ended: str | None = None
    neutral: bool = False
    signal_range: str | None = None
    light_changes: LightChanges | None = None


class SetupRefused(Exception):
    """An opening or answer refused. code: too_light, no_sun, no_daylight, not_an_answer."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---- Opening a tool ----

def opened(tool: ToolId, house: House, *, began: Mapping[RoomLightId, float] | None = None) -> Outcome:
    """The tool's first ask: another tool first, when this one works better after it. SetupRefused only
    where there would be nothing to judge. `began`: the lamps' levels before the tool this one takes over
    from, whose steps they still stand at."""
    known = facts(house)
    missing = lacks(tool, house)
    if missing is not None:
        raise SetupRefused("too_light" if missing == "dark" else "no_sun")
    lamps = {light.light: (light.level or 0.0) if light.on else 0.0 for light in house.lights.values() if light.lamp}
    start = Sitting(tool=tool, ask=Ask.FIRST, began=lamps if began is None else dict(began))
    first: tuple[Seen, ...] = () if known.worked is not None else (_first_state(house),)
    other = better_first(tool, known)
    if other is not None:
        return Outcome(start.model_copy(update={"other": other}), keep=first)
    return _begun(start, first, known if not first else _with(known, first[0]))


def _begun(sitting: Sitting, first: tuple[Seen, ...], known: Facts) -> Outcome:
    """The tool itself, whatever was offered before it."""
    def at(ask: Ask, **more: object) -> Outcome:
        return Outcome(sitting.model_copy(update={"ask": ask, "other": None, **more}), keep=first)

    house = known.house
    match sitting.tool:
        case ToolId.TV_SETTINGS:
            return at(Ask.SETTINGS)
        case ToolId.BLACK:                              # the full signal first: it is kept when the dark squares show
            return at(Ask.BLACK, signal_range="full")
        case ToolId.GREY_BAND:
            return at(Ask.BAND)
        case ToolId.HOLDS:
            return at(Ask.HANG)
        case ToolId.BRIGHTNESS:
            return at(Ask.HANG)
        case ToolId.ROOM:
            return at(Ask.REACHES)
        case ToolId.GREYS:
            return at(Ask.GREYS)
        case ToolId.LAMPS:
            return at(Ask.HANG, hung=MANY_CARDS, queue=_unmatched(house, known))
        case ToolId.DAYLIGHT:
            if modelled_light(house) is None and not any(light.measured for light in house.lights.values()):
                raise SetupRefused("no_daylight")
            new = known.worked is None or not known.worked.daylight
            return at(Ask.HANG, hung=MANY_CARDS if new else (1,))
        case ToolId.SHADOWS:
            return at(Ask.SHADOWS)
        case ToolId.DIFFERENCE:
            return at(Ask.DIFFERENCE)
        case ToolId.SEAT:
            return at(Ask.GLASS)
        case ToolId.WHITES:
            return at(Ask.WHITE)
        case ToolId.CHANGED:
            return at(Ask.CHANGED)


def _first(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice == "first" and sitting.other is not None:
        return opened(sitting.other, known.house, began=sitting.began)
    return _begun(sitting, (), known)


def _first_state(house: House) -> StateSeen:
    tone, matrix = (None, None) if house.correction is None else house.correction
    return StateSeen(reason="first", matched_lux=house.display.matched_lux, black=house.display.black,
                     glass=house.display.glass, tone=tone, matrix=matrix, lights=house.lighting.lights)


def _can_tie(known: Facts) -> bool:
    """No match ties the display's state to the one before yet, and light known from before can: a lamp that
    is still here, or the room as it was matched with none on."""
    if known.tied or known.worked is None:
        return False
    rooms = [match.seen for match in known.house.matches if isinstance(match.seen, CardSeen) and match.kind is Kind.ROOM]
    return any(_known_lamps(known).values()) or bool(known.worked.rest) or bool(
        rooms and not any(not lit.measured for lit in rooms[-1].lights))


def _unmatched(house: House, known: Facts) -> tuple[RoomLightId, ...]:
    """The lights to match, those on now first, brightest first; every one again when all are matched."""
    lights = sorted(reaching(house), key=lambda light: (not light.on, -(light.level or 0.0)))
    left = tuple(light.light for light in lights if light.light not in known.matched)
    return left or tuple(light.light for light in lights)


def _light_rests(known: Facts) -> bool:
    """A card match, or the light set against paper, is out of date when the TV's own light changes now: not while
    the display's newest state still waits for both."""
    waits = known.worked is not None and known.state.reason != "first" and not known.state.matched and not known.has(Kind.BRIGHTNESS)
    rests = has_cards(known.house) or any(match.kind is Kind.BRIGHTNESS for match in known.house.matches)
    return not waits and rests


def _toned(known: Facts, *, light: bool = True) -> tuple[Seen, ...]:
    """What turning one of the TV's settings that move its greys leaves due: one match at most, so that one
    withdrawal takes it back. `light`: it may have moved the TV's light too."""
    if light and _light_rests(known):
        return (StateSeen(reason="tone"),)
    return (ChangedSeen(greys=True),) if any(
        isinstance(match.seen, GreysSeen) and match.seen.answer != "untrue" for match in known.house.matches) else ()


def _all_due(known: Facts, *, but: tuple[Kind, ...] = ()) -> tuple[Seen, ...]:
    """What turning a setting every look at the TV rests on leaves due: nothing where they all are already, since
    nothing but `but` was seen in the display's newest state. One match at most."""
    newest = max((match.display_state for match in known.house.matches), default=0)
    here = {match.kind for match in known.house.matches if match.display_state == newest} - {Kind.STATE, Kind.SETTINGS, Kind.REACHES, *but}
    return (StateSeen(reason="changed"),) if here or known.state.reason not in ("first", *LOOKS_DUE) else ()


# ---- Which step a sitting is at ----

_STEP_OF: Final[dict[Ask, StepId]] = {
    Ask.FIRST: StepId.BETTER_AFTER, Ask.SETTINGS: StepId.TV_SETTINGS, Ask.TV_CHANGED: StepId.TV_CHANGED,
    Ask.PHOTO: StepId.TV_PHOTO, Ask.BLACK: StepId.BLACK, Ask.BLACK_STILL: StepId.BLACK_STILL, Ask.BAND_FIX: StepId.BAND_FIX,
    Ask.LINES: StepId.LINES, Ask.LINES_FIX: StepId.LINES_FIX, Ask.WHITE: StepId.WHITES, Ask.CONTRAST_FIX: StepId.CONTRAST_FIX,
    Ask.COLOUR_FIX: StepId.COLOUR_FIX, Ask.PAPER: StepId.PAPER, Ask.DARK: StepId.DARK, Ask.DARK_FIX: StepId.DARK_FIX,
    Ask.HOLDS_FIX: StepId.HOLDS_FIX, Ask.REACHES: StepId.REACHES, Ask.COLOUR: StepId.COLOUR, Ask.GREYS: StepId.GREYS,
    Ask.SQUARE: StepId.GREY_SQUARE, Ask.COMES_BACK: StepId.GREY_BACK, Ask.ALL_OFF: StepId.LAMPS_OFF,
    Ask.SHADOWS: StepId.SHADOWS, Ask.GLASS: StepId.SEAT_GLASS, Ask.EVEN: StepId.SEAT_EVEN, Ask.ANGLE: StepId.SEAT_ANGLE,
    Ask.CHANGED: StepId.CHANGED, Ask.WHICH_LAMP: StepId.CHANGED_LAMP,
}
_MATCH_OF: Final[dict[Kind, StepId]] = {
    Kind.REST: StepId.REST, Kind.TOGETHER: StepId.TOGETHER, Kind.DAYLIGHT: StepId.DAYLIGHT, Kind.ROOM: StepId.ROOM,
    Kind.ANCHOR: StepId.ROOM_KNOWN}


def step_of(sitting: Sitting) -> StepId:
    by_day = sitting.kind is Kind.DAYLIGHT
    match sitting.ask:
        case Ask.BAND:
            return StepId.BAND_AGAIN if sitting.again else StepId.BAND
        case Ask.HOLDS:
            return StepId.HOLDS
        case Ask.HANG:
            return StepId.HANG_THREE if len(sitting.hung) > 1 else StepId.HANG
        case Ask.WHERE:
            return StepId.DAYLIGHT_WHERE if by_day else StepId.LAMP_WHERE
        case Ask.COMPARE:
            return StepId.DAYLIGHT_COMPARE if by_day else StepId.LAMP_COMPARE
        case Ask.NEXT:
            return StepId.LAMP_NEXT if sitting.queue else StepId.LAMP_LAST
        case Ask.DIFFERENCE:
            return StepId.DIFFERENCE if sitting.plain_lux is None else StepId.DIFFERENCE_BEFORE
        case Ask.PAD:
            if sitting.kind is Kind.LIGHT:
                return StepId.LAMP_LOW if sitting.low else StepId.LAMP
            if sitting.kind is Kind.ROOM and sitting.tool is ToolId.LAMPS:
                return StepId.ROOM_AGAIN
            return _MATCH_OF[sitting.kind or Kind.ROOM]
        case ask:
            return _STEP_OF[ask]


# ---- Answering ----

_PICKED: Final = {"place": "place", "lamp": "lamp"}   # answers that are no button


def answered(sitting: Sitting, answer: Answer, house: House) -> Outcome:
    """What `answer` to the sitting's ask leads to; SetupRefused("not_an_answer") for another ask's."""
    if sitting.kind is Kind.LIGHT and sitting.light not in house.lights:
        return _next_light(sitting, facts(house))               # removed from the house meanwhile
    if answer.choice == "carry-on":
        return _carried_on(sitting)
    if not (sitting.ask is Ask.PAD and answer.choice in ("brighter", "dimmer")):     # pressed without looking: still told
        sitting = sitting.model_copy(update={"before": None})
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
    if answer.choice == "skip" and can_skip(sitting):
        return _next_light(sitting, facts(house))
    step = STEPS[step_of(sitting)]
    if answer.choice not in step.answers and answer.choice != _PICKED.get(step.control):
        raise SetupRefused("not_an_answer")
    if sitting.lamps is None and sitting.pad is not None and sitting.ask in _MATCHING:
        lamps = tuple(lit for lit in lit_lights(sitting, house) if not lit.measured)
        moved = () if sitting.under is None else _moved(sitting.under, lamps)
        if moved and house.light_changes == "start-again":      # seen under two lights: it tells of neither
            return Outcome(_match_again(sitting, facts(house)).model_copy(update={
                "hint": LIGHT_CHANGED, "moved": moved, "before": sitting.before or sitting}))
        if moved:
            sitting = _in_new_light(sitting)
        sitting = sitting.model_copy(update={"under": lamps if moved or sitting.under is None else sitting.under})
    return _STEPS[sitting.ask](sitting, answer, facts(house))


_MATCHING: Final = (Ask.PAD, Ask.COLOUR, Ask.COMPARE, Ask.WHERE)   # from a match's first press until it is kept


def _carried_on(sitting: Sitting) -> Outcome:
    """Back to the match a lamp's change began again, at the ask it was at; and no lamp's change begins one again at
    this Frame until that is chosen otherwise. It still knows the lamps it was seen under (`_in_new_light`)."""
    if sitting.before is None:
        raise SetupRefused("not_an_answer")
    return Outcome(sitting.before.model_copy(update={"hint": None, "moved": ()}), light_changes="carry-on")


def _in_new_light(sitting: Sitting) -> Sitting:
    """A match that carries on although a lamp changed: a pad still open closes in anew from where it stands, so that
    it ends by the light it is kept under. What was settled before the change stays, and makes the match a rough one."""
    assert sitting.pad is not None
    settled = sitting.ask is not Ask.PAD or bool(sitting.draft)
    return sitting.model_copy(update={"pad": anew(sitting.pad), "closeness": Closeness.ROUGH if settled else sitting.closeness})


def _moved(before: Sequence[LitLight], now: Sequence[LitLight]) -> tuple[LampMoved, ...]:
    """The lamps that went on or off, or changed their level or colour enough to be seen on the card."""
    was, here = {lit.light: lit for lit in before}, {lit.light: lit for lit in now}
    out = []
    for light in {**was, **here}:
        old, new = was.get(light), here.get(light)
        if old is None or new is None:
            how: Literal["on", "off", "level", "colour"] = "on" if old is None else "off"
        elif abs(new.level - old.level) > LEVEL_MOVED:
            how = "level"
        elif math.dist(_hue(new.colour), _hue(old.colour)) > COLOUR_MOVED:
            how = "colour"
        else:
            continue
        out.append(LampMoved(light=light, how=how, was=0.0 if old is None else old.level, now=0.0 if new is None else new.level))
    return tuple(out)


def _hue(colour: Linear) -> tuple[float, float]:
    """A light's colour without its brightness: CIE 1976 u'v', where equal steps look about equal."""
    x, y, z = (sum(weight * channel for weight, channel in zip(row, colour, strict=True)) for row in SRGB_TO_XYZ)
    return 4 * x / (x + 15 * y + 3 * z), 9 * y / (x + 15 * y + 3 * z)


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
        elif not as_asked(lamp, level):
            waiting.append(lamp)
    return tuple(waiting)


def as_asked(lamp: HouseLight, level: float) -> bool:
    """Whether the lamp states `level` (0: off); one that can't be dimmed, on or off alone."""
    return lamp.on == (level > 0) and (level == 0 or not lamp.dimmable or abs((lamp.level or 0.0) - level) <= LEVEL_MOVED)


# -- the TV: every look is at a picture of reference.py, and a fault is turned out with that picture still up --

_LOOK_OF: Final[dict[Ask, Ask]] = {
    Ask.BAND_FIX: Ask.BAND, Ask.LINES_FIX: Ask.LINES, Ask.CONTRAST_FIX: Ask.WHITE, Ask.COLOUR_FIX: Ask.WHITE,
    Ask.DARK_FIX: Ask.DARK, Ask.HOLDS_FIX: Ask.HOLDS}


def _settings(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """What was said of the lines is kept."""
    due = _all_due(known)
    keep = (SettingsSeen(lines=answer.lines), *due)
    return Outcome(sitting.model_copy(update={"ask": Ask.TV_CHANGED}), keep=keep) if due else Outcome(None, keep=keep, ended="done")


def _tv_changed(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """What the settings may have changed was marked due when they were gone through, so that a person who stops
    here is not told that all is as it was. "No" takes that back."""
    untouched = answer.choice == "no"
    if sitting.tool is ToolId.TV_SETTINGS:
        return Outcome(None, undo=untouched, ended="done")
    return Outcome(_look_again(sitting, known), undo=untouched)


def _photo(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    return Outcome(None, ended=sitting.outcome or "done")


def _fault(sitting: Sitting, fix: Ask) -> Sitting | None:
    """To the settings behind a fault, once; None: they were gone through, and what is seen now is accepted."""
    return None if fix in sitting.fixed else sitting.model_copy(update={"ask": fix, "hint": None, "fixed": (*sitting.fixed, fix)})


def _fixed(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """The settings behind a fault were gone through: the look once more. What was said of them joins the rest
    of the list. Whether anything was changed is asked where something rests on it; not of the dark squares' control
    in the middle of Brightness, which leaves the light as it is and costs the greys one look."""
    lists = [match.seen for match in known.house.matches if isinstance(match.seen, SettingsSeen)]
    said = SettingsSeen(lines={**(lists[-1].lines if lists else {}), **answer.lines}, part=True)
    dark = sitting.ask is Ask.DARK_FIX
    due = _all_due(known, but=(Kind.STEADY,)) if sitting.ask is Ask.HOLDS_FIX else _toned(known, light=not dark)
    if due and not dark:
        return Outcome(sitting.model_copy(update={"ask": Ask.TV_CHANGED}), keep=(said, *due))
    return Outcome(_look_again(sitting, known), keep=(said, *due))


def _look_again(sitting: Sitting, known: Facts) -> Sitting:
    return sitting.model_copy(update={"ask": _LOOK_OF[sitting.fixed[-1]], "again": True, "hint": AGAIN,
                                      "dark": False, "phase_at": known.house.now})


def _black(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """The signal whose darkest squares show: the full one first, the other when they do not. Who can't tell
    changes nothing: the display keeps the signal it had."""
    limited = sitting.signal_range == "limited"
    if answer.choice == "yes":
        return Outcome(sitting.model_copy(update={"ask": Ask.BLACK_STILL, "hint": None})) if limited else _signal(known, "full", seen=True)
    if answer.choice == "none" and not limited:
        return Outcome(sitting.model_copy(update={"hint": "range-changed", "signal_range": "limited"}))
    return _signal(known, "full", seen=False) if answer.choice == "none" else _signal(known, None, seen=False)


def _black_still(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """Black that turned grey under the limited signal: the TV reads it as full, so full it is."""
    if answer.choice == "grey":
        return _signal(known, "full", seen=False, still=False)
    return _signal(known, "limited", seen=True, still=True) if answer.choice == "yes" else _signal(known, None, seen=False)


def _signal(known: Facts, signal_range: str | None, *, seen: bool, still: bool | None = None) -> Outcome:
    """`signal_range` None: it could not be told. Squares lost under both signals come back in Brightness, unless
    that was there already and this signal leaves it as it is."""
    other = signal_range is not None and signal_range != known.house.signal_range
    black = BlackSeen(first=reference.DARK_ENOUGH if seen else None, signal_range=signal_range or known.house.signal_range,
                      still_black=still, unsure=signal_range is None)
    due = _toned(known) if other else ()
    lost = "dark-lost" if not due and standings(known)[ToolId.BRIGHTNESS].settled else "dark-later"
    return Outcome(None, keep=(*due, black), ended="unsure" if signal_range is None else "done" if seen else lost,
                   signal_range=signal_range if other else None)


def _band(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """Patches are looked at once more, after the settings that cause them; then the greys do without."""
    fault = _fault(sitting, Ask.BAND_FIX) if answer.choice == "patchy" else None
    if fault is not None:
        return Outcome(fault)
    said = {"even": "alike", "patchy": "differ"}.get(answer.choice, "unsure")
    untrue = (GreysSeen(answer="untrue"),) if said == "differ" else ()      # so the curve comes from the lamps
    return Outcome(sitting.model_copy(update={"ask": Ask.LINES, "again": False, "hint": None,
                                              "outcome": {"differ": "patchy", "unsure": "unsure"}.get(said)}),
                   keep=(LookSeen(kind=Kind.PLAINEST, answer=said), *untrue))


def _lines(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    fault = _fault(sitting, Ask.LINES_FIX) if answer.choice == "glow" else None
    if fault is not None:
        return Outcome(fault)
    said = answer.choice if answer.choice in ("clean", "glow") else "unsure"
    return Outcome(None, keep=(LookSeen(kind=Kind.LINES, answer=said),),
                   ended=sitting.outcome or {"clean": "done", "glow": "glows"}.get(said, "unsure"))


def _whites(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """White that merges is Contrast's, a color that merges Color's: each is turned once."""
    fix = {"not-white": Ask.CONTRAST_FIX, "not-colour": Ask.COLOUR_FIX}.get(answer.choice)
    fault = None if fix is None else _fault(sitting, fix)
    if fault is not None:
        return Outcome(fault)
    enough = reference.WHITE_ENOUGH
    lightest = {"all": (enough,) * 4, "not-colour": (enough, None, None, None)}.get(answer.choice, (None,) * 4)
    unsure = answer.choice == "cant-tell"
    return Outcome(None, keep=(WhiteSeen(lightest=lightest, unsure=unsure),),  # type: ignore[arg-type]
                   ended="unsure" if unsure else "done" if fix is None else "white-clips")


def _paper(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """The TV's own light against paper, by the remote alone. Then its darkest squares once more: they show only
    as far as its light lets them. And whether it holds still at that light."""
    said = "unsure" if answer.choice == "cant-tell" else answer.choice
    return Outcome(sitting.model_copy(update={"ask": Ask.DARK, "outcome": None if said == "same" else said}),
                   keep=(LookSeen(kind=Kind.BRIGHTNESS, answer=said),))


def _dark(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    fault = _fault(sitting, Ask.DARK_FIX) if answer.choice == "none" else None
    if fault is not None:
        return Outcome(fault)
    seen = BlackSeen(first=reference.DARK_ENOUGH if answer.choice == "yes" else None, signal_range=known.house.signal_range,
                     unsure=answer.choice == "cant-tell")
    return Outcome(_worse(sitting, "dark-lost" if answer.choice == "none" else None).model_copy(
        update={"ask": Ask.HOLDS, "hint": None, "phase_at": known.house.now}), keep=(seen,))


def _worse(sitting: Sitting, outcome: str | None) -> Sitting:
    """The tool ends by the first fault it found; one that could not be told gives way to a later one."""
    first = outcome if sitting.outcome in (None, "unsure") and outcome is not None else sitting.outcome
    return sitting.model_copy(update={"outcome": first})


def _holds(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """Does it hold? ends with it, after its settings were turned. Brightness looks once more, since a TV may dim at
    one light and not at another: then the TV's settings are as they stay, and worth a photo."""
    said = {"same": "yes", "changed": "no"}.get(answer.choice, "unsure")
    keep = (LookSeen(kind=Kind.STEADY, answer=said),)
    ended = {"no": "drifts", "unsure": "unsure"}.get(said)
    if sitting.tool is ToolId.HOLDS:
        return Outcome(None, keep=keep, ended=ended or "done")
    return Outcome(_worse(sitting, ended).model_copy(update={"ask": Ask.PHOTO, "dark": False}), keep=keep)


# -- the grey squares --

def _greys(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice in ("lighter", "darker"):
        return Outcome(_square(sitting, 0), keep=(GreysSeen(answer="some"),))
    return Outcome(None, keep=(GreysSeen(answer="none" if answer.choice == "none" else "unsure"),),
                   ended="done" if answer.choice == "none" else "unsure")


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


def _square(sitting: Sitting, row: int) -> Sitting:
    sitting = sitting.model_copy(update={"ask": Ask.SQUARE, "row": row, "greys": sitting.greys if row else (), "hint": None})
    return sitting.model_copy(update={"pad": opened_grey(_pattern(sitting)[2])})


def _squares(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    assert sitting.pad is not None
    pad = gone(sitting.pad) if answer.choice == "gone" else pressed(sitting.pad, brighter=answer.choice == "lighter")
    if pad.kept is None:
        return Outcome(sitting.model_copy(update={"pad": pad}))
    found = STARTING.drive(pad.kept)
    if sitting.row == CROSS_ROW:
        two = sitting.greys[CROSS_AFTER]
        light_here, light_there = STARTING.light(found) / drawings.CROSS[2], STARTING.light(two[0]) / two[1]
        if abs(light_here / light_there - 1) > CROSS_LIMIT:
            return Outcome(None, keep=(GreysSeen(answer="untrue"),), ended="patchy")
        return Outcome(_square(sitting, CROSS_AFTER + 1))
    sitting = sitting.model_copy(update={"greys": (*sitting.greys, (found, _pattern(sitting)[2]))})
    if sitting.row == CROSS_AFTER:
        return Outcome(_square(sitting, CROSS_ROW))
    if sitting.row + 1 < len(drawings.SQUARES):
        return Outcome(_square(sitting, sitting.row + 1))
    return Outcome(sitting.model_copy(update={"ask": Ask.COMES_BACK, "pad": None}),
                   keep=(GreysSeen(answer="matched", points=sitting.greys),))


def _comes_back(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """A square that comes back is asked once more; twice, the display does not hold still for it."""
    if answer.choice == "yes" and not sitting.returned:
        return Outcome(_square(sitting, 0).model_copy(update={"hint": "came-back", "returned": True}), undo=True)
    if answer.choice == "yes":
        return Outcome(None, keep=(GreysSeen(answer="untrue"),), undo=True, ended="patchy")
    return Outcome(None, ended="done")


# -- cards --

def _reaches(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """Ticked lights reach; an unticked one that is on does not. A light that is off was not judged."""
    ticked = tuple(light for light in answer.lights if light in known.house.lights)
    here = [light for light in known.house.lights.values() if not light.fixed and not light.measured]
    not_reach = tuple(light.light for light in here if light.on and light.light not in ticked)
    return Outcome(_hang(sitting, (1,)), keep=(ReachesSeen(reach=ticked, not_reach=not_reach),))


def _hang(sitting: Sitting, hung: tuple[int, ...]) -> Sitting:
    return sitting.model_copy(update={"ask": Ask.HANG, "hung": hung, "hint": None, "pad": None, "draft": ()})


def _hung(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """The cards hang (on the mat, when it hides the box: the box is only where they go)."""
    if sitting.tool is ToolId.LAMPS:
        reach = {light.light: 0.0 for light in reaching(known.house)}
        return Outcome(sitting.model_copy(update={"ask": Ask.ALL_OFF, "lamps": reach}))
    if sitting.tool is ToolId.BRIGHTNESS:       # the remote is about to change the TV's light: a new state first
        fresh = known.state.reason == "first" or known.state.matched
        return Outcome(sitting.model_copy(update={"ask": Ask.PAPER}), keep=(StateSeen(reason="light"),) if fresh else ())
    if sitting.tool is ToolId.HOLDS:
        return Outcome(sitting.model_copy(update={"ask": Ask.HOLDS_FIX, "fixed": (Ask.HOLDS_FIX,), "phase_at": known.house.now}))
    if sitting.tool is ToolId.DAYLIGHT:
        light = modelled_light(known.house) or next(
            (one.light for one in known.house.lights.values() if one.measured), None)
        return Outcome(_match(sitting, Kind.DAYLIGHT, known, light=light))
    lamps = _known_lamps(known)
    here = {light.light for light in reaching(known.house) if light.on}
    if _can_tie(known) and here != {light for light, level in lamps.items() if level > 0}:
        return Outcome(_match(sitting, Kind.ANCHOR, known, lamps=lamps))    # the room has light nobody matched: first without it
    return Outcome(_match(sitting, Kind.ROOM, known))


def _known_lamps(known: Facts) -> dict[RoomLightId, float]:
    """The lamps a tie to the old display state is made under: those on now whose light is known, as they
    are; with none on, one that was matched, at full."""
    rooms = [match for match in known.house.matches if isinstance(match.seen, CardSeen) and match.kind is Kind.ROOM]
    changed = {} if known.worked is None else known.worked.changed
    last = () if not rooms else (lit.light for lit in rooms[-1].seen.lights)  # type: ignore[union-attr]
    sized = {*known.matched, *(light for light in last if changed.get(light, 0.0) < rooms[-1].at)}
    lamps = {light.light: (light.level or 0.0) if light.on and light.light in sized else 0.0
             for light in reaching(known.house)}
    if not any(lamps.values()):
        here = [light for light in lamps if light in known.matched] or [light for light in lamps if light in sized]
        lamps |= dict.fromkeys(here[:1], 1.0)
    return lamps


def _match(sitting: Sitting, kind: Kind, known: Facts, *, light: RoomLightId | None = None, low: bool = False,
           lamps: dict[RoomLightId, float] | None = None, card: int = 1) -> Sitting:
    """A card match opens at card `card`, its paper lit as the lights are thought to light it."""
    if lamps != sitting.lamps:
        sitting = sitting.model_copy(update={"switched": ()})
    sitting = sitting.model_copy(update={
        "ask": Ask.PAD, "kind": kind, "light": light, "low": low, "card": card, "lamps": lamps, "draft": (),
        "closeness": None, "colour_step": COLOUR_STEP, "colour_last": None, "colour_asks": 0, "hint": None,
        "under": None})
    expected = _expected(sitting, known, card)
    shine = luminance(expected)
    colour = (1.0, 1.0, 1.0) if shine <= 0 else tuple(channel / shine for channel in expected)
    sitting = sitting.model_copy(update={"colour": colour})
    if kind is Kind.ROOM and not known.state.matched and _light_set(known):
        shine = reference.PAPER_LIGHT * luminance(light_of((DRIVE_MAX,) * 3, known.state, known.glass))
    top, bottom = _top(sitting, known), _bottom(known)
    pad = Pad(value=DAYLIGHT_START * top, top=top, bottom=bottom) if kind is Kind.DAYLIGHT else pad_opened(
        shine if shine > 0 else top / 3, top, bottom=bottom)
    return sitting.model_copy(update={"pad": pad})


def _light_set(known: Facts) -> bool:
    """The TV's own light was turned until the reference grey was as light as this room's paper."""
    here = max((match.display_state for match in known.house.matches), default=0)
    return any(isinstance(match.seen, LookSeen) and match.kind is Kind.BRIGHTNESS and match.seen.answer == "same"
               and match.display_state == here for match in known.house.matches)


def _top(sitting: Sitting, known: Facts) -> float:
    """The brightest paper of this colour the screen can show, lux: its strongest channel at full."""
    full = light_of((DRIVE_MAX,) * 3, known.state, known.glass)[0]
    return full / max(sitting.colour)


def _bottom(known: Facts) -> float:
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
        reach = {light.light for light in reaching(house)}
        out = [lit for lit in out if lit.measured or lit.light in reach]
    return tuple(out)


def _expected(sitting: Sitting, known: Facts, card: int) -> Linear:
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


def _drawn(sitting: Sitting, known: Facts) -> CardDrive:
    place = drawings.cards(known.house.screen)[sitting.card]
    drive = drive_of(paper_light(sitting), known.state, known.glass)
    red, green, blue = (round(value * DRIVE_MAX) for value in drive)
    return CardDrive(card=sitting.card, drive=(red, green, blue), across_mm=place.across_mm, up_mm=place.up_mm)


def _pad(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    assert sitting.pad is not None
    pad = enough(sitting.pad) if answer.choice == "close-enough" else pressed(
        sitting.pad, brighter=answer.choice == "brighter")
    if pad.kept is None:
        return Outcome(sitting.model_copy(update={"pad": pad, "hint": None if sitting.before is None else sitting.hint}))
    sitting = sitting.model_copy(update={"pad": pad, "hint": None, "before": None})
    if sitting.closeness is None or pad.closeness is not Closeness.CLOSE:
        sitting = sitting.model_copy(update={"closeness": pad.closeness})
    if sitting.card == 1 and _asks_colour(sitting, known):
        return Outcome(sitting.model_copy(update={"ask": Ask.COLOUR}))
    return _seen_at(sitting, known)


def _asks_colour(sitting: Sitting, known: Facts) -> bool:
    """The room as it is, daylight, and the first lamp of each kind of bulb; never a dim second match, a
    check, or a match the screen could not reach."""
    if sitting.low or sitting.closeness is Closeness.BEYOND:
        return False
    if sitting.kind in (Kind.ROOM, Kind.DAYLIGHT):
        return sitting.tool is not ToolId.LAMPS
    if sitting.kind is not Kind.LIGHT or sitting.light is None:
        return False
    bulb = known.house.lights[sitting.light].bulb
    return not any(isinstance(match.seen, CardSeen) and match.seen.coloured and match.kind is Kind.LIGHT
                   and any(lit.bulb == bulb for lit in match.seen.lights) for match in known.house.matches)


def _colour(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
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


def _seen_at(sitting: Sitting, known: Facts) -> Outcome:
    """The card's match is made: the next card, or the match is kept."""
    sitting = sitting.model_copy(update={"draft": (*sitting.draft, _drawn(sitting, known))})
    return _other_card(sitting, known)


def _other_card(sitting: Sitting, known: Facts) -> Outcome:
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


def _compare(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice == "same":
        return _seen_at(sitting, known)
    assert sitting.pad is not None and sitting.pad.kept is not None
    brighter = answer.choice == "card"
    value = min(sitting.pad.top, sitting.pad.kept / SHORT_START if brighter else sitting.pad.kept * SHORT_START)
    pad = Pad(value=value, top=sitting.pad.top, bottom=sitting.pad.bottom, step=.2, direction=1 if brighter else -1)
    return Outcome(sitting.model_copy(update={"ask": Ask.PAD, "pad": pad}))


def _kept(sitting: Sitting, known: Facts) -> Outcome:
    """The card match goes to the store, and the part goes on."""
    assert sitting.kind is not None
    seen = CardSeen(kind=sitting.kind, cards=sitting.draft,  # type: ignore[arg-type]
                    closeness=sitting.closeness or Closeness.CLOSE, lights=lit_lights(sitting, known.house),
                    light=sitting.light, low=sitting.low, coloured=sitting.colour_asks > 0, direction=sitting.direction,
                    sun=known.house.sun)
    after = _with(known, seen)
    room = sitting.tool is ToolId.ROOM
    if not after.tied and (room or (sitting.kind is Kind.ROOM and not _can_tie(known))):
        seen = seen.model_copy(update={"fresh": True})      # no light known from before was there: it starts over
        after = _with(known, seen)
    # The first match after the TV was set, whatever tool makes it: Photo Wall's own contrast, gamma and color
    # temperature go back to neutral.
    neutral = known.state.reason != "first" and not known.state.matched
    if sitting.tool is ToolId.LAMPS:
        return replace(_light_kept(sitting, seen, after), neutral=neutral)
    if sitting.kind is Kind.ANCHOR:
        return Outcome(_match(sitting, Kind.ROOM, after), keep=(seen,), neutral=neutral)
    return Outcome(None, keep=(seen,), ended=_verdict(sitting, after), neutral=neutral)


def _with(known: Facts, seen: Seen) -> Facts:
    """The facts once `seen` is kept."""
    house = known.house
    match = _match_of(seen, house)
    return facts(replace(house, matches=(*house.matches, match)))


def _match_of(seen: Seen, house: House) -> Match:
    return Match(UUID(int=0), house.now + 1e-3, max((one.display_state for one in house.matches), default=0), seen)


def _verdict(sitting: Sitting, after: Facts) -> str:
    """How a check came out, as the word the console explains."""
    worked = after.worked
    if worked is None or sitting.kind is Kind.DAYLIGHT:
        return "sample"
    if sitting.closeness is Closeness.BEYOND:
        light = [match.seen.answer for match in after.house.matches if match.kind is Kind.BRIGHTNESS and isinstance(match.seen, LookSeen)]
        return "highest" if light and light[-1] == "highest" else "beyond"
    if sitting.kind is Kind.ROOM and worked.room is not None and worked.room.failed:
        return "off"
    if sitting.closeness is Closeness.ROUGH:
        return "rough"
    return "done" if sitting.kind is not Kind.ROOM or worked.room is None else "matches"


# -- each light --

def _all_off(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice == "yes":
        return Outcome(_match(sitting, Kind.REST, known, lamps=sitting.lamps))
    none = CardSeen(kind=Kind.REST, cards=(), closeness=Closeness.CLOSE, lights=())
    turned = _turn_to(sitting, sitting.queue, _with(known, none))
    return replace(turned, keep=(none, *turned.keep))


def _turn_to(sitting: Sitting, queue: tuple[RoomLightId, ...], known: Facts) -> Outcome:
    """The next light by itself, or the end of the lights: together, then the room again."""
    queue = tuple(light for light in queue if light in known.house.lights)
    if queue:
        lamps = {light.light: 1.0 if light.light == queue[0] else 0.0 for light in reaching(known.house)}
        return Outcome(sitting.model_copy(update={
            "ask": Ask.WHERE, "kind": Kind.LIGHT, "light": queue[0], "queue": queue[1:], "lamps": lamps, "low": False,
            "direction": None, "joined": (), "switched": (), "pad": None, "draft": (), "hint": None}))
    return _room_again(sitting, known)


def _room_again(sitting: Sitting, known: Facts) -> Outcome:
    """The lamps go back to what drove them, and the room as it then is is matched."""
    return Outcome(_match(sitting, Kind.ROOM, known, lamps=None))


def _where(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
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


def _light_kept(sitting: Sitting, seen: CardSeen, after: Facts) -> Outcome:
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


def _untrue_greys(known: Facts) -> bool:
    """The first together match sets this display's curve, so it can't fail against it."""
    return known.state.greys == "untrue" and known.state.unchecked


def _greys_answered_for(known: Facts) -> bool:
    """The greys were looked at again after lights together did not add up: they are not the reason."""
    together = [match.at for match in known.house.matches if match.kind is Kind.TOGETHER]
    greys = [match.at for match in known.house.matches if match.kind is Kind.GREYS]
    return bool(together and greys) and greys[-1] > together[0]


def _low_level(sitting: Sitting, known: Facts) -> float | None:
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


def _next(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    return _next_light(sitting, known)


def _next_light(sitting: Sitting, known: Facts) -> Outcome:
    """The together check when it is due (after the third matched light and after the last), then the
    next light."""
    matched = [light for light in reaching(known.house) if light.light in known.matched]
    last = not sitting.queue
    due = len(matched) >= 2 and (last or (len(matched) >= TOGETHER_AT and not sitting.checked))
    if due and sitting.kind is not Kind.TOGETHER:
        on = {light.light: 1.0 if light.light in known.matched else 0.0 for light in reaching(known.house)}
        return Outcome(_match(sitting, Kind.TOGETHER, known, lamps=on))
    return _turn_to(sitting, sitting.queue, known)


# -- looking --

def _trimmed(sitting: Sitting, known: Facts, **steps: int) -> Outcome:
    """One small step from where the picture stands; at its end, the same step says so."""
    now = TrimSeen() if known.worked is None or known.worked.trim is None else known.worked.trim
    moved = {name: getattr(now, name) + step for name, step in steps.items()}
    if any(abs(value) > TRIM_MAX for value in moved.values()) or not can_trim(known.worked, known.house.software, **steps):
        return Outcome(sitting.model_copy(update={"hint": AT_LIMIT}))
    return Outcome(sitting.model_copy(update={"hint": None}), keep=(now.model_copy(update=moved),))


def _shadows(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice == "right":
        return Outcome(None, keep=(LookSeen(kind=Kind.SHADOWS, answer="right"),), ended="done")
    return _trimmed(sitting, known, shadows=1 if answer.choice == "lighter" else -1)


def _difference(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if answer.choice == "swap":
        plain = _plain_lux(sitting, known) if sitting.plain_lux is None else None
        return Outcome(sitting.model_copy(update={"plain_lux": plain, "hint": None}))
    if answer.choice in ("good", "more"):
        return Outcome(None, keep=(LookSeen(kind=Kind.DIFFERENCE, answer="right"),),
                       ended="done" if answer.choice == "good" else "fine-tune")
    steps = {"dimmer": {"brighter": -1}, "brighter": {"brighter": 1}, "cooler": {"warmer": -1}, "warmer": {"warmer": 1}}
    return _trimmed(sitting, known, **steps[answer.choice])


def _plain_lux(sitting: Sitting, known: Facts) -> float:
    """The matched light under which white paper in this room is as bright as the TV goes."""
    light = _expected(sitting.model_copy(update={"kind": Kind.ROOM}), known, 1)
    return max(MATCHED_LUX_MIN, min(known.state.matched_lux, max(light)))


def _glass(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    seen = LookSeen(kind=Kind.GLASS, answer={"yes": "yes", "no": "no"}.get(answer.choice, "unsure"))
    there = answer.choice == "yes"
    return Outcome(sitting.model_copy(update={"ask": Ask.EVEN, "hint": "reflects" if there else None, "found": there}), keep=(seen,))


def _even(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    there = answer.choice == "uneven"
    return Outcome(sitting.model_copy(update={"ask": Ask.ANGLE, "hint": "uneven" if there else None,
                                              "found": sitting.found or there}))


def _angle(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    fades = answer.choice == "fades"
    return Outcome(None, keep=(LookSeen(kind=Kind.SEAT, answer="seen" if sitting.found or fades else "clear"),),
                   ended="fades" if fades else "done")


def _changed(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    """The TV: its looks and one card match are due. A lamp: that lamp and the room. The card or the seat:
    the room."""
    if answer.choice == "lamp":
        return Outcome(sitting.model_copy(update={"ask": Ask.WHICH_LAMP}))
    if answer.choice == "seat":
        return Outcome(None, keep=(ChangedSeen(),), ended="changed-seat")
    return Outcome(None, keep=(StateSeen(reason="mode"),), ended="changed-tv")


def _which_lamp(sitting: Sitting, answer: Answer, known: Facts) -> Outcome:
    if len(answer.lights) != 1 or answer.lights[0] not in known.house.lights:
        raise SetupRefused("not_an_answer")
    return Outcome(None, keep=(ChangedSeen(light=answer.lights[0]),), ended="changed-lamp")


_STEPS: Final[dict[Ask, Callable[[Sitting, Answer, Facts], Outcome]]] = {
    Ask.FIRST: _first, Ask.SETTINGS: _settings, Ask.TV_CHANGED: _tv_changed, Ask.PHOTO: _photo, Ask.BLACK: _black,
    Ask.BLACK_STILL: _black_still, Ask.BAND: _band, Ask.LINES: _lines, Ask.WHITE: _whites, Ask.PAPER: _paper,
    Ask.DARK: _dark, Ask.HOLDS: _holds, **dict.fromkeys(_LOOK_OF, _fixed),
    Ask.REACHES: _reaches, Ask.HANG: _hung, Ask.PAD: _pad, Ask.COLOUR: _colour, Ask.GREYS: _greys, Ask.SQUARE: _squares,
    Ask.COMES_BACK: _comes_back, Ask.ALL_OFF: _all_off, Ask.WHERE: _where, Ask.COMPARE: _compare, Ask.NEXT: _next,
    Ask.SHADOWS: _shadows, Ask.DIFFERENCE: _difference, Ask.GLASS: _glass, Ask.EVEN: _even, Ask.ANGLE: _angle,
    Ask.CHANGED: _changed, Ask.WHICH_LAMP: _which_lamp,
}


# ---- Again, Skip and Undo ----

def can_restart(sitting: Sitting) -> bool:
    """There is a match under way to begin again."""
    return sitting.ask is Ask.SQUARE or (sitting.ask in (Ask.PAD, Ask.COLOUR, Ask.COMPARE) and sitting.kind is not None)


def can_skip(sitting: Sitting) -> bool:
    """One lamp, or a check among the lamps, can be left for another evening."""
    return sitting.tool is ToolId.LAMPS and sitting.kind is not None and sitting.kind is not Kind.ROOM


def _restarted(sitting: Sitting, known: Facts) -> Sitting:
    """The match being made, from its start."""
    if not can_restart(sitting):
        raise SetupRefused("not_an_answer")
    return _square(sitting, 0) if sitting.ask is Ask.SQUARE else _match_again(sitting, known)


def _match_again(sitting: Sitting, known: Facts) -> Sitting:
    """The card match being made, from its first card."""
    assert sitting.kind is not None
    again = _match(sitting, sitting.kind, known, light=sitting.light, low=sitting.low, lamps=sitting.lamps)
    return again.model_copy(update={"direction": sitting.direction, "joined": sitting.joined})


def _undone(sitting: Sitting, house: House) -> Outcome:
    """The light just kept is withdrawn (its low match with it) and matched again."""
    if sitting.ask is not Ask.NEXT or sitting.light is None:
        raise SetupRefused("not_an_answer")
    turned = _turn_to(sitting, (sitting.light, *sitting.queue), facts(house))
    return replace(turned, undo=True)


# ---- What the Frame shows ----

def drawing_of(sitting: Sitting, house: House) -> Drawing | None:
    """The sitting's picture; None: the Frame's own (photos). A tool of the TV has its reference picture up from
    its first step to its last, drawn before anything Photo Wall knows is looked at."""
    screen, ask = house.screen, sitting.ask
    if TOOLS[sitting.tool].group == "tv":
        return reference.picture(sitting.tool, step_of(sitting), screen, dark=sitting.dark)
    if STEPS[step_of(sitting)].parts is None:
        return None
    known = facts(house)
    if ask in (Ask.GREYS, Ask.COMES_BACK):
        return drawings.glance(screen, known.state.curve)
    if ask in (Ask.EVEN, Ask.ANGLE):
        return drawings.even(screen)
    if ask is Ask.SQUARE:
        assert sitting.pad is not None
        fill, code, _ = _pattern(sitting)
        return drawings.square(screen, fill, code, STARTING.drive(sitting.pad.value))
    if ask is Ask.HANG:
        return drawings.card_boxes(screen, sitting.hung)
    if ask in (Ask.ALL_OFF, Ask.NEXT, Ask.GLASS) or (ask is Ask.WHERE and sitting.kind is not Kind.DAYLIGHT):
        return drawings.black(screen)
    drive = drive_of(paper_light(sitting), known.state, known.glass)
    return drawings.paper(screen, drive, sitting.hung, sitting.card)


def refreshed(sitting: Sitting, now: float) -> Sitting:
    """The sitting as time alone changes it: while it is looked at whether the TV holds its light, and while the
    settings behind that are turned, the picture round the card turns dark and back every STEADY_SECONDS."""
    if sitting.ask in (Ask.HOLDS, Ask.HOLDS_FIX) and now - sitting.phase_at >= STEADY_SECONDS:
        return sitting.model_copy(update={"dark": not sitting.dark, "phase_at": now})
    return sitting


__all__ = ["Answer", "LampMoved", "Outcome", "SetupRefused", "Sitting", "answered", "as_asked", "can_restart", "can_skip", "drawing_of", "lit_lights", "not_following", "opened",
           "refreshed", "step_of"]
