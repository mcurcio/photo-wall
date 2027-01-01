"""Every setup picture, composed from boxes (decision 0048 §3; contracts/drawing.py). Pure.

Lengths are the screen's pixels as it hangs. Black everywhere a picture draws nothing. A card's box is
black, so nothing but the card is seen in it; paper is drawn round it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from central.frame_setup.curve import GreyCurve
from central.frame_setup.model import CARDS, Screen
from contracts.drawing import CODE_MAX, Box, Drawing, Drive, Fill, fine, flat

CARD_MM: Final = (105.0, 148.0)         # a sheet folded in four: A4 or Letter within 4 mm
STRIP_LEAST: Final = 0.5                # a strip narrower than this share of a card holds none
CARD_LEAST: Final = 0.10                # of the picture's height: a card's width when no size is known
BLACK_CODES: Final = (1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32)
WHITE_CODES: Final = (235, 240, 244, 247, 250, 252, 253, 254)
ROW: Final = 8                          # squares side by side, mirrored on the phone
WHITE: Final[Drive] = (1.0, 1.0, 1.0)
LINE: Final[Drive] = (.75, .75, .75)
MID: Final[Drive] = (.5, .5, .5)
PATCH: Final = 3                        # the steady patch is this part of the picture each way

# The grey squares, light to dark: each one's pattern, and which square's grey its lit pixels are (None:
# full white). CROSS is square 2's light made another way: the two must agree, or this display does not
# show fine patterns truly.
SQUARES: Final = ((Fill.ROWS, None, .5), (Fill.CHECKER, 0, .5), (Fill.QUARTER, 1, .25), (Fill.QUARTER, 2, .25))
CROSS: Final = (Fill.QUARTER, None, .25)


@dataclass(frozen=True)
class Card:
    """A card's place: its box on the screen and its middle, millimetres from the picture's centre."""
    card: int
    box: tuple[int, int, int, int]
    across_mm: float
    up_mm: float


def cards(screen: Screen) -> dict[int, Card]:
    """Card 1 at the picture's top middle; 2 and 3 low in the strips beside it, or in the picture's low
    corners where a strip is too narrow for one."""
    left, top, width, height = screen.picture
    scale = screen.mm_per_px or CARD_MM[0] / max(1.0, CARD_LEAST * height)
    wide = min(round(CARD_MM[0] / scale), width // 4)
    tall = min(round(CARD_MM[1] / scale), height // 2)
    places = {1: (left + (width - wide) // 2, top, wide, tall)}
    low = top + height - tall - round(.08 * height)
    right = screen.width - left - width
    for card, strip, outer, inner in ((2, left, 0, left), (3, right, left + width, left + width - wide)):
        if strip >= STRIP_LEAST * wide:
            places[card] = (outer + max(0, (strip - wide) // 2), low, min(wide, strip), tall)
        else:
            places[card] = (inner, low, wide, tall)
    middle = left + width / 2, top + height / 2
    return {card: Card(card, box, (box[0] + box[2] / 2 - middle[0]) * scale, (middle[1] - box[1] - box[3] / 2) * scale)
            for card, box in places.items()}


def _outline(box: tuple[int, int, int, int], line: int) -> list[Box]:
    x, y, width, height = box
    return [flat(x, y, width, height, LINE), flat(x + line, y + line, max(1, width - 2 * line), max(1, height - 2 * line), (0, 0, 0))]


def card_boxes(screen: Screen, which: tuple[int, ...]) -> Drawing:
    """The outlined boxes the cards hang in."""
    line = max(2, screen.height // 270)
    return tuple(box for card in which for box in _outline(cards(screen)[card].box, line))


def paper(screen: Screen, drive: Drive, hung: tuple[int, ...], at: int) -> Drawing:
    """Blank paper at `drive` over the picture and round every hung card, with a mark under card `at`."""
    places = cards(screen)
    left, top, width, height = screen.picture
    boxes = [flat(left, top, width, height, drive)]
    for card in hung:
        x, y, wide, tall = places[card].box
        margin = wide // 2
        x0, y0 = max(0, x - margin), max(0, y - margin)
        boxes.append(flat(x0, y0, min(screen.width, x + wide + margin) - x0,
                          min(screen.height, y + tall + margin) - y0, drive))
    boxes += [flat(*places[card].box, (0, 0, 0)) for card in hung]
    x, y, wide, tall = places[at].box
    mark = max(2, wide // 12)
    if len(hung) > 1:
        boxes.append(flat(x + wide // 2 - mark, min(screen.height - mark, y + tall + mark), 2 * mark, mark, (0, 0, 0)))
    return tuple(boxes)


def steady(screen: Screen, *, bright: bool) -> Drawing:
    """One grey patch in the middle of a picture that is dark or bright."""
    left, top, width, height = screen.picture
    wide, tall = width // PATCH, height // PATCH
    return (flat(left, top, width, height, WHITE if bright else (0, 0, 0)),
            flat(left + (width - wide) // 2, top + (height - tall) // 2, wide, tall, MID))


def even(screen: Screen) -> Drawing:
    """One plain grey all over: unevenness, and a screen that fades from the side, show best on it."""
    return (flat(*screen.picture, MID),)


def black(screen: Screen) -> Drawing:
    """Nothing lit: one box, since a drawing holds at least one."""
    return (flat(*screen.picture, (0, 0, 0)),)


def detail(screen: Screen) -> Drawing:
    """Five patches that a display showing single pixels truly draws alike (the same half lit, two
    ways), over thin lines on grey: sharpening gives those bright edges."""
    left, top, width, height = screen.picture
    side = width // 7
    y = top + height // 6
    boxes = [flat(left, top, width, height, (.35, .35, .35))]
    boxes += [fine(left + side * (1 + k), y, side, height // 4, Fill.ROWS if k % 2 == 0 else Fill.CHECKER, CODE_MAX)
              for k in range(5)]
    low = top + height * 3 // 5
    boxes += [flat(left + side * (1 + k), low, thick, height // 4, WHITE if k % 2 == 0 else (0, 0, 0))
              for k, thick in enumerate((1, 1, 2, 2, 4))]
    return tuple(boxes)


def _row(screen: Screen, count: int, row: int, rows: int) -> list[tuple[int, int, int, int]]:
    left, top, width, height = screen.picture
    pitch_x, pitch_y = width // (ROW + 1), height // (rows + 1)
    side = min(pitch_x, pitch_y) * 3 // 4
    return [(left + pitch_x * (k + 1) - side // 2, top + pitch_y * (row + 1) - side // 2, side, side) for k in range(count)]


def first_squares(screen: Screen) -> Drawing:
    """BLACK_CODES on black, dark to light, ROW to a row."""
    rows = [BLACK_CODES[i:i + ROW] for i in range(0, len(BLACK_CODES), ROW)]
    return tuple(flat(*box, (code / CODE_MAX,) * 3) for row, codes in enumerate(rows)
                 for box, code in zip(_row(screen, len(codes), row, len(rows)), codes, strict=True))


def near_white(screen: Screen, row: int) -> Drawing:
    """WHITE_CODES on full white in one of four colours: white, red, green, blue."""
    channels = ((1, 1, 1), (1, 0, 0), (0, 1, 0), (0, 0, 1))[row]
    ground = tuple(float(channel) for channel in channels)
    return (flat(*screen.picture, ground),  # type: ignore[arg-type]
            *(flat(*box, tuple(channel * code / CODE_MAX for channel in ground))  # type: ignore[arg-type]
              for box, code in zip(_row(screen, len(WHITE_CODES), 0, 1), WHITE_CODES, strict=True)))


def _code(drive: float) -> int:
    return max(1, min(CODE_MAX, round(drive * CODE_MAX)))


def glance(screen: Screen, curve: GreyCurve) -> Drawing:
    """Four squares, each the flat grey its fine pattern should look like on a display of `curve`."""
    left, top, width, height = screen.picture
    half, tall = width // 2, height // 2
    boxes: list[Box] = []
    greys: list[float] = []
    for k, (fill, of, share) in enumerate(SQUARES):
        lit = 1.0 if of is None else greys[of]
        code = _code(curve.drive(lit)) if of is not None else CODE_MAX
        light = share * curve.light(code / CODE_MAX)
        greys.append(light)
        x, y = left + half * (k % 2), top + tall * (k // 2)
        boxes += [fine(x, y, half, tall, fill, code), flat(x + half // 3, y + tall // 3, half // 3, tall // 3,
                                                          (curve.drive(light),) * 3)]
    return tuple(boxes)


def square(screen: Screen, fill: Fill, lit_code: int, drive: float) -> Drawing:
    """One flat square in the middle of a fine pattern that fills the picture."""
    left, top, width, height = screen.picture
    side = min(width, height) // 3
    return (fine(left, top, width, height, fill, lit_code),
            flat(left + (width - side) // 2, top + (height - side) // 2, side, side, (drive,) * 3))


__all__ = ["BLACK_CODES", "CARDS", "CROSS", "SQUARES", "WHITE_CODES", "Card", "black", "card_boxes", "cards", "detail",
           "even", "first_squares", "glance", "near_white", "paper", "square", "steady"]
