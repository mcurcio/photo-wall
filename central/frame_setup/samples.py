"""The pictures on the phone: a step's test picture as the eye sees it from the seat, whole or with some
parts lighter or darker (decision 0066). Pure.

Built from the same places the Frame's drawing uses (drawings.py), so the two agree. A fine pattern is the
grey it looks like, and greys too dark or too near white to judge on a phone are spread out: the shape of a
fault is what a sample shows, never its size. Edges are kept as they are and only whole boxes shaded, since a
seam one pixel wide reads as a fault.
"""
from __future__ import annotations

from typing import Final, Literal

from central.frame_setup import drawings, reference
from central.frame_setup.curve import GreyCurve
from central.frame_setup.flow import Sitting, step_of
from central.frame_setup.model import Screen
from central.frame_setup.setup_file import Sample
from central.frame_setup.tools import STEPS, StepId
from contracts.drawing import DRIVE_MAX
from contracts.models import Model

SHADE: Final = .30                      # a part shaded by 1 changes by this much of full
CARD: Final = "#f6e7cf"                 # white paper under a warm lamp
PAPER: Final = (.965, .906, .812)        # the same on the screen
AS_LIGHT: Final = (.905, .915, .905)    # as light as the card, in a color of its own

Rect = tuple[float, float, float, float]


class SketchBox(Model):
    """Left, top, width and height in the screen's pixels. `kind`: lit, a paper card, or the dashed line that
    says where to look (drawn on the phone only)."""
    kind: Literal["lit", "card", "mark"]
    at: Rect
    fill: str | None = None


class Sketch(Model):
    """`view`: the part of the screen to show, as an SVG viewBox."""
    caption: str
    view: Rect
    screen: tuple[int, int]
    boxes: tuple[SketchBox, ...]


def _hex(red: float, green: float, blue: float) -> str:
    return "#" + "".join(f"{round(255 * min(1.0, max(0.0, channel))):02x}" for channel in (red, green, blue))


def _grey(value: float) -> str:
    return _hex(value, value, value)


def _lit(at: Rect, fill: str) -> SketchBox:
    return SketchBox(kind="lit", at=at, fill=fill)


def sketch(sitting: Sitting, screen: Screen, sample: Sample) -> Sketch:
    """The sitting's picture with `sample`'s parts shaded."""
    step = step_of(sitting)
    shade = [SHADE * sample.shade.get(part, 0.0) for part in range(max(1, STEPS[step].parts or 0))]
    picture: Rect = screen.picture
    boxes: list[SketchBox]
    view: Rect = (0, 0, screen.width, screen.height)
    match step:
        case StepId.TV_SETTINGS:
            boxes = [_lit(box[:4], _grey(box[5] / DRIVE_MAX)) for box in reference.grey_steps(screen)]
        case StepId.BLACK | StepId.BLACK_STILL | StepId.DARK | StepId.DARK_FIX:
            squares = reference.dark_squares(screen)
            boxes = [_lit(picture, _grey(shade[0])), *(
                _lit(box[:4], _grey(max(shade[0], .03 + .022 * k + shade[k + 1]))) for k, box in enumerate(squares))]
        case StepId.BAND | StepId.BAND_FIX | StepId.BAND_AGAIN:
            boxes = _band(screen, shade)
        case StepId.LINES | StepId.LINES_FIX:
            boxes, view = _line(screen, shade[0])
        case StepId.WHITES | StepId.CONTRAST_FIX | StepId.COLOUR_FIX:
            boxes = _stripes(screen, shade)
        case StepId.HOLDS | StepId.HOLDS_FIX | StepId.HOLDS_AGAIN:
            boxes = _steady(screen, shade)
        case StepId.GREYS | StepId.GREY_BACK:
            glance = drawings.glance(screen, GreyCurve())
            boxes = [box for k in range(4) for box in _square(glance[2 * k][:4], glance[2 * k + 1], shade[k])]
        case StepId.GREY_SQUARE:
            left, top, width, height = screen.picture
            side = min(width, height) / 3
            inner = (left + (width - side) / 2, top + (height - side) / 2, side, side)
            boxes = [_lit(picture, _grey(.6)), *([_lit(inner, _grey(.6 + shade[0]))] if shade[0] else [])]
        case StepId.SEAT_GLASS:
            left, top, width, height = screen.picture
            boxes = [_lit(picture, _grey(0))]
            if shade[0]:
                boxes.append(_lit((left + .62 * width, top + .16 * height, .16 * width, .26 * height), _hex(
                    *(3 * shade[0] * part for part in (1.0, .85, .6)))))
        case StepId.SEAT_EVEN | StepId.SEAT_ANGLE:
            boxes = _corners(screen, shade)
        case _ if STEPS[step].parts == 0:
            boxes = [_lit(picture, _grey(0)), *_hung(screen, sitting.hung if step is not StepId.LAMPS_OFF else ())]
            if step is StepId.LAMPS_OFF:
                boxes += [SketchBox(kind="card", at=drawings.cards(screen)[card].box, fill="#26231f") for card in sitting.hung]
        case _:
            boxes, view = _paper(screen, sitting, shade[0], AS_LIGHT if step is StepId.PAPER else PAPER)
    return Sketch(caption=sample.caption, view=view, screen=(screen.width, screen.height), boxes=tuple(boxes))


