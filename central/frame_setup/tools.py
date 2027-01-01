"""The toolbox (decision 0066): every tool of a Frame's setup and every step a tool can show. Pure.

A tool opens at any time. What an answer leads to is flow.py's; what each step says is the setup file's
(setup_file.py); this table is where the two meet: a step's answers, the slots its words may fill, the
parts of its test picture a sample may shade, and the hints that may stand above it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final, Literal

Group = Literal["tv", "photo-wall", "check"]
Needs = Literal["dark", "day"]
Control = Literal["choices", "pad", "lights", "lamp", "place", "checklist"]


class ToolId(StrEnum):
    TV_SETTINGS = "tv-settings"
    BLACK = "black"
    GREY_BAND = "grey-band"
    HOLDS = "holds"
    BRIGHTNESS = "brightness"
    GREYS = "greys"
    ROOM = "room"
    LAMPS = "lamps"
    DAYLIGHT = "daylight"
    SHADOWS = "shadows"
    DIFFERENCE = "difference"
    SEAT = "seat"
    WHITES = "whites"
    CHANGED = "changed"


@dataclass(frozen=True)
class Tool:
    """`better_after`: tools whose result this one builds on; one not done yet is offered first. `needs`:
    without it there is nothing to judge (by day a card match would take daylight for lamp light)."""
    group: Group
    better_after: tuple[ToolId, ...] = ()
    needs: Needs | None = None


TOOLS: Final[dict[ToolId, Tool]] = {
    ToolId.TV_SETTINGS: Tool("tv"),
    ToolId.BLACK: Tool("tv", (ToolId.TV_SETTINGS,)),
    ToolId.GREY_BAND: Tool("tv", (ToolId.TV_SETTINGS,)),
    ToolId.WHITES: Tool("tv", (ToolId.TV_SETTINGS, ToolId.BLACK)),
    ToolId.BRIGHTNESS: Tool("tv", (ToolId.TV_SETTINGS,), "dark"),
    ToolId.HOLDS: Tool("tv", (ToolId.TV_SETTINGS, ToolId.BRIGHTNESS)),
    ToolId.ROOM: Tool("photo-wall", (ToolId.BRIGHTNESS,), "dark"),
    ToolId.GREYS: Tool("photo-wall", (ToolId.GREY_BAND,)),
    ToolId.LAMPS: Tool("photo-wall", (ToolId.BRIGHTNESS, ToolId.ROOM), "dark"),
    ToolId.DAYLIGHT: Tool("photo-wall", (ToolId.BRIGHTNESS, ToolId.ROOM), "day"),
    ToolId.SHADOWS: Tool("photo-wall", (ToolId.ROOM, ToolId.GREYS)),
    ToolId.DIFFERENCE: Tool("check", (ToolId.ROOM,)),
    ToolId.SEAT: Tool("check"),
    ToolId.CHANGED: Tool("check"),
}


class Ask(StrEnum):
    """What a sitting waits for: how its answer is taken (flow.py)."""
    FIRST = "first"                     # another tool first, or this one anyway
    SETTINGS = "settings"
    TV_CHANGED = "tv-changed"
    PHOTO = "photo"
    BLACK = "black"
    BLACK_STILL = "black-still"
    BAND = "band"
    BAND_FIX = "band-fix"
    LINES = "lines"
    LINES_FIX = "lines-fix"
    WHITE = "white"
    CONTRAST_FIX = "contrast-fix"
    COLOUR_FIX = "colour-fix"
    PAPER = "paper"
    DARK = "dark"
    DARK_FIX = "dark-fix"
    HOLDS = "holds"
    HOLDS_FIX = "holds-fix"
    REACHES = "reaches"
    HANG = "hang"
    PAD = "pad"
    COLOUR = "colour"
    GREYS = "greys"
    SQUARE = "square"
    COMES_BACK = "comes-back"
    ALL_OFF = "all-off"
    WHERE = "where"
    COMPARE = "compare"
    NEXT = "next"
    SHADOWS = "shadows"
    DIFFERENCE = "difference"
    GLASS = "glass"
    EVEN = "even"
    ANGLE = "angle"
    CHANGED = "changed"
    WHICH_LAMP = "which-lamp"


class StepId(StrEnum):
    """A step as the setup file words it. One whose meaning changes gets a new id."""
    BETTER_AFTER = "better-after"
    TV_SETTINGS = "tv-settings"
    TV_CHANGED = "tv-changed"
    TV_PHOTO = "tv-photo"
    BLACK = "black"
    BLACK_STILL = "black-still"
    BAND = "band"
    BAND_FIX = "band-fix"
    BAND_AGAIN = "band-again"
    LINES = "lines"
    LINES_FIX = "lines-fix"
    WHITES = "whites"
    CONTRAST_FIX = "contrast-fix"
    COLOUR_FIX = "colour-fix"
    PAPER = "paper"
    DARK = "dark"
    DARK_FIX = "dark-fix"
    HOLDS = "holds"
    HOLDS_FIX = "holds-fix"
    HOLDS_AGAIN = "holds-again"
    REACHES = "reaches"
    HANG = "hang"
    HANG_THREE = "hang-three"
    COLOUR = "colour"
    GREYS = "greys"
    GREY_SQUARE = "grey-square"
    GREY_BACK = "grey-back"
    ROOM = "room"
    ROOM_KNOWN = "room-known"
    LAMPS_OFF = "lamps-off"
    REST = "rest"
    LAMP_WHERE = "lamp-where"
    LAMP = "lamp"
    LAMP_LOW = "lamp-low"
    LAMP_COMPARE = "lamp-compare"
    LAMP_NEXT = "lamp-next"
    LAMP_LAST = "lamp-last"
    TOGETHER = "together"
    ROOM_AGAIN = "room-again"
    DAYLIGHT = "daylight"
    DAYLIGHT_COMPARE = "daylight-compare"
    DAYLIGHT_WHERE = "daylight-where"
    SHADOWS = "shadows"
    DIFFERENCE = "difference"
    DIFFERENCE_BEFORE = "difference-before"
    SEAT_GLASS = "seat-glass"
    SEAT_EVEN = "seat-even"
    SEAT_ANGLE = "seat-angle"
    CHANGED = "changed"
    CHANGED_LAMP = "changed-lamp"


@dataclass(frozen=True)
class Step:
    """`answers`: its buttons, each worded by the file. `parts`: how many parts of its test picture a
    sample may shade; None: there is nothing to judge, so it needs no sample (a tool of the TV keeps its
    reference picture up all the same, reference.py). `tv`: its words may name the TV's controls."""
    control: Control
    answers: tuple[str, ...]
    parts: int | None = None
    slots: frozenset[str] = frozenset()
    hints: tuple[str, ...] = ()
    tv: bool = False


