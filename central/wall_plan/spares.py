"""How many spare photos a Frame may hold (decision 0055). Pure.

A spare is a photo a Frame has shown, listed for it to repeat while Central is gone. While it is listed
no other Frame may show it, so spares are taken only from what the wall has left over: the photos that
fit the Frame, less every photo the wall plan places anywhere in its hour. A wall that needs all its
photos lists no spare.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from central.catalog import Candidate
from contracts.models import AfterEnd, Model
from contracts.photo_crop import PhotoCrop

SPARE_PHOTOS: Final = 12
"""The most spares a Frame lists: at an hour a photo, half a day before one repeats."""
SPARE_SHARE: Final = 4
"""Spares take at most one in this many of the photos left over."""

LastShown = Mapping[tuple[str, str], tuple[str, ...]]
"""For a Frame's id and a Scene's: the photos the Frame showed last in the Scene, newest first."""


class SpareSource(Model):
    """What a pass knows of the photos that could be spares: `shown` for the Frames whose Player reads
    spares, and each of those photos as it is now."""

    shown: dict[tuple[str, str], tuple[str, ...]] = {}
    candidates: dict[str, Candidate] = {}


class SpareCandidate(Model):
    """A photo its Frame may list as a spare: copied, and judged to fit there now."""

    candidate: Candidate
    crop: PhotoCrop
    after_end: AfterEnd


def spare_allowance(fitting: int, planned: int, frames: int) -> int:
    """How many spares one Frame may list: of the `fitting` photos of its Scene's pools, less the
    `planned` ones, a share split between the `frames` that draw on those pools."""
    return min(SPARE_PHOTOS, max(0, fitting - planned) // SPARE_SHARE // max(1, frames))


def enough_fitting(planned: int, frames: int) -> int:
    """The count of fitting photos past which more changes nothing (`spare_allowance`)."""
    return planned + SPARE_PHOTOS * SPARE_SHARE * max(1, frames)


__all__ = ["SPARE_PHOTOS", "LastShown", "SpareCandidate", "SpareSource", "enough_fitting", "spare_allowance"]
