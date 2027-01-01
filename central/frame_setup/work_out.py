"""The values a Frame draws with, worked out from what was seen (decision 0048 §6). Pure.

Always from every standing match, never from a value this module worked out before: the first display
state holds what the Frame drew with when setup began, a typed row what was changed by hand since.

With m the state's matched light, c its curve, B the panel's black and g the glass, a card match says
the light on the card is E = m (B + (1 - B) c(d)) / (1 - g / SHEET_WHITENESS), a channel each: the
inverse of what the Player draws for white paper (player/geometry.py `paper_signal`).

- **A lamp's strength** is its own match at card 1 less the rest; its **fall** the gentlest close
  light through its three cards, or a far light (or a wash) when they agree within EVEN.
- **Its dimming** is a power through its two levels, shared by its kind of bulb and by every Frame (the
  newest finding wins: a bulb dims the same wherever it is seen); a metered response comes first.
- **Its colour shift** is its own answer, else its kind of bulb's, else the middle of the Frame's.
- **Lamps not matched** share what the room match leaves over, by stated level.
- **The light the house can't switch** (the rest) is the house's fixed light.
- **A new display state** keeps the old values until a card match ties it: by light known from before, or,
  with none known, by taking the lamps for an ordinary evening's (EVENING_LUX). Only their ratio is seen by
  eye; the guess matters to daylight alone, and a match by day replaces it.
- **A TV that dims by itself** (`drifts`): its matches count; the page says they may drift.
- **A trim** is small steps on top of all that, judged on a photo; a newer match of the room ends the
  brightness and the colour it took off.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from statistics import median
from typing import Final

from central.frame_setup.curve import STARTING, GreyCurve, correction_for, fitted
from central.frame_setup.model import (
    ACROSS,
    CHECK_LIMIT,
    CardDrive,
    CardSeen,
    ChangedSeen,
    Dimming,
    GreysSeen,
    Kind,
    LitLight,
    LookSeen,
    Match,
    StateSeen,
    TrimSeen,
    TypedSeen,
    reach_said,
)
from central.frame_setup.pad import Closeness
from contracts.display_correction import DisplayCorrection
from contracts.drawing import DRIVE_MAX
from contracts.frame_lighting import (
    AT_FULL,
    CLOSE_REACH_MM,
    FRAME_LIGHTS_MAX,
    SHEET_WHITENESS,
    TINT_MAX,
    TINT_MIN,
    AtFull,
    AtReading,
    CloseLight,
    FarLight,
    FrameLight,
    Reference,
    Tint,
    WashLight,
)
from contracts.light_physics import Linear, close_share, luminance, turned
from contracts.node_picture import (
    GAMMA_TENTHS_MAX,
    GAMMA_TENTHS_MIN,
    KELVIN_MAX,
    KELVIN_MIN,
    MATCHED_LUX_MAX,
    MATCHED_LUX_MIN,
    DisplayLight,
    SoftwarePicture,
)
from contracts.room_light import LUX_MAX, RoomLightId

EVEN: Final = 0.08                      # cards this alike: the light falls evenly
GLASS_SEEN: Final = 0.015               # the glass's reflection once a person sees lamps or windows in it
EVENING_LUX: Final = 60.0               # the light on a card in a living room in the evening
TRIM_LIGHT: Final = 2 ** 0.125          # one step of a trim: an eighth of a stop
TRIM_KELVIN: Final = 200                # of its colour temperature
TRIM_GAMMA: Final = 1                   # of its shadows, in tenths of a gamma
MODELLED: Final = "modelled"            # the `bulb` of the daylight no Sensor measures
MODEL_LUX: Final = 1000.0               # its strength and its reading: one for one
DIMMING_MIN: Final = 0.3                # share of light = level ^ dimming
DIMMING_MAX: Final = 4.0
STRENGTH_MIN: Final = 0.1               # lux
LEAST_OWN: Final = 0.02                 # a lamp's own light is at least this share of what was seen
CLOSE_STEEP: Final = 45                 # a far light's angle off the wall and softness: a lamp across a room
CLOSE_SOFT: Final = 20
WIDE_BEAM: Final = (160.0, 169.0)       # a bare bulb
_SEEN_NOISE: Final = 0.05               # a card's own spread, in the logarithm
_NEARNESS: Final = 0.35                 # how much a near light must earn: a pull toward CLOSE_REACH_MM
_PLACES: Final = 24


@dataclass(frozen=True)
class State:
    """A display state as read: its matched light, black, curve, whether the display dims by itself, and
    what is known of its greys (None: not looked at). `matched`: a card was matched in it."""
    matched_lux: float
    black: float
    curve: GreyCurve
    greys: str | None
    drifts: bool = False
    reason: str = "first"
    matched: bool = False
    tied: bool = True               # its matched light is known: the first state's, or one tied by a match
    unchecked: bool = False         # the curve was solved from one match with nothing to check it


@dataclass(frozen=True)
class Check:
    """Lights seen together against their sum: `off` is (sum / seen) - 1."""
    off: float
    at: float

    @property
    def failed(self) -> bool:
        return abs(self.off) > CHECK_LIMIT


@dataclass(frozen=True)
class LightStanding:
    """How a light of the Frame stands: matched (when, how close) or a guess; `low`: matched at a low
    level too."""
    matched_at: float | None
    closeness: Closeness | None
    low: bool


@dataclass(frozen=True)
class DaylightSeen:
    """Daylight on card 1 at a time, lux, and the sun's height and compass direction."""
    at: float
    lux: float
    sun: tuple[float, float] | None             # None: the house has no place