def _slots(*names: str) -> frozenset[str]:
    return frozenset(names)


_PAD: Final = ("brighter", "dimmer", "close-enough")
_LAMP: Final = _slots("lamp")
_AGAIN: Final = ("again",)              # the look once more, after the settings behind its fault
_MOVED: Final = ("light-changed",)      # the match begins again: a lamp changed under it

STEPS: Final[dict[StepId, Step]] = {
    StepId.BETTER_AFTER: Step("choices", ("first", "anyway"), slots=_slots("tool", "other")),
    StepId.TV_SETTINGS: Step("checklist", ("next",), 11, tv=True),
    StepId.TV_CHANGED: Step("choices", ("yes", "no")),
    StepId.TV_PHOTO: Step("choices", ("done",), tv=True),
    StepId.BLACK: Step("choices", ("yes", "none", "cant-tell"), 17, hints=("range-changed",)),
    StepId.BLACK_STILL: Step("choices", ("yes", "grey", "cant-tell"), 17),
    StepId.BAND: Step("choices", ("even", "patchy", "cant-tell"), 5),
    StepId.BAND_FIX: Step("checklist", ("next",), 5, tv=True),
    StepId.BAND_AGAIN: Step("choices", ("even", "patchy", "cant-tell"), 5),
    StepId.LINES: Step("choices", ("clean", "glow", "cant-tell"), 1, hints=_AGAIN),
    StepId.LINES_FIX: Step("checklist", ("next",), 1, tv=True),
    StepId.WHITES: Step("choices", ("all", "not-white", "not-colour", "cant-tell"), 24, hints=_AGAIN, tv=True),
    StepId.CONTRAST_FIX: Step("checklist", ("next",), 24, tv=True),
    StepId.COLOUR_FIX: Step("checklist", ("next",), 24, tv=True),
    StepId.PAPER: Step("choices", ("same", "lowest", "highest", "cant-tell"), 1, tv=True),
    StepId.DARK: Step("choices", ("yes", "none", "cant-tell"), 17, hints=_AGAIN),
    StepId.DARK_FIX: Step("checklist", ("next",), 17, tv=True),
    StepId.HOLDS: Step("choices", ("same", "changed", "cant-tell"), 2),
    StepId.HOLDS_FIX: Step("checklist", ("next",), 2, tv=True),
    StepId.HOLDS_AGAIN: Step("choices", ("same", "changed", "cant-tell"), 2),
    StepId.REACHES: Step("lights", ("tick",)),
    StepId.HANG: Step("choices", ("yes", "mat"), 0),
    StepId.HANG_THREE: Step("choices", ("yes", "mat"), 0),
    StepId.COLOUR: Step("choices", ("same", "orange", "blue", "green", "pink"), 1),
    StepId.GREYS: Step("choices", ("none", "lighter", "darker", "cant-tell"), 4),
    StepId.GREY_SQUARE: Step("pad", ("lighter", "darker", "gone"), 1, hints=("came-back",)),
    StepId.GREY_BACK: Step("choices", ("no", "yes"), 4),
    StepId.ROOM: Step("pad", _PAD, 1, _slots("moved"), hints=_MOVED),
    StepId.ROOM_KNOWN: Step("pad", _PAD, 1, _slots("moved"), hints=_MOVED),
    StepId.LAMPS_OFF: Step("choices", ("yes", "no"), 0),
    StepId.REST: Step("pad", _PAD, 1),
    StepId.LAMP_WHERE: Step("place", ("across", "does-not-reach"), 0, _LAMP),
    StepId.LAMP: Step("pad", _PAD, 1, _slots("lamp", "card")),
    StepId.LAMP_LOW: Step("pad", _PAD, 1, _slots("lamp", "level")),
    StepId.LAMP_COMPARE: Step("choices", ("same", "card", "screen"), 1, _slots("lamp", "card")),
    StepId.LAMP_NEXT: Step("choices", ("next", "undo"), 0, _slots("lamp", "left", "count")),
    StepId.LAMP_LAST: Step("choices", ("next", "undo"), 0, _LAMP),
    StepId.TOGETHER: Step("pad", _PAD, 1),
    StepId.ROOM_AGAIN: Step("pad", _PAD, 1, _slots("moved"), hints=_MOVED),
    StepId.DAYLIGHT: Step("pad", _PAD, 1, _slots("card", "moved"), _MOVED),
    StepId.DAYLIGHT_COMPARE: Step("choices", ("same", "card", "screen"), 1, _slots("card")),
    StepId.DAYLIGHT_WHERE: Step("place", ("across",), 1),
    StepId.SHADOWS: Step("choices", ("lighter", "darker", "right"), hints=("at-limit",)),
    StepId.DIFFERENCE: Step("choices", ("swap", "dimmer", "brighter", "cooler", "warmer", "good", "more"),
                            hints=("at-limit",)),
    StepId.DIFFERENCE_BEFORE: Step("choices", ("swap",)),
    StepId.SEAT_GLASS: Step("choices", ("no", "yes", "cant-tell"), 1),
    StepId.SEAT_EVEN: Step("choices", ("even", "uneven", "cant-tell"), 5, hints=("reflects",)),
    StepId.SEAT_ANGLE: Step("choices", ("same", "fades", "cant-tell"), 5, hints=("uneven",), tv=True),
    StepId.CHANGED: Step("choices", ("tv", "input", "lamp", "seat")),
    StepId.CHANGED_LAMP: Step("lamp", ()),
}

# How a tool can end, and the tool that ending leads to, when it is not simply the path's next. `done`: as it
# should be; `first-evening`: said after it once the whole path is done.
ENDINGS: Final[dict[str, ToolId | None]] = {
    "done": None, "unsure": None, "patchy": None, "drifts": None, "matches": None, "sample": None, "fades": None,
    "off": ToolId.LAMPS, "greys-off": ToolId.GREYS, "fine-tune": ToolId.LAMPS, "white-clips": None,
    "glows": None, "dark-later": None, "lowest": None, "highest": None,
    "changed-tv": None, "changed-lamp": ToolId.LAMPS, "changed-seat": ToolId.ROOM, "stopped": None, "first-evening": None,
}

FIRST_EVENING: Final = "first-evening"  # the path the big button follows


__all__ = ["ENDINGS", "FIRST_EVENING", "STEPS", "TOOLS", "Ask", "Control", "Group", "Needs", "Step", "StepId", "Tool", "ToolId"]
