"""Immich's face boxes as fractions of the photo: what the fit rule (central/wall_plan/fit.py) keeps whole.
Central's measurement (media/key_content.py) and a Pi's own show (decision 0063) read faces here alike."""
from __future__ import annotations

from collections.abc import Sequence

from central.wall_plan.key_content import UnitBox
from media.library_client import FaceBox


def faces_of(boxes: Sequence[FaceBox]) -> tuple[UnitBox, ...]:
    """The faces as fractions of the upright, edited image, clamped to it and unpadded, in Immich's order; a
    degenerate box is left out. Pure."""
    faces: list[UnitBox] = []
    for box in boxes:
        left, right = box.x1 / box.image_width, box.x2 / box.image_width
        top, bottom = box.y1 / box.image_height, box.y2 / box.image_height
        left, top, right, bottom = max(0.0, left), max(0.0, top), min(1.0, right), min(1.0, bottom)
        if right <= left or bottom <= top:
            continue
        faces.append(UnitBox(left=left, top=top, right=right, bottom=bottom))
    return tuple(faces)
