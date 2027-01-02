"""Setting up a Frame by eye: the vocabulary (decision 0048). Pure.

A **match** is what a person saw, kept once and never edited: a card match (the screen and a white
card looked the same: the drive the screen was given is kept, before any correction), a look at the
screen alone, a display state opening, a small trim, or a value typed by hand. Values are worked out from the
standing matches alone (work_out.py).

A **card** is a white sheet hung on the picture's edge: card 1 at the top middle, 2 and 3 low in the
strips beside the picture. A **display state** is the display's own settings as they stand; it counts
up when a person says they changed, and a match is read through the curve of its own state.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field, TypeAdapter

from central.frame_setup.pad import Closeness
from contracts.frame_lighting import FrameLight, FrameLighting
from contracts.light_physics import Linear
from contracts.models import Model
from contracts.node_picture import NEUTRAL_SOFTWARE, DisplayLight, SoftwarePicture
from contracts.room_light import RoomLightId

ACROSS: Final = -1                      # "Across the room" in place of a direction
Direction = Annotated[int, Field(ge=ACROSS, lt=360)]    # clockwise from the wall's up, degrees, or ACROSS
CHECK_LIMIT: Final = 0.10               # lights together this far off their sum: a failed check
TRIM_MAX: Final = 4                     # steps of a trim, either way
CARDS: Final = (1, 2, 3)


class Kind(StrEnum):
    """What a match is about."""
    LIGHT = "light"                     # one lamp by itself (or two on one switch)
    REST = "rest"                       # every lamp off: the light the house can't switch
    ROOM = "room"                       # the room as it was
    TOGETHER = "together"               # every matched lamp on
    DAYLIGHT = "daylight"
    ANCHOR = "anchor"                   # after the display's settings changed: known light, new state
    REACHES = "reaches"                 # which lights reach this Frame
    SETTINGS = "settings"               # the TV's checklist
    PLAINEST = "plainest"               # the grey band
    LINES = "lines"                     # bright edges beside thin lines
    BRIGHTNESS = "brightness"           # the TV's own light against paper, in the state it opened
    BLACK = "black"
    WHITE = "white"
    GREYS = "greys"
    STEADY = "steady"                   # does the TV hold still while the picture round a patch changes
    DIFFERENCE = "difference"
    SHADOWS = "shadows"
    GLASS = "glass"                     # lamps or windows seen in the TV's glass
    SEAT = "seat"
    TRIM = "trim"
    CHANGED = "changed"                 # a lamp, or the card or the seat
    STATE = "state"
    TYPED = "typed"


# ---- What was seen, one shape per kind ----

class CardDrive(Model):
    """What matched at one card: the drive of the paper beside it (16 bits a channel, uncorrected) and
    the card's place, millimetres from the picture's centre, right and up."""
    card: int = Field(ge=1, le=3)
    drive: tuple[int, int, int]
    across_mm: float
    up_mm: float


class LitLight(Model):
    """A room light that was on: its stated share of full (a measured light: its Sensor's lux), its
    stated colour as light of luminance 1, and its kind of bulb (lights of one kind share a colour
    shift and a dimming)."""
    light: RoomLightId
    level: float = Field(ge=0)
    colour: Linear
    bulb: str
    measured: bool = False


class CardSeen(Model):
    """A card match. `light`: what it is about (LIGHT). `low`: at the lamp's low evening level.
    `coloured`: the person judged the colour too. `direction`: where the light is. `sun`: its height
    and compass direction, degrees. `fresh`: no lamp known from before could tie the display's new state,
    so this match starts its light over (work_out.py `_evening`)."""
    kind: Literal[Kind.LIGHT, Kind.REST, Kind.ROOM, Kind.TOGETHER, Kind.DAYLIGHT, Kind.ANCHOR]
    cards: tuple[CardDrive, ...]        # empty: the cards could not be seen at all (REST: no light)
    closeness: Closeness
    lights: tuple[LitLight, ...]
    light: RoomLightId | None = None
    low: bool = False
    coloured: bool = False
    direction: Direction | None = None
    sun: tuple[float, float] | None = None
    fresh: bool = False


class ReachesSeen(Model):
    """Lights that reach this Frame, and lights that do not."""
    kind: Literal[Kind.REACHES] = Kind.REACHES
    reach: tuple[RoomLightId, ...]
    not_reach: tuple[RoomLightId, ...]


class LookSeen(Model):
    """A look with one answer: PLAINEST alike, differ; LINES clean, glow; BRIGHTNESS same, lowest and highest
    (as far as the TV goes, and not there yet); STEADY yes, no; GLASS yes, no; SEAT clear, seen;
    DIFFERENCE and SHADOWS right. `unsure`: it could not be told, so nothing follows from it."""
    kind: Literal[Kind.PLAINEST, Kind.LINES, Kind.BRIGHTNESS, Kind.STEADY, Kind.GLASS, Kind.SEAT, Kind.DIFFERENCE, Kind.SHADOWS]
    answer: str = Field(max_length=32)


LineSaid = Literal["done", "not-on-tv", "greyed-out"]


class SettingsSeen(Model):
    """The TV's checklist as the person left it: what was said of each line, by the control it names. `part`:
    only the lines behind one fault were gone through."""
    kind: Literal[Kind.SETTINGS] = Kind.SETTINGS
    part: bool = False
    lines: dict[str, LineSaid] = Field(max_length=32)


class TrimSeen(Model):
    """Small steps from what was worked out, each a whole number from it, judged on a photo."""
    kind: Literal[Kind.TRIM] = Kind.TRIM
    brighter: int = Field(default=0, ge=-TRIM_MAX, le=TRIM_MAX)
    warmer: int = Field(default=0, ge=-TRIM_MAX, le=TRIM_MAX)
    shadows: int = Field(default=0, ge=-TRIM_MAX, le=TRIM_MAX)      # more: lighter


class ChangedSeen(Model):
    """Something a match rested on changed: one lamp or its bulb, or the card or the seat (`light` None).
    `greys`: neither, but the TV's greys: one of its settings that moves them was turned, its light as it was."""
    kind: Literal[Kind.CHANGED] = Kind.CHANGED
    light: RoomLightId | None = None
    greys: bool = False


class BlackSeen(Model):
    """`first`: a dark square was seen, this code or a darker one; None: none was. `unsure`: it could not be told.
    The signal range then, and whether black itself still looked black (None: not asked), for the record."""
    kind: Literal[Kind.BLACK] = Kind.BLACK
    first: int | None
    signal_range: str
    still_black: bool | None = None
    unsure: bool = False


class WhiteSeen(Model):
    """In each row (white, red, green, blue) the lightest square seen is this code or a lighter one; None: not
    that many were. `unsure`: it could not be told."""
    kind: Literal[Kind.WHITE] = Kind.WHITE
    lightest: tuple[int | None, int | None, int | None, int | None]
    unsure: bool = False


class GreysSeen(Model):
    """`answer`: "none" stood out, "some" did (squares still to match), "matched" (`points`: each
    square's drive and the light its pattern gives), "untrue": this display does not show fine
    patterns truly, so nothing can be read from them; "unsure": it could not be told."""
    kind: Literal[Kind.GREYS] = Kind.GREYS
    answer: Literal["none", "some", "matched", "untrue", "unsure"]
    points: tuple[tuple[float, float], ...] = ()


class StateSeen(Model):
    """A display state opens. The first one holds what the Frame drew with then, so working out never
    reads a value it wrote; a later one holds only why it opened: "mode", the TV's picture mode or input (its
    list and its looks are due again); "changed", a setting that every look rests on (the looks are); "tone", one
    that moves its greys, or the signal range (the greys are); "light", its Brightness (every look stands)."""
    kind: Literal[Kind.STATE] = Kind.STATE
    reason: Literal["first", "mode", "changed", "tone", "light"]
    matched_lux: float | None = None
    black: float | None = None
    glass: float | None = None
    tone: tuple[tuple[int, ...], ...] | None = None         # None: no correction
    matrix: tuple[float, ...] | None = None
    lights: tuple[FrameLight, ...] = ()


class TypedSeen(Model):
    """Values changed by hand (Position's Save, the picture's Done, a Restore, a metered setup). Each
    wins until a newer match about the same thing. None: not changed."""
    kind: Literal[Kind.TYPED] = Kind.TYPED
    matched_lux: float | None = None
    black: float | None = None
    glass: float | None = None
    corrected: bool = False                                 # the correction changed, to `tone` and `matrix`
    tone: tuple[tuple[int, ...], ...] | None = None
    matrix: tuple[float, ...] | None = None
    kelvin: bool = False                                    # Hearth's colour temperature
    gamma: bool = False                                     # its gamma
    lights: tuple[FrameLight, ...] = ()                     # every view of each light changed
    changed_lights: tuple[RoomLightId, ...] = ()            # those lights, one with no view here removed


Seen = Annotated[CardSeen | ReachesSeen | LookSeen | SettingsSeen | BlackSeen | WhiteSeen | GreysSeen | StateSeen
                 | TrimSeen | ChangedSeen | TypedSeen, Field(discriminator="kind")]
SEEN: Final[TypeAdapter[Seen]] = TypeAdapter(Seen)


LOOKS_DUE: Final = ("mode", "changed")  # the reasons a state opens for that every look at the TV rests on


@dataclass(frozen=True)
class Match:
    """A standing match: who and when are the store's."""
    match_id: UUID
    at: float
    display_state: int
    seen: Seen

    @property
    def kind(self) -> Kind:
        return Kind(self.seen.kind)


def reach_said(matches: Iterable[Match]) -> dict[RoomLightId, tuple[bool, float]]:
    """Each light the person was asked about: whether it reaches the Frame, and when they last said."""
    said: dict[RoomLightId, tuple[bool, float]] = {}
    for match in matches:
        if isinstance(match.seen, ReachesSeen):
            said |= dict.fromkeys(match.seen.reach, (True, match.at)) | dict.fromkeys(match.seen.not_reach, (False, match.at))
    return said


@dataclass(frozen=True)
class Dimming:
    """How a kind of bulb dims, found by eye: its light at a stated level is level ^ `power`."""
    power: float
    at: float


# ---- The house as the flow and the working out see it ----

@dataclass(frozen=True)
class HouseLight:
    """A room light now. `lamp`: Home Assistant can set it; `dimmable`: to a level. `level`: its stated
    share of full (a measured light: lux); None: never stated."""
    light: RoomLightId
    name: str
    lamp: bool
    dimmable: bool
    fixed: bool
    measured: bool
    on: bool
    level: float | None
    colour: Linear
    bulb: str


@dataclass(frozen=True)
class Screen:
    """The screen as it hangs: its pixels, the picture's rectangle on it, and millimetres a pixel
    (None: the display states no size; a card's box is then a guess)."""
    width: int
    height: int
    picture: tuple[int, int, int, int]
    mm_per_px: float | None


# What a lamp that changes under a card match does to it: the match starts again, or goes on all the same.
LightChanges = Literal["start-again", "carry-on"]


@dataclass(frozen=True)
class House:
    """Everything outside the sitting that a step may read."""
    now: float
    sun: tuple[float, float] | None             # height and compass direction, degrees
    screen: Screen
    display: DisplayLight
    signal_range: str
    correction: tuple[tuple[tuple[int, ...], ...], tuple[float, ...]] | None
    lighting: FrameLighting
    lights: Mapping[RoomLightId, HouseLight]
    matches: tuple[Match, ...]                  # standing, oldest first
    responses: Mapping[RoomLightId, Callable[[float], float]] = field(default_factory=dict)  # metered dimming
    software: SoftwarePicture = NEUTRAL_SOFTWARE            # Hearth's own settings, a trim's steps in them
    dimming: Mapping[str, Dimming] = field(default_factory=dict)    # by kind of bulb, found at the other Frames
    light_changes: LightChanges = "start-again"             # as chosen for this Frame
    said: Mapping[str, LineSaid] = field(default_factory=dict)      # of the TV's checklist, not handed in yet


__all__ = ["ACROSS", "CARDS", "CHECK_LIMIT", "LOOKS_DUE", "SEEN", "TRIM_MAX", "BlackSeen", "CardDrive", "CardSeen", "ChangedSeen", "Dimming", "Direction", "GreysSeen",
           "House", "HouseLight", "Kind", "LightChanges", "LineSaid", "LitLight", "LookSeen", "Match", "ReachesSeen", "Screen", "Seen", "SettingsSeen", "StateSeen", "TrimSeen",
           "TypedSeen", "WhiteSeen", "reach_said"]
