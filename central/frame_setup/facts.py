"""What a Frame's standing matches say, read once a step: the values (work_out.py), and how each tool
stands. Pure. A tool is out of date by what the working out knows (a display state no match ties, a look made
before the TV changed, a lamp said to have changed), never by a list of which tool rests on which."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final, Literal

from central.frame_setup.curve import STARTING
from central.frame_setup.model import (
    LOOKS_DUE,
    BlackSeen,
    CardSeen,
    ChangedSeen,
    GreysSeen,
    House,
    HouseLight,
    Kind,
    LookSeen,
    Match,
    Seen,
    SettingsSeen,
    StateSeen,
    WhiteSeen,
    reach_said,
)
from central.frame_setup.reference import DARK_ENOUGH
from central.frame_setup.tools import TOOLS, Needs, ToolId
from central.frame_setup.work_out import MODELLED, State, Worked, work_out
from contracts.frame_lighting import FRAME_LIGHTS_MAX
from contracts.room_light import RoomLightId

DARK_SUN: Final = -4.0                  # the sun this far under the horizon no longer lights the picture

# to-do; done; unsure: could not be told, the standard is used; patchy: the TV can't show what the tool needs;
# skipped: not judged for that reason; drifts: the TV dims by itself; again-light:
# matched or set before the TV's own light or signal may have changed (Brightness begun and stopped, too); again-tv: before the TV changed; look-again:
# looked at before the TV changed; limit: as far as this TV goes, a fault left as it is; again-lamp: before a lamp, the card or the seat changed; off: seen, and to be corrected; guess: daylight nobody matched.
Standing = Literal["to-do", "done", "unsure", "patchy", "skipped", "drifts", "limit", "again-light", "again-tv",
                   "look-again", "again-lamp", "off", "guess"]
SETTLED: Final[frozenset[Standing]] = frozenset({"done", "unsure", "patchy", "skipped", "drifts", "limit"})


@dataclass(frozen=True)
class ToolStands:
    """`at`: when it was last done. `done`, `of`: lamps matched of those that reach, or days sampled."""
    state: Standing
    at: float | None = None
    done: int | None = None
    of: int | None = None

    @property
    def settled(self) -> bool:
        return self.state in SETTLED


@dataclass(frozen=True)
class Facts:
    """What the standing matches say, worked out once a step."""
    house: House
    worked: Worked | None
    has: Callable[[Kind], bool] = field(repr=False)

    @property
    def state(self) -> State:
        if self.worked is not None:
            return self.worked.state
        return State(self.house.display.matched_lux, self.house.display.black, STARTING, None)

    @property
    def tied(self) -> bool:
        """The display's light is known from before, or nothing was: else it is a guess."""
        return self.worked is None or self.worked.state.tied

    @property
    def untrue(self) -> bool:
        """The display does not show the fine picture truly, by the last word on it: the band's patches
        still differed, or a grey made two ways differed."""
        said = False
        for match in self.house.matches:
            if isinstance(match.seen, LookSeen) and match.kind is Kind.PLAINEST and match.seen.answer != "unsure":
                said = match.seen.answer == "differ"
            elif isinstance(match.seen, GreysSeen) and match.seen.answer != "unsure":
                said = match.seen.answer == "untrue"
        return said

    @property
    def glass(self) -> float:
        return self.house.display.glass if self.worked is None else self.worked.display.glass

    @property
    def matched(self) -> tuple[RoomLightId, ...]:
        """The lights matched by themselves, whose match still counts."""
        return () if self.worked is None else tuple(
            light for light, stands in self.worked.standing.items()
            if stands.matched_at is not None and self.worked.changed.get(light, 0.0) < stands.matched_at)


def facts(house: House) -> Facts:
    worked = work_out(house.matches, responses=house.responses, dimming=house.dimming, fixed=fixed_light(house),
                      modelled=modelled_light(house))
    current = max((match.display_state for match in house.matches), default=0)
    here = {match.kind for match in house.matches if match.display_state == current}
    return Facts(house, worked, here.__contains__)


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


def lacks(tool: ToolId, house: House) -> Needs | None:
    """What `tool` can't be used without and the house has not got now."""
    needs = TOOLS[tool].needs
    if needs == "dark":
        return None if is_dark(house) else "dark"
    if needs == "day":
        return "day" if house.sun is not None and house.sun[0] <= 0 else None
    return None


def has_cards(house: House) -> bool:
    return any(isinstance(match.seen, CardSeen) and match.seen.cards for match in house.matches)


def reaching(house: House) -> list[HouseLight]:
    """The lights that may reach this Frame: every one not said not to."""
    said = reach_said(house.matches)
    return [light for light in house.lights.values()
            if not light.fixed and not light.measured and said.get(light.light, (True, 0.0))[0]]


# ---- How each tool stands ----