@dataclass(frozen=True)
class Worked:
    state: State
    display: DisplayLight
    correction: DisplayCorrection | None        # None: none
    lights: tuple[FrameLight, ...]
    standing: Mapping[RoomLightId, LightStanding]
    tint: Tint | None                           # what an unmatched light's colour is taken to shift by
    dimming: Mapping[str, float]                # by kind of bulb, by eye: the power of a stated level
    rest: float | None                          # lux at card 1 with every lamp off; None: not matched
    together: Check | None
    room: Check | None
    daylight: tuple[DaylightSeen, ...]
    room_at: float | None                       # when the room was last matched
    trim: TrimSeen | None                       # what counts of the last trim; None: never trimmed
    changed: Mapping[RoomLightId | None, float] # lamps that changed since (None: the card or the seat), and when


@dataclass(frozen=True)
class _Own:
    """A lamp by itself at full, at card 1, lux; `at_cards`: relative to card 1."""
    match: Match
    seen: CardSeen
    lux: float
    at_cards: tuple[tuple[CardDrive, float], ...]
    shift: Linear | None


@dataclass
class _Solved:
    own: dict[RoomLightId, _Own] = field(default_factory=dict)
    low: set[RoomLightId] = field(default_factory=set)
    dimming: dict[str, float] = field(default_factory=dict)      # by kind of bulb: the newest finding
    found: dict[str, Dimming] = field(default_factory=dict)      # those found at this Frame
    rest: dict[int, Linear] | None = None


Responses = Mapping[RoomLightId, Callable[[float], float]]


# ---- One match as light ----

def light_of(drive: Sequence[int], state: State, glass: float) -> Linear:
    """The light on the card, rgb lux, that paper drawn at `drive` matched (module rule)."""
    scale = state.matched_lux / (1 - glass / SHEET_WHITENESS)
    r, g, b = (scale * (state.black + (1 - state.black) * state.curve.light(value / DRIVE_MAX)) for value in drive)
    return (r, g, b)


def drive_of(light: Linear, state: State, glass: float) -> Linear:
    """The drive (0..1 a channel) that draws paper under `light` (rgb lux) in `state`: `light_of`'s
    inverse, clamped to what the screen can show."""
    scale = (1 - glass / SHEET_WHITENESS) / state.matched_lux
    r, g, b = (state.curve.drive((channel * scale - state.black) / (1 - state.black)) for channel in light)
    return (r, g, b)


def share_at(view: FrameLight, across_mm: float, up_mm: float) -> float:
    """`view`'s light at a place on the wall against at the picture's centre."""
    if not isinstance(view, CloseLight):
        return 1.0
    return close_share((view.across_mm, view.up_mm, view.out_mm), (across_mm, up_mm), (0.0, 0.0),
                       (math.radians(view.inner_beam_degrees / 2), math.radians(view.outer_beam_degrees / 2)))


def _shape(cards: Sequence[tuple[CardDrive, float]], direction: int | None) -> tuple[float, float, float] | None:
    """The gentlest close light (across, up, out) through the cards' light relative to card 1, along
    `direction`; None when they agree within EVEN, or when only one card was seen."""
    if len(cards) < 2 or max(share for _, share in cards) <= (1 + EVEN) * min(share for _, share in cards):
        return None
    turn = math.radians(max(direction or 0, 0))
    toward = (0.0, 0.0) if direction in (None, ACROSS) else (math.sin(turn), math.cos(turn))
    beam = (math.radians(WIDE_BEAM[0] / 2), math.radians(WIDE_BEAM[1] / 2))
    first, *others = cards
    sides = [CLOSE_REACH_MM * (.03 ** (k / (_PLACES - 1))) for k in range(_PLACES)]     # 5 m down to 15 cm
    best, cost = None, math.inf
    for away in ([0.0] if toward == (0.0, 0.0) else [0.0, *sides]):
        for out in sides:
            place = (toward[0] * away, toward[1] * away, out)
            at_first = close_share(place, (first[0].across_mm, first[0].up_mm), (0.0, 0.0), beam)
            if at_first <= 0:
                continue
            missed = 0.0
            for card, share in others:
                here = close_share(place, (card.across_mm, card.up_mm), (0.0, 0.0), beam) / at_first
                missed += (math.log(max(here, 1e-6)) - math.log(share)) ** 2
            distance = math.hypot(away, out)
            total = missed / _SEEN_NOISE ** 2 + _NEARNESS * math.log(CLOSE_REACH_MM / distance) ** 2
            if total < cost:
                best, cost = place, total
    return best


