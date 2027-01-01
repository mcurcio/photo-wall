"""The pictures a TV's own settings are set against (docs/setup-requirements.md D2, D3). Pure.

A tool of the TV shows these and nothing else, from its first step to its last. `picture` is told the step and
the screen's size, and there is no way to tell it more: what Photo Wall knows of the room, the lamps, the display
or the person's answers can't reach a picture the remote is turned against. Every color is a whole 8-bit code,
which the Player puts out as it is (contracts/drawing.py), and the same on every Frame.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Final

from central.frame_setup.drawings import card_boxes, cards
from central.frame_setup.model import Screen
from central.frame_setup.tools import StepId, ToolId
from contracts.drawing import CODE_MAX, Box, Drawing, Drive, Fill, fine, flat

GREY_CODES: Final = (0, 26, 51, 77, 102, 128, 153, 179, 204, 230, 255)
# The first row ends at the lightest code that should show when the TV reads the signal right (H5).
BLACK_CODES: Final = (1, 2, 3, 4, 5, 6, 7, 8, 10, 12, 14, 16, 20, 24, 28, 32)
BLACK_ROW: Final = 8
DARK_ENOUGH: Final = BLACK_CODES[BLACK_ROW - 1]
# Four of them show in every row on a TV that cuts nothing off: the fourth is 250, and 245 in blue, where an eye
# sees less (H6).
WHITE_CODES: Final = (235, 240, 245, 250, 252, 254)
BLUE_CODES: Final = (225, 230, 236, 245, 250, 253)
WHITE_ENOUGH: Final = WHITE_CODES[3]
WHITE_ROWS: Final = ((1, 1, 1), (1, 0, 0), (0, 1, 0), (0, 0, 1))    # white, red, green, blue
LINES: Final = (2, 3, 4, 6, 8)          # the thin lines, pixels wide
# A third of full white's light, in the color of a 3000 K lamp: an eye compares light better between like colors,
# and lamps from 2700 to 3500 K are near this one. So full white is three times paper (H8). Warm paper costs a
# display much of its light: 1.6 times this room's paper is left at 2700 K and 1.35 at 2200 K, which still reaches
# paper when the person set the TV 25 % too dim (H7). More to spare would only lift black.
PAPER_CODES: Final = (196, 145, 82)
PAPER_LIGHT: Final = 1 / 3              # its light, a share of full white's


def _of(*codes: int) -> Drive:
    red, green, blue = codes if len(codes) == 3 else codes * 3
    return red / CODE_MAX, green / CODE_MAX, blue / CODE_MAX


BLACK: Final = _of(0)
GROUND: Final = _of(128)


def grey_steps(screen: Screen) -> Drawing:
    """GREY_CODES side by side, black to white."""
    left, top, width, height = screen.picture
    edges = [left + width * k // len(GREY_CODES) for k in range(len(GREY_CODES) + 1)]
    return tuple(flat(edges[k], top, edges[k + 1] - edges[k], height, _of(code)) for k, code in enumerate(GREY_CODES))


def _places(area: tuple[int, int, int, int], across: int, down: int) -> list[tuple[int, int, int, int]]:
    """Squares in rows over `area`, in reading order."""
    left, top, width, height = area
    pitch_x, pitch_y = width // across, height // down
    side = min(pitch_x, pitch_y) * 2 // 3
    return [(left + pitch_x * k + (pitch_x - side) // 2, top + pitch_y * row + (pitch_y - side) // 2, side, side)
            for row in range(down) for k in range(across)]


def dark_squares(screen: Screen) -> Drawing:
    """BLACK_CODES on black, two rows, darkest first. Nothing else is lit, so the space between is the TV's black."""
    places = _places(screen.picture, BLACK_ROW, len(BLACK_CODES) // BLACK_ROW)
    return tuple(flat(*place, _of(code)) for place, code in zip(places, BLACK_CODES, strict=True))


def detail(screen: Screen) -> Drawing:
    """Five patches that a display showing single pixels truly draws alike (the same half lit, two ways), over
    thin black lines on grey: sharpening gives those bright edges."""
    left, top, width, height = screen.picture
    side = width // 7
    boxes: list[Box] = [flat(left, top, width, height, GROUND)]
    boxes += [fine(left + side * (1 + k), top + height // 6, side, height // 4, Fill.ROWS if k % 2 == 0 else Fill.CHECKER, CODE_MAX)
              for k in range(5)]
    boxes += [flat(left + side * (1 + k) + side // 2, top + height * 3 // 5, thick, height // 4, BLACK)
              for k, thick in enumerate(LINES)]
    return tuple(boxes)


def bright_rows(screen: Screen) -> Drawing:
    """WHITE_CODES on full white, then in red, green and blue: one color can be cut off while white is not."""
    left, top, width, height = screen.picture
    edges = [top + height * k // len(WHITE_ROWS) for k in range(len(WHITE_ROWS) + 1)]
    boxes: list[Box] = []
    for row, lit in enumerate(WHITE_ROWS):
        area = (left, edges[row], width, edges[row + 1] - edges[row])
        boxes.append(flat(*area, _of(*(CODE_MAX * channel for channel in lit))))
        codes = BLUE_CODES if lit == (0, 0, 1) else WHITE_CODES
        boxes += [flat(*place, _of(*(code * channel for channel in lit)))
                  for place, code in zip(_places(area, len(codes), 1), codes, strict=True)]
    return tuple(boxes)


def paper_light(screen: Screen) -> Drawing:
    """PAPER_CODES all over, and black where the card hangs, so that no light comes through it."""
    return (flat(*screen.picture, _of(*PAPER_CODES)), flat(*cards(screen)[1].box, BLACK))


def ring(screen: Screen) -> tuple[int, int, int, int]:
    """Round the card, a card's width wide."""
    x, y, wide, tall = cards(screen)[1].box
    x0, y0 = max(0, x - wide), max(0, y - wide)
    return x0, y0, min(screen.width, x + 2 * wide) - x0, min(screen.height, y + tall + wide) - y0


def paper_light_in(screen: Screen, around: int) -> Drawing:
    """The same beside the card, and the rest of the picture black or white: a TV that changes its light with the
    picture changes the ring (H1), and the paper beside it does not."""
    return (flat(*screen.picture, _of(around)), flat(*ring(screen), _of(*PAPER_CODES)), flat(*cards(screen)[1].box, BLACK))


def lit_round(screen: Screen) -> Drawing:
    return paper_light_in(screen, CODE_MAX)


def card_box(screen: Screen) -> Drawing:
    return card_boxes(screen, (1,))


_OF_TOOL: Final[dict[ToolId, Callable[[Screen], Drawing]]] = {
    ToolId.TV_SETTINGS: grey_steps, ToolId.BLACK: dark_squares, ToolId.GREY_BAND: detail, ToolId.WHITES: bright_rows,
    ToolId.BRIGHTNESS: paper_light, ToolId.HOLDS: lit_round}
_OF_STEP: Final[dict[StepId, Callable[[Screen], Drawing]]] = {
    StepId.HANG: card_box, StepId.DARK: dark_squares, StepId.DARK_FIX: dark_squares, StepId.HOLDS: lit_round}


def picture(tool: ToolId, step: StepId, screen: Screen, *, dark: bool = False) -> Drawing:
    """What the Frame shows at any step of a tool of the TV. `dark`: the look whether it holds has
    turned the picture round the ring dark."""
    return paper_light_in(screen, 0) if dark else _OF_STEP.get(step, _OF_TOOL[tool])(screen)


__all__ = ["BLACK_CODES", "BLUE_CODES", "DARK_ENOUGH", "GREY_CODES", "LINES", "PAPER_CODES", "PAPER_LIGHT", "WHITE_CODES", "WHITE_ENOUGH", "WHITE_ROWS",
           "bright_rows", "dark_squares", "detail", "grey_steps", "paper_light", "paper_light_in", "picture", "ring"]
