"""The pictures on the phone: a step's test picture as the eye sees it from the seat, whole or with some
parts lighter or darker (decision 0066). Pure.

Built from the same places the Frame's drawing uses (drawings.py), so the two agree. A fine pattern is the
grey it looks like, and greys too dark or too near white to judge on a phone are spread out: the shape of a
fault is what a sample shows, never its size. Edges are kept as they are and only whole boxes shaded, since a
seam one pixel wide reads as a fault.
"""
from __future__ import annotations

from typing import Final, Literal

from central.frame_setup import drawings
from central.frame_setup.curve import GreyCurve
from central.frame_setup.flow import Sitting, step_of
from central.frame_setup.model import Screen
from central.frame_setup.setup_file import Sample
from central.frame_setup.tools import STEPS, StepId, ToolId
from contracts.models import Model

SHADE: Final = .30                      # a part shaded by 1 changes by this much of full
CARD: Final = "#f6e7cf"                 # white paper under a warm lamp
ROUND_PATCH: Final = "#6b6b6b"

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
        case StepId.BLACK | StepId.BLACK_STILL:
            squares = drawings.first_squares(screen)
            boxes = [_lit(picture, _grey(shade[0])), *(
                _lit(box[:4], _grey(max(shade[0], .03 + .022 * k + shade[k + 1]))) for k, box in enumerate(squares))]
        case StepId.BAND | StepId.BAND_AGAIN:
            boxes = _band(screen, shade)
        case StepId.HOLDS | StepId.HOLDS_AGAIN:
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
        case StepId.WHITES:
            ground = ((1, 1, 1), (1, .1, .1), (.1, .9, .1), (.2, .3, 1))[sitting.row]
            squares = drawings.near_white(screen, sitting.row)[1:]
            boxes = [_lit(picture, _hex(*ground)), *(
                _lit(box[:4], _hex(*(channel * min(1.0, .70 + .034 * k + shade[k]) for channel in ground)))
                for k, box in enumerate(squares))]
        case _ if STEPS[step].parts == 0:
            boxes = [_lit(picture, _grey(0)), *_hung(screen, sitting.hung if step is not StepId.LAMPS_OFF else ())]
            if step is StepId.LAMPS_OFF:
                boxes += [SketchBox(kind="card", at=drawings.cards(screen)[card].box, fill="#26231f") for card in sitting.hung]
        case _:
            boxes, view = _paper(screen, sitting, shade[0])
    return Sketch(caption=sample.caption, view=view, screen=(screen.width, screen.height), boxes=tuple(boxes))


def _band(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """The five patches as one shape wherever neighbours look alike, over the thin lines; dashed round."""
    detail = drawings.detail(screen)
    patches, lines = detail[1:6], detail[6:]
    boxes = [_lit(detail[0][:4], _grey(.35))]
    start = 0
    for k in range(1, 6):
        if k == 5 or shade[k] != shade[start]:
            left, top, _, height = patches[start][:4]
            boxes.append(_lit((left, top, patches[k - 1][0] + patches[k - 1][2] - left, height), _grey(.73 + shade[start])))
            start = k
    boxes += [_lit((*line[:2], max(line[2], screen.width / 400), line[3]), _grey(1 if k % 2 == 0 else 0))
              for k, line in enumerate(lines)]
    left, top, _, height = patches[0][:4]
    edge = height * .12
    right = patches[4][0] + patches[4][2]
    boxes.append(SketchBox(kind="mark", at=(left - edge, top - edge, right - left + 2 * edge, height + 2 * edge)))
    return boxes


def _steady(screen: Screen, shade: list[float]) -> list[SketchBox]:
    """The patch while the picture round it is dark, and while it is bright, side by side."""
    left, top, width, height = screen.picture
    half = width / 2
    wide, tall = half * .46, height * .46
    return [box for k in range(2) for box in (
        _lit((left + k * half, top, half, height), _grey(k)),
        _lit((left + k * half + (half - wide) / 2, top + (height - tall) / 2, wide, tall), _grey(.5 + shade[k])))]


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


def _paper(screen: Screen, sitting: Sitting, shade: float) -> tuple[list[SketchBox], Rect]:
    """Close up: the card being matched, and the screen round it, which is the paper's colour when right."""
    x, y, wide, tall = drawings.cards(screen)[sitting.card].box
    whole = sitting.tool is not ToolId.BRIGHTNESS
    lit = _hex(*(channel + shade for channel in (.965, .906, .812)))
    margin = wide / 2
    boxes = [_lit(screen.picture, lit if whole else ROUND_PATCH),
             _lit((x - margin, max(0, y - margin), 2 * wide, tall + 2 * margin - max(0, margin - y)), lit),
             SketchBox(kind="card", at=(x, y, wide, tall), fill=CARD)]
    left, top = max(0.0, x - 2.2 * wide), max(0.0, y - .6 * tall)
    return boxes, (left, top, min(5.4 * wide, screen.width - left), min(2.2 * tall, screen.height - top))


__all__ = ["Sketch", "SketchBox", "sketch"]