def _view(light: RoomLightId, lux_at_card: float, reference: Reference, tint: Tint | None,
          cards: Sequence[tuple[CardDrive, float]], direction: int | None) -> FrameLight:
    """The Frame's view of a light seen at the cards: `lux_at_card` at card 1."""
    place = _shape(cards, direction)
    if place is not None:
        view = CloseLight(light=light, lux=1.0, reference=reference, tint=tint, across_mm=place[0], up_mm=place[1],
                          out_mm=place[2], inner_beam_degrees=WIDE_BEAM[0], outer_beam_degrees=WIDE_BEAM[1])
        card = cards[0][0]
        lux = lux_at_card / max(1e-3, share_at(view, card.across_mm, card.up_mm))
        return view.model_copy(update={"lux": _lux(lux)})
    if direction in (None, ACROSS):
        return WashLight(light=light, lux=_lux(lux_at_card), reference=reference, tint=tint)
    return FarLight(light=light, lux=_lux(lux_at_card), reference=reference, tint=tint, from_degrees=direction,
                    steep_degrees=CLOSE_STEEP, softness_degrees=CLOSE_SOFT)


def _lux(value: float) -> float:
    return min(LUX_MAX, max(STRENGTH_MIN, value))


# ---- Colour ----

def _shift(light: Linear, colour: Linear) -> Linear:
    """`light` over the stated `colour`, scaled so green is 1."""
    r, g, b = (max(channel, 1e-6) / max(stated, 1e-3) for channel, stated in zip(light, colour, strict=True))
    return (r / g, 1.0, b / g)


def _tint(shift: Linear | None) -> Tint | None:
    if shift is None or max(abs(channel - 1) for channel in shift) < .01:
        return None
    middle = math.sqrt(max(shift) * min(shift))
    r, g, b = (min(TINT_MAX, max(TINT_MIN, channel / middle)) for channel in shift)
    return Tint(red=r, green=g, blue=b)


def _middle(shifts: Sequence[Linear]) -> Linear | None:
    """The first lamp's until there are three, then the middle of each channel."""
    if not shifts:
        return None
    if len(shifts) < 3:
        return shifts[0]
    r, g, b = (median(shift[channel] for shift in shifts) for channel in range(3))
    return (r, g, b)


def _mixed(lights: Iterable[LitLight]) -> Linear:
    total = [0.0, 0.0, 0.0]
    for lit in lights:
        for channel in range(3):
            total[channel] += lit.level * lit.colour[channel]
    shine = luminance((total[0], total[1], total[2]))
    return (1.0, 1.0, 1.0) if shine <= 0 else (total[0] / shine, total[1] / shine, total[2] / shine)


# ---- Working out ----

