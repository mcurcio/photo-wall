"""A drawing: the one test picture Central composes and the Player only draws (decision 0048). Stdlib
only: the Pi runs it.

Boxes in whole pixels of the screen as it hangs, later ones over earlier ones, on black. A box is
flat (one drive value) or fine (two 8-bit greys in a pattern of single pixels, which the eye adds up).
The values are what the panel is given: no correction, no light, no mat. A box may lie outside the
Frame's picture: a card hangs in the strip beside it.

On both picture wires a drawing is a list of boxes and a box a list of BOX_FIELDS whole numbers,
(x, y, width, height, fill, a, b, c): flat, a, b, c are red, green and blue of 0..DRIVE_MAX; fine, a
is the lit pixels' code and b the others', 0..CODE_MAX, and c 0.

Rules this module owns: what a valid drawing is, which fills exist and where each one's lit pixels
are (`lit`). player/pattern_pass.py's shader mirrors `drive_at`. What is drawn when is Central's
(central/frame_setup/drawings.py).
"""
from __future__ import annotations

from enum import IntEnum
from typing import Final

BOXES_MAX: Final = 32
BOX_FIELDS: Final = 8
SIDE_MAX: Final = 8192          # a pixel place or side
DRIVE_MAX: Final = 65535        # a flat box's channel
CODE_MAX: Final = 255           # a fine box's grey


class Fill(IntEnum):
    FLAT = 0
    ROWS = 1            # every other row lit: half
    CHECKER = 2         # every other pixel lit, each row moved by one: half
    QUARTER = 3         # one pixel in each 2 x 2: a quarter


Box = tuple[int, int, int, int, int, int, int, int]
Drawing = tuple[Box, ...]
Drive = tuple[float, float, float]      # what the panel is given, 0..1 a channel
BLACK: Final[Drive] = (0.0, 0.0, 0.0)


def flat(x: int, y: int, width: int, height: int, drive: Drive) -> Box:
    """A box of one drive value (0..1 a channel, clamped)."""
    red, green, blue = (round(min(1.0, max(0.0, value)) * DRIVE_MAX) for value in drive)
    return (x, y, width, height, int(Fill.FLAT), red, green, blue)


def fine(x: int, y: int, width: int, height: int, fill: Fill, lit_code: int, other_code: int = 0) -> Box:
    """A box of single pixels of two greys."""
    return (x, y, width, height, int(fill), lit_code, other_code, 0)


def lit(fill: int, x: int, y: int) -> bool:
    """Whether a fine box's pixel at (x, y) of the screen as it hangs is one of its lit ones."""
    if fill == Fill.ROWS:
        return y % 2 == 0
    if fill == Fill.CHECKER:
        return (x + y) % 2 == 0
    return x % 2 == 0 and y % 2 == 0


def drive_at(drawing: Drawing, x: int, y: int) -> Drive:
    """What the panel is given at the pixel (x, y) of the screen as it hangs: the last box there,
    else black."""
    for left, top, width, height, fill, a, b, c in reversed(drawing):
        if left <= x < left + width and top <= y < top + height:
            if fill == Fill.FLAT:
                return (a / DRIVE_MAX, b / DRIVE_MAX, c / DRIVE_MAX)
            return ((a if lit(fill, x, y) else b) / CODE_MAX,) * 3
    return BLACK


def _valid_box(box: object) -> bool:
    if not (isinstance(box, tuple) and len(box) == BOX_FIELDS and all(type(value) is int for value in box)):
        return False
    x, y, width, height, fill, a, b, c = box
    if not (0 <= x < SIDE_MAX and 0 <= y < SIDE_MAX and 0 < width <= SIDE_MAX and 0 < height <= SIDE_MAX):
        return False
    if fill == Fill.FLAT:
        return all(0 <= value <= DRIVE_MAX for value in (a, b, c))
    return fill in tuple(Fill) and 0 <= a <= CODE_MAX and 0 <= b <= CODE_MAX and c == 0


def valid_drawing(drawing: object) -> bool:
    """A tuple of 1..BOXES_MAX valid boxes."""
    return isinstance(drawing, tuple) and 1 <= len(drawing) <= BOXES_MAX and all(_valid_box(box) for box in drawing)


def drawing_from_wire(value: object) -> Drawing | None:
    """The drawing a wire's list of lists holds (None: none), its values not judged (`valid_drawing`);
    ValueError("drawing") when it is no such list."""
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(box, list) for box in value):
        raise ValueError("drawing")
    return tuple(tuple(box) for box in value)


__all__ = ["BLACK", "BOXES_MAX", "BOX_FIELDS", "CODE_MAX", "DRIVE_MAX", "Box", "Drawing", "Drive", "Fill",
           "drawing_from_wire", "drive_at", "fine", "flat", "lit", "valid_drawing"]