def _band(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """The five patches as one shape wherever neighbours look alike, over the thin lines; dashed round."""
    detail = reference.detail(screen)
    patches, lines = detail[1:6], detail[6:]
    boxes = [_lit(detail[0][:4], _grey(.5))]
    start = 0
    for k in range(1, 6):
        if k == 5 or shade[k] != shade[start]:
            left, top, _, height = patches[start][:4]
            boxes.append(_lit((left, top, patches[k - 1][0] + patches[k - 1][2] - left, height), _grey(.73 + shade[start])))
            start = k
    boxes += [_lit((*line[:2], max(line[2], screen.width / 400), line[3]), _grey(0)) for line in lines]
    left, top, _, height = patches[0][:4]
    edge = height * .12
    right = patches[4][0] + patches[4][2]
    boxes.append(SketchBox(kind="mark", at=(left - edge, top - edge, right - left + 2 * edge, height + 2 * edge)))
    return boxes


def _line(screen: Screen, shade: float) -> tuple[list[SketchBox], Rect]:
    """One thin line, seen from close by, and the glow sharpening draws along it."""
    _, top, thick, tall = reference.detail(screen)[-1][:4]
    left = reference.detail(screen)[-1][0]
    close = 20.0 * thick
    view = (left + thick / 2 - close / 2, float(top + tall // 4), close, close * .5)
    glow = [] if shade == 0 else [_lit((left - 1.5 * thick, view[1], 4.0 * thick, view[3]), _grey(.5 + 1.5 * shade))]
    return [_lit(view, _grey(.5)), *glow, _lit((left, view[1], thick, view[3]), _grey(0))], view


def _stripes(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """White, red, green and blue, each with its squares getting closer to the stripe's own color."""
    grounds = ((1, 1, 1), (1, .1, .1), (.1, .9, .1), (.2, .3, 1))
    row = len(reference.WHITE_CODES) + 1
    boxes = []
    for k, box in enumerate(reference.bright_rows(screen)):
        ground, square = grounds[k // row], k % row - 1
        share = 1.0 if square < 0 else min(1.0, .70 + .045 * square + shade[k // row * (row - 1) + square])
        boxes.append(_lit(box[:4], _hex(*(channel * share for channel in ground))))
    return boxes


def _steady(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """The ring round the card while the picture is dark, and while it is light, side by side."""
    left, top, width, height = screen.picture
    half, tall = width / 2, height * .44
    wide = min(tall * .7, half * .3)
    boxes = []
    for k, around in enumerate((_grey(0), _grey(1))):
        start = left + k * half
        boxes += [_lit((start, top, half, height), around),
                  _lit((start + (half - 2.4 * wide) / 2, top, 2.4 * wide, tall + .7 * wide), _hex(*(channel + shade[k] for channel in AS_LIGHT))),
                  SketchBox(kind="card", at=(start + (half - wide) / 2, top, wide, tall), fill=CARD)]
    return boxes


def _square(area: Rect, inner: tuple[int, ...], shade: float) -> list[SketchBox]:
    """An area, and the box in it only when it can be told from the area."""
    grey = inner[5] / 65535
    box = (float(inner[0]), float(inner[1]), float(inner[2]), float(inner[3]))
    return [_lit(area, _grey(grey)), *([_lit(box, _grey(grey + shade))] if shade else [])]


def _corners(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """Plain grey: part 0 all of it, 1 to 4 the corners, from the top left, reading on."""
    left, top, width, height = screen.picture
    wide, tall = width * .3, height * .36
    return [_lit(screen.picture, _grey(.5 + shade[0])), *(
        _lit((left + (width - wide) * (k % 2), top + (height - tall) * (k // 2), wide, tall), _grey(.5 + shade[0] + shade[k + 1]))
        for k in range(4) if shade[k + 1])]


def _hung(screen: Screen, hung: tuple[int, ...]) -> list[SketchBox]:
    """Cards over the boxes they hang in."""
    places = drawings.cards(screen)
    return [box for card in hung for box in (
        _lit(places[card].box, _grey(.75)), SketchBox(kind="card", at=_hanging(places[card].box), fill=CARD))]


def _hanging(box: tuple[int, int, int, int]) -> Rect:
    """The card inside its box: the box's line stays in sight."""
    x, y, wide, tall = box
    line = wide * .05
    return x + line, y + line, wide - 2 * line, tall - 2 * line


def _paper(screen: Screen, sitting: Sitting, shade: float, lit: tuple[float, float, float]) -> tuple[list[SketchBox], Rect]:
    """Close up: the card being matched, and the screen round it."""
    x, y, wide, tall = drawings.cards(screen)[sitting.card].box
    boxes = [_lit(screen.picture, _hex(*(channel + shade for channel in lit))), SketchBox(kind="card", at=(x, y, wide, tall), fill=CARD)]
    left, top = max(0.0, x - 2.2 * wide), max(0.0, y - .6 * tall)
    return boxes, (left, top, min(5.4 * wide, screen.width - left), min(2.2 * tall, screen.height - top))


__all__ = ["Sketch", "SketchBox", "sketch"]