class _Reader:
    """The matches with each state's facts resolved so far."""

    def __init__(self, matches: Sequence[Match], responses: Responses, dimming: Mapping[str, Dimming]) -> None:
        self.matches = sorted(matches, key=lambda match: match.at)
        self.responses = responses
        self.elsewhere = dimming
        self.states: list[State] = []
        self.glass = 0.0

    def counting(self, *kinds: Kind) -> list[tuple[Match, CardSeen]]:
        """The card matches of `kinds` whose state is read, oldest first."""
        return [(match, match.seen) for match in self.matches
                if isinstance(match.seen, CardSeen) and match.kind in kinds
                and match.display_state < len(self.states)]

    def sized(self, before: int) -> bool:
        """Whether a card match in the states before `before` says how strong the lamps are."""
        return any(isinstance(match.seen, CardSeen) and match.seen.cards and match.kind in (Kind.ROOM, Kind.LIGHT)
                   and match.display_state < before for match in self.matches)

    def at(self, match: Match, seen: CardSeen) -> dict[int, Linear]:
        state = self.states[match.display_state]
        return {card.card: light_of(card.drive, state, self.glass) for card in seen.cards}

    def share(self, lit: LitLight, solved: _Solved) -> float:
        """The share of its full light a lamp gives at its stated level."""
        level = min(1.0, lit.level)
        if lit.measured:
            return 1.0
        response = self.responses.get(lit.light)
        return level ** solved.dimming.get(lit.bulb, 1.0) if response is None else response(level)

    def solved(self) -> _Solved:
        """Each lamp by itself, the rest, and each kind of bulb's dimming."""
        out = _Solved()
        rests = self.counting(Kind.REST)
        if rests:
            out.rest = self.at(*rests[-1])
        rows = [(match, seen) for match, seen in self.counting(Kind.LIGHT) if seen.cards]

        def own(match: Match, seen: CardSeen, card: int, light: Linear) -> Linear:
            rest = (out.rest or {}).get(card, (0.0, 0.0, 0.0))
            r, g, b = (max(channel - less, LEAST_OWN * channel) / max(1, len(seen.lights))
                       for channel, less in zip(light, rest, strict=True))
            return (r, g, b)

        full: dict[RoomLightId, tuple[Match, CardSeen, LitLight]] = {}
        low: dict[RoomLightId, tuple[Match, CardSeen, LitLight]] = {}
        for match, seen in rows:
            for lit in seen.lights:
                (low if seen.low else full)[lit.light] = (match, seen, lit)
        for light, (match, seen, lit) in low.items():
            if light not in full:
                continue
            bright = full[light]
            card = seen.cards[0].card
            seen_full = self.at(bright[0], bright[1]).get(card)
            if seen_full is None or not 0 < lit.level < bright[2].level:
                continue
            ratio = (luminance(own(match, seen, card, self.at(match, seen)[card]))
                     / luminance(own(bright[0], bright[1], card, seen_full)))
            power = math.log(max(ratio, 1e-6)) / math.log(lit.level / bright[2].level)
            out.found[lit.bulb] = Dimming(min(DIMMING_MAX, max(DIMMING_MIN, power)), match.at)
            out.low.add(light)
        newest = {**self.elsewhere, **{bulb: here for bulb, here in out.found.items()
                                       if bulb not in self.elsewhere or here.at >= self.elsewhere[bulb].at}}
        out.dimming = {bulb: one.power for bulb, one in newest.items()}
        for light, (match, seen, lit) in {**low, **full}.items():
            lights = self.at(match, seen)
            alone = {card.card: own(match, seen, card.card, lights[card.card]) for card in seen.cards}
            first = seen.cards[0]
            lux = luminance(alone[first.card])
            out.own[light] = _Own(
                match, seen, lux / max(1e-3, self.share(lit, out)),
                tuple((card, luminance(alone[card.card]) / lux) for card in seen.cards),
                _shift(alone[first.card], lit.colour) if seen.coloured else None)
        return out

    def summed(self, seen: CardSeen, solved: _Solved) -> tuple[float, list[LitLight]]:
        """What the matched lights and the rest should give at card 1, and the lamps on that are not
        matched."""
        total, unmatched = 0.0, []
        for lit in seen.lights:
            if lit.measured:
                continue                    # a Sensor's reading holds every light on it: it is no lamp
            own = solved.own.get(lit.light)
            if own is None:
                unmatched.append(lit)
            else:
                total += own.lux * self.share(lit, solved)
        if solved.rest:
            total += luminance(next(iter(solved.rest.values())))
        return total, unmatched


def _states(reader: _Reader) -> None:
    """Every display state's facts, in order: a later state's matched light follows from its anchor
    match and the lights matched before it."""
    openings = [match for match in reader.matches if isinstance(match.seen, StateSeen)]
    for index, opening in enumerate(openings):
        assert isinstance(opening.seen, StateSeen)
        before = reader.states[-1] if reader.states else None
        here = [match for match in reader.matches if match.display_state == index]
        greys = [match.seen for match in here if isinstance(match.seen, GreysSeen) and match.seen.answer != "unsure"]
        steady = [match.seen for match in here if isinstance(match.seen, LookSeen) and match.kind is Kind.STEADY
                  and match.seen.answer != "unsure"]
        curve = STARTING if before is None else before.curve
        for looked in greys:
            if looked.answer == "untrue" and (before is None or before.greys != "untrue"):
                curve = STARTING                # still untrue: the curve the lamps gave stands; "none": so does this one
            elif looked.answer == "matched":
                curve = fitted(looked.points)
        lux = opening.seen.matched_lux if before is None else before.matched_lux
        black = opening.seen.black if before is None else before.black
        reader.states.append(State(
            matched_lux=MATCHED_LUX_MAX if lux is None else lux, black=0.0 if black is None else black, curve=curve,
            drifts=steady[-1].answer == "no" if steady else before is not None and opening.seen.reason in ("light", "tone") and before.drifts,
            reason=opening.seen.reason, matched=any(isinstance(match.seen, CardSeen) and match.seen.cards for match in here),
            greys=greys[-1].answer if greys else None if before is None else before.greys, tied=before is None or not reader.sized(index),
            unchecked=before is not None and before.unchecked and curve is before.curve))
        if reader.states[-1].greys == "untrue":
            _solve_curve(reader, index)
        if before is not None and not reader.states[-1].tied:
            _anchor(reader, index)
        if before is not None and (not reader.states[-1].tied or not reader.sized(index)):
            _evening(reader, index)