def standings(known: Facts) -> dict[ToolId, ToolStands]:
    house, worked = known.house, known.worked
    turned = max((match.display_state for match in house.matches
                  if isinstance(match.seen, StateSeen) and match.seen.reason in LOOKS_DUE), default=0)

    def last(*kinds: Kind) -> Match | None:
        return next((match for match in reversed(house.matches) if match.kind in kinds), None)

    def look(kind: Kind, words: dict[str, Standing], *, of_the_tv: bool = True) -> ToolStands:
        match = last(kind)
        if match is None:
            return ToolStands("to-do")
        if of_the_tv and match.display_state < turned:
            return ToolStands("look-again", match.at)
        return ToolStands(words.get(_said(match.seen), "done"), match.at)

    unsure: dict[str, Standing] = {"unsure": "unsure"}
    band, lines = look(Kind.PLAINEST, {**unsure, "differ": "patchy"}), look(Kind.LINES, {**unsure, "glow": "limit"})
    if band.settled and (lines.at is None or band.at is None or lines.at < band.at):
        band = ToolStands("to-do")          # stopped before its second picture
    elif band.state == "done":
        band = lines
    greys = look(Kind.GREYS, {**unsure, "some": "off", "untrue": "skipped"})
    toned = max((match.at for match in house.matches if (isinstance(match.seen, StateSeen) and match.seen.reason == "tone")
                 or (isinstance(match.seen, ChangedSeen) and match.seen.greys)), default=0.0)
    if greys.at is not None and greys.at < toned:
        greys = ToolStands("look-again", greys.at)
    if known.untrue:                        # the band's word counts too, and the newest: patterns can't be read
        greys = ToolStands("skipped", greys.at)
    elif greys.state == "skipped":
        greys = ToolStands("to-do", greys.at)
    whole = [match.at for match in house.matches if isinstance(match.seen, SettingsSeen) and not match.seen.part]
    mode = max((match.at for match in house.matches if isinstance(match.seen, StateSeen) and match.seen.reason == "mode"), default=0.0)
    settings = ToolStands("to-do") if not whole else ToolStands("done" if whole[-1] > mode else "look-again", whole[-1])
    stands = {
        ToolId.TV_SETTINGS: settings, ToolId.BLACK: look(Kind.BLACK, {**unsure, "lost": "limit"}), ToolId.GREY_BAND: band,
        ToolId.HOLDS: look(Kind.STEADY, {**unsure, "no": "drifts"}), ToolId.GREYS: greys,
        ToolId.BRIGHTNESS: _brightness(known), ToolId.ROOM: _room(known), ToolId.LAMPS: _lamps(known),
        ToolId.SHADOWS: look(Kind.SHADOWS, {}, of_the_tv=False),
        ToolId.DIFFERENCE: look(Kind.DIFFERENCE, {}, of_the_tv=False),
        ToolId.SEAT: look(Kind.SEAT, {}, of_the_tv=False), ToolId.WHITES: look(Kind.WHITE, {**unsure, "lost": "limit"}),
    }
    samples = () if worked is None else worked.daylight
    stands[ToolId.DAYLIGHT] = (ToolStands("guess", done=0) if not samples else
                               ToolStands(_late(known) or "done", samples[-1].at, len(samples)))
    return stands


def _said(seen: Seen) -> str:
    """A look's answer in one word: for the squares "lost" when fewer showed than should, or "unsure"."""
    if isinstance(seen, BlackSeen):
        return "unsure" if seen.unsure else "" if seen.first is not None and seen.first <= DARK_ENOUGH else "lost"
    if isinstance(seen, WhiteSeen):
        return "unsure" if seen.unsure else "lost" if None in seen.lightest else ""
    return seen.answer if isinstance(seen, (LookSeen, GreysSeen)) else ""


def _late(known: Facts) -> Standing | None:
    """A card match is due before what was matched fits the display again."""
    return None if known.tied else "again-tv" if known.state.reason in LOOKS_DUE else "again-light"


def _brightness(known: Facts) -> ToolStands:
    """Done once the TV's light was looked at against paper in the display's newest state, and its dark squares and
    whether it holds after that."""
    looks = [match for match in known.house.matches if match.kind is Kind.BRIGHTNESS]
    if not looks:
        return ToolStands("to-do")
    if looks[-1].display_state < max(match.display_state for match in known.house.matches):
        return ToolStands("again-tv" if known.state.reason in LOOKS_DUE else "again-light", looks[-1].at)
    since = {match.kind: _said(match.seen) for match in known.house.matches if match.at > looks[-1].at}
    if Kind.BLACK not in since or Kind.STEADY not in since:
        return ToolStands("to-do")
    light = _said(looks[-1].seen)
    limit = light in ("lowest", "highest") or since[Kind.BLACK] == "lost"
    return ToolStands("limit" if limit else "unsure" if light == "unsure" else "done", looks[-1].at)


def _room(known: Facts) -> ToolStands:
    at = None if known.worked is None else known.worked.room_at
    if known.worked is None or at is None:
        return ToolStands("to-do")
    changed = max(known.worked.changed.values(), default=0.0)
    return ToolStands(_late(known) or ("again-lamp" if changed > at else "done"), at)


def _lamps(known: Facts) -> ToolStands:
    lights = [light.light for light in reaching(known.house)]
    of, done = min(len(lights), FRAME_LIGHTS_MAX), len([light for light in lights if light in known.matched])
    standing = {} if known.worked is None else known.worked.standing
    times = [stands.matched_at for light, stands in standing.items() if light in lights and stands.matched_at is not None]
    late = _late(known) if times else None
    return ToolStands(late or ("again-lamp" if len(times) > done else "done" if lights and done >= of else "to-do"),
                      max(times, default=None), done, of)


def first_due(path: Sequence[ToolId], known: Facts) -> ToolId | None:
    """The first tool on `path` still to do, also when it has to wait for the dark: what follows builds on it.
    None: all settled."""
    stands = standings(known)
    return next((tool for tool in path if not stands[tool].settled), None)


def better_first(tool: ToolId, known: Facts) -> ToolId | None:
    """The tool `tool` works better after, when that is not done and can be used now."""
    stands = standings(known)
    return next((other for other in TOOLS[tool].better_after
                 if not stands[other].settled and lacks(other, known.house) is None), None)


__all__ = ["DARK_SUN", "SETTLED", "Facts", "Standing", "ToolStands", "better_first", "facts", "first_due", "fixed_light",
           "has_cards", "is_dark", "lacks", "modelled_light", "reaching", "standings"]