def _solve_curve(reader: _Reader, index: int) -> None:
    """Fine patterns can't be read here: the power that makes the lights matched alone add up to the
    first together match."""
    checks = [row for row in reader.counting(Kind.TOGETHER) if row[0].display_state == index and row[1].cards]
    if not checks:
        return
    match, seen = checks[0]
    start = reader.states[index]

    def off(power: float) -> float:
        reader.states[index] = replace(start, curve=GreyCurve(power))
        total, _ = reader.summed(seen, reader.solved())
        light = luminance(reader.at(match, seen)[seen.cards[0].card])
        return abs(math.log(max(total, 1e-6) / max(light, 1e-6)))

    best = min((1.6 + .05 * step for step in range(29)), key=off)
    reader.states[index] = replace(start, curve=GreyCurve(best), unchecked=len(checks) < 2)


def _evening(reader: _Reader, index: int) -> None:
    """No light known from before this state was there to tie it: its first match of the room is an ordinary
    evening's light, and the display no brighter than it was."""
    first = not reader.sized(index)
    rooms = [row for row in reader.counting(Kind.ROOM, Kind.ANCHOR) if row[0].display_state == index and row[1].cards
             and (row[1].fresh or (first and row[0].kind is Kind.ROOM))]
    if not rooms:
        return
    state = reader.states[index]
    share = luminance(light_of(rooms[0][1].cards[0].drive, replace(state, matched_lux=1.0), reader.glass))
    reader.states[index] = replace(state, matched_lux=min(state.matched_lux, max(MATCHED_LUX_MIN, EVENING_LUX / share)), tied=True)


def _anchor(reader: _Reader, index: int) -> None:
    """The state tied by light known from before it: the newest match made for that, else the first of the
    room under such lamps alone (a later one is checked against it)."""
    anchors, rooms = ([row for row in reader.counting(kind) if row[0].display_state == index and row[1].cards and not row[1].fresh]
                      for kind in (Kind.ANCHOR, Kind.ROOM))
    for match, seen in (*reversed(anchors), *rooms):
        known, unmatched = _known(reader, seen, before=index)
        if known > 0 and not unmatched and not (match.kind is Kind.ROOM and _replaced(reader, seen, index)):
            break
    else:
        return
    state = reader.states[index]
    share = luminance(light_of(seen.cards[0].drive, replace(state, matched_lux=1.0), reader.glass))
    lux = min(MATCHED_LUX_MAX, max(MATCHED_LUX_MIN, known / share))
    reader.states[index] = replace(state, matched_lux=lux, tied=True)


def _replaced(reader: _Reader, seen: CardSeen, index: int) -> bool:
    """A lamp on in `seen` changed after the states before `index` last saw it: how strong it is isn't known."""
    lit = {one.light for one in seen.lights}
    last = {one.light: match.at for match, older in reader.counting(Kind.LIGHT, Kind.ROOM) if match.display_state < index
            for one in older.lights}
    return any(isinstance(match.seen, ChangedSeen) and match.seen.light in lit and match.at > last.get(match.seen.light, math.inf)
               for match in reader.matches)


def _known(reader: _Reader, seen: CardSeen, *, before: int) -> tuple[float, list[LitLight]]:
    """The light the states before `before` say is on card 1: matched lights, the rest, and what the
    room match left for the others (all of it, for a room matched with no lamp on)."""
    late, reader.states = reader.states, reader.states[:before]
    try:
        solved = reader.solved()
        total, unmatched = reader.summed(seen, solved)
        lump = _lump(reader, solved, {})
        rooms = [row for row in reader.counting(Kind.ROOM) if row[1].cards]
        if rooms and solved.rest is None and not _lamps(rooms[-1][1]):
            match, room = rooms[-1]
            total += luminance(reader.at(match, room)[room.cards[0].card])
        rest = [lit for lit in unmatched if lit.light not in lump]
        return total + sum(lump[lit.light] * reader.share(lit, solved)
                           for lit in unmatched if lit.light in lump), rest
    finally:
        reader.states = late


def _lamps(seen: CardSeen) -> list[LitLight]:
    return [lit for lit in seen.lights if not lit.measured]


def _lump(reader: _Reader, solved: _Solved, base: Mapping[RoomLightId, float]) -> dict[RoomLightId, float]:
    """Each lamp that was on in the room match and is not matched: its lux at full, the room's light
    less what is known, shared by level (and by its typed strength in `base`, where every one has
    one)."""
    rooms = [row for row in reader.counting(Kind.ROOM) if row[1].cards]
    if not rooms:
        return {}
    match, seen = rooms[-1]
    known, unmatched = reader.summed(seen, solved)
    left = max(0.0, luminance(reader.at(match, seen)[seen.cards[0].card]) - known)
    typed = all(lit.light in base for lit in unmatched)
    weights = {lit.light: base[lit.light] if typed else 1.0 for lit in unmatched}
    total = sum(weights[lit.light] * reader.share(lit, solved) for lit in unmatched)
    return {} if total <= 0 else {light: left * weight / total for light, weight in weights.items()}


def _check(reader: _Reader, kind: Kind, solved: _Solved) -> Check | None:
    """The newest `kind` match against the sum. A room with lamps not matched yet can only fail one
    way: the matched ones already account for more than was seen."""
    rows = [row for row in reader.counting(kind) if row[1].cards]
    if not rows or not solved.own:
        return None
    match, seen = rows[-1]
    total, unmatched = reader.summed(seen, solved)
    light = luminance(reader.at(match, seen)[seen.cards[0].card])
    off = total / light - 1
    if unmatched and off <= CHECK_LIMIT:
        return None
    return Check(off, match.at)


def dimming_found(matches: Sequence[Match], responses: Responses) -> dict[str, Dimming]:
    """How each kind of bulb dims as these matches, one Frame's, found it."""
    reader = _Reader(matches, responses, {})
    _states(reader)
    return reader.solved().found


def work_out(matches: Sequence[Match], *, responses: Responses, dimming: Mapping[str, Dimming],
             fixed: RoomLightId | None, modelled: RoomLightId | None) -> Worked | None:
    """Every value from the standing `matches` (module rules); None before a display state opened.
    `fixed`: the house's light nobody reports, which draws the rest; `modelled`: the daylight no Sensor
    measures, drawn once anything here was matched; `dimming`: what the other Frames' matches found."""
    reader = _Reader(matches, responses, dimming)
    first = next((match.seen for match in reader.matches if isinstance(match.seen, StateSeen)), None)
    if first is None:
        return None
    typed = [(match, match.seen) for match in reader.matches if isinstance(match.seen, TypedSeen)]
    reader.glass = first.glass or 0.0
    for match in reader.matches:            # the newest word on it: typed, or seen
        if isinstance(match.seen, TypedSeen) and match.seen.glass is not None:
            reader.glass = match.seen.glass
        elif isinstance(match.seen, LookSeen) and match.kind is Kind.GLASS and match.seen.answer != "unsure":
            reader.glass = max(first.glass or 0.0, GLASS_SEEN) if match.seen.answer == "yes" else first.glass or 0.0
    _states(reader)
    state = reader.states[-1]
    solved = reader.solved()

    # What the lights were before any match, with what was typed since.
    views: dict[RoomLightId, tuple[FrameLight, ...]] = {}
    for view in first.lights:
        views[view.light] = (*views.get(view.light, ()), view)
    typed_at: dict[RoomLightId, float] = {}
    for match, seen in typed:
        for light in seen.changed_lights:
            typed_at[light] = match.at
            views[light] = tuple(view for view in seen.lights if view.light == light)
    order = list(views)

    def put(light: RoomLightId, view: FrameLight | None, at: float) -> None:
        if typed_at.get(light, -math.inf) < at:
            views[light] = () if view is None else (view,)
            if light not in order:
                order.append(light)

    rooms = [row for row in reader.counting(Kind.ROOM) if row[1].cards]
    shifts = {light: own.shift for light, own in sorted(solved.own.items(), key=lambda item: item[1].match.at)
              if own.shift is not None}
    by_bulb = {lit.bulb: shifts[light] for light, own in solved.own.items() if light in shifts
               for lit in own.seen.lights if lit.light == light}
    middle = _middle(list(shifts.values()))
    if middle is None and rooms and rooms[-1][1].coloured:
        match, seen = rooms[-1]
        middle = _shift(reader.at(match, seen)[seen.cards[0].card], _mixed(seen.lights))

    # Lamps the room match sized but nobody matched by themselves.
    base = {light: sum(view.lux for view in kept) for light, kept in views.items() if kept}
    if rooms:
        match, seen = rooms[-1]
        lump = _lump(reader, solved, base)
        for lit in seen.lights:
            if lit.light in lump:
                old = views.get(lit.light, ())
                lux, tint = _lux(lump[lit.light]), _tint(by_bulb.get(lit.bulb, middle))
                view = old[0].model_copy(update={"lux": lux, "tint": tint}) if len(old) == 1 and isinstance(
                    old[0].reference, AtFull) else WashLight(light=lit.light, lux=lux, reference=AT_FULL, tint=tint)
                put(lit.light, view, match.at)

    for light, own in solved.own.items():
        lit = next(lit for lit in own.seen.lights if lit.light == light)
        put(light, _view(light, own.lux, AT_FULL, _tint(own.shift or by_bulb.get(lit.bulb, middle)), own.at_cards,
                         own.seen.direction), own.match.at)

    # The rest is the house's fixed light; until it is matched it counts with the lamps.
    if fixed is not None and rooms:
        match, seen = rooms[-1]
        lamps = _lamps(seen)
        rests = reader.counting(Kind.REST)
        if rests:
            rest_match, rest_seen = rests[-1]
            lux = luminance(next(iter(solved.rest.values()))) if solved.rest else 0.0
            put(fixed, None if lux < STRENGTH_MIN else WashLight(
                light=fixed, lux=_lux(lux), reference=AT_FULL,
                tint=_tint(_shift(next(iter(solved.rest.values())), (1.0, 1.0, 1.0))) if solved.rest and rest_seen.coloured
                else None), rest_match.at)
        elif lamps:
            put(fixed, None, match.at)
        else:                                       # no lamp stated on: the room is all one light
            put(fixed, WashLight(light=fixed, lux=_lux(luminance(reader.at(match, seen)[seen.cards[0].card])),
                                 reference=AT_FULL, tint=_tint(middle)), match.at)

    daylight, window = _daylight(reader, solved)
    if window is not None:
        put(window[0].light, window[0], window[1])
    if modelled is not None and (rooms or solved.own) and not views.get(modelled):
        put(modelled, WashLight(light=modelled, lux=MODEL_LUX, reference=AtReading(lux=MODEL_LUX), tint=_tint(middle)),
            math.inf if modelled not in typed_at else typed_at[modelled])

    for light, (reaches, said_at) in reach_said(reader.matches).items():
        own_match = solved.own.get(light)
        if not reaches and (own_match is None or own_match.match.at < said_at):
            put(light, None, said_at)

    lights = _strongest([view for light in order for view in views[light]], {fixed, modelled})
    standing = {light: LightStanding(None, None, False) for light in dict.fromkeys(view.light for view in lights)}
    for light, own in solved.own.items():
        if light in standing and typed_at.get(light, -math.inf) < own.match.at:
            standing[light] = LightStanding(own.match.at, own.seen.closeness, light in solved.low)

    trim = _trim(reader)
    return Worked(
        state=state, display=_display(reader, typed, trim), correction=_correction(reader, first, typed),
        lights=lights, standing=standing, tint=_tint(middle),
        dimming=solved.dimming,
        rest=None if solved.rest is None else luminance(next(iter(solved.rest.values()), (0.0, 0.0, 0.0))),
        together=_check(reader, Kind.TOGETHER, solved), room=_check(reader, Kind.ROOM, solved), daylight=daylight,
        room_at=rooms[-1][0].at if rooms else None, trim=None if trim is None else trim[1],
        changed={match.seen.light: match.at for match in reader.matches
                 if isinstance(match.seen, ChangedSeen) and not match.seen.greys})


def _trim(reader: _Reader) -> tuple[float, TrimSeen] | None:
    """The last trim and when; what it took off the brightness and the colour ends with a newer match of the
    room, which judged both, and each step with a number typed for the same thing since."""
    trims = [(match.at, match.seen) for match in reader.matches if isinstance(match.seen, TrimSeen)]
    if not trims:
        return None
    at, seen = trims[-1]
    rooms = [match.at for match in reader.matches if match.kind is Kind.ROOM]
    if rooms and rooms[-1] > at:
        seen = TrimSeen(shadows=seen.shadows)
    typed = [match.seen for match in reader.matches if isinstance(match.seen, TypedSeen) and match.at > at]
    over = {"brighter": any(one.matched_lux is not None for one in typed), "warmer": any(one.kelvin for one in typed),
            "shadows": any(one.gamma for one in typed)}
    return at, seen.model_copy(update={name: 0 for name, gone in over.items() if gone})


def _strongest(views: Sequence[FrameLight], first: set[RoomLightId | None]) -> tuple[FrameLight, ...]:
    """The FRAME_LIGHTS_MAX lights that matter most here, in their order: `first`, then the brightest."""
    if len(views) <= FRAME_LIGHTS_MAX:
        return tuple(views)
    kept = sorted(range(len(views)), key=lambda at: (views[at].light not in first, -views[at].lux))[:FRAME_LIGHTS_MAX]
    return tuple(views[at] for at in sorted(kept))


def _display(reader: _Reader, typed: Sequence[tuple[Match, TypedSeen]], trim: tuple[float, TrimSeen] | None) -> DisplayLight:
    """The matched light, black and glass in force: the newest state's, trimmed, unless typed since. White
    that stands for less light draws everything brighter."""
    state = reader.states[-1]
    found_at = max((match.at for match in reader.matches if match.kind in (Kind.STATE, Kind.ANCHOR)
                    or (match.kind is Kind.ROOM and state.reason != "first")), default=0.0)
    luxes = [(match.at, seen.matched_lux) for match, seen in typed if seen.matched_lux is not None and match.at > found_at]
    blacks = [seen.black for _, seen in typed if seen.black is not None]
    lux = luxes[-1][1] if luxes else state.matched_lux
    if trim is not None and trim[0] > (luxes[-1][0] if luxes else 0.0):
        lux = min(MATCHED_LUX_MAX, max(MATCHED_LUX_MIN, lux / TRIM_LIGHT ** trim[1].brighter))
    return DisplayLight(lux, blacks[-1] if blacks else state.black, reader.glass)


def _correction(reader: _Reader, first: StateSeen, typed: Sequence[tuple[Match, TypedSeen]]) -> DisplayCorrection | None:
    """The greys' correction, unless one was measured or typed since the greys were last looked at;
    what the Frame had when nobody looked."""
    looked = [match.at for match in reader.matches if isinstance(match.seen, GreysSeen) and match.seen.answer not in ("some", "unsure")]
    since = [seen for match, seen in typed if seen.corrected and (not looked or match.at > looked[-1])]
    if since:
        return _stored(since[-1].tone, since[-1].matrix)
    if not looked:
        return _stored(first.tone, first.matrix)
    correction = correction_for(reader.states[-1].curve)
    return None if correction.tone_is_identity else correction


def _stored(tone: tuple[tuple[int, ...], ...] | None, matrix: tuple[float, ...] | None) -> DisplayCorrection | None:
    return None if tone is None or matrix is None else DisplayCorrection(tone=tone, matrix=matrix)  # type: ignore[arg-type]


def _daylight(reader: _Reader, solved: _Solved) -> tuple[tuple[DaylightSeen, ...], tuple[FrameLight, float] | None]:
    """Every card match made by day as daylight on card 1 (the lamps on then taken off), and the
    Frame's view of the window from the newest one seen at more than one card."""
    samples, window = [], None
    for match, seen in reader.counting(Kind.DAYLIGHT):
        if not seen.cards:
            continue
        lights = reader.at(match, seen)
        known, _ = reader.summed(seen, solved)
        first = lights[seen.cards[0].card]
        lux = max(LEAST_OWN * luminance(first), luminance(first) - known)
        samples.append(DaylightSeen(match.at, lux, seen.sun))
        by_sensor = next((lit for lit in seen.lights if lit.light == seen.light), None)
        if seen.light is None or by_sensor is None or (window is not None and len(seen.cards) < 2):
            continue
        shares = tuple((card, max(LEAST_OWN, (luminance(lights[card.card]) - known) / lux)) for card in seen.cards)
        reference = AtReading(lux=MODEL_LUX if by_sensor.bulb == MODELLED else _lux(by_sensor.level))
        strength = MODEL_LUX if by_sensor.bulb == MODELLED else lux
        window = (_view(seen.light, strength, reference,
                        _tint(_shift(first, by_sensor.colour)) if seen.coloured else None, shares, seen.direction),
                  match.at)
    return tuple(samples), window


def software_trimmed(software: SoftwarePicture, was: TrimSeen | None, now: TrimSeen | None) -> SoftwarePicture:
    """Photo Wall's colour temperature and gamma moved by what a trim's steps changed: those typed by hand
    stay under them."""
    before, after = was or TrimSeen(), now or TrimSeen()
    kelvin = software.colour_temperature_kelvin - TRIM_KELVIN * (after.warmer - before.warmer)
    gamma = software.gamma_tenths - TRIM_GAMMA * (after.shadows - before.shadows)
    return replace(software, colour_temperature_kelvin=min(KELVIN_MAX, max(KELVIN_MIN, kelvin)),
                   gamma_tenths=min(GAMMA_TENTHS_MAX, max(GAMMA_TENTHS_MIN, gamma)))


def can_trim(worked: Worked | None, software: SoftwarePicture, *, brighter: int = 0, warmer: int = 0, shadows: int = 0) -> bool:
    """Whether these further steps stay within what a display and Photo Wall's settings take: a step cut short
    would not come back whole."""
    kelvin = software.colour_temperature_kelvin - TRIM_KELVIN * warmer
    lux = None if worked is None else worked.display.matched_lux / TRIM_LIGHT ** brighter
    return (KELVIN_MIN <= kelvin <= KELVIN_MAX and GAMMA_TENTHS_MIN <= software.gamma_tenths - TRIM_GAMMA * shadows <= GAMMA_TENTHS_MAX
            and (not brighter or lux is None or MATCHED_LUX_MIN <= lux <= MATCHED_LUX_MAX))


def light_at_card(worked: Worked, lights: Iterable[LitLight], card: CardDrive | tuple[float, float],
                  responses: Responses) -> Linear:
    """What the worked-out lights say falls at a place while `lights` are on, rgb lux: where a pad
    starts."""
    across, up = (card.across_mm, card.up_mm) if isinstance(card, CardDrive) else card
    total = [0.0, 0.0, 0.0]
    for lit in lights:
        response = responses.get(lit.light)
        level = min(1.0, lit.level)
        share = response(level) if response is not None else level ** worked.dimming.get(lit.bulb, 1.0)
        for view in worked.lights:
            if view.light != lit.light:
                continue
            lux = view.lux * share_at(view, across, up)
            lux *= lit.level / view.reference.lux if isinstance(view.reference, AtReading) else share
            gains = None if view.tint is None else (view.tint.red, view.tint.green, view.tint.blue)
            for channel, value in enumerate(turned(lit.colour, gains)):
                total[channel] += lux * value
    return (total[0], total[1], total[2])


__all__ = ["EVEN", "EVENING_LUX", "GLASS_SEEN", "MODELLED", "MODEL_LUX", "Check", "DaylightSeen", "LightStanding",
           "State", "Worked", "dimming_found", "drive_of", "light_at_card", "light_of", "share_at",
           "software_trimmed", "work_out"]
