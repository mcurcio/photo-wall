"""A still as a Player shows it (decision 0068): an sRGB JPEG of the size asked for, upright, holding pixels only.
Nothing is made larger than it was."""
from __future__ import annotations

import io
import warnings
from pathlib import Path
from typing import Final

from PIL import Image, ImageOps

from central.photo_library.rendition import FrameNeed, copy_edge, need_at
from media.limits import STILL_FORMATS
from media.models import MediaError
from media.srgb import srgb_pixels
from media.work.model import NotDone, Picture

QUALITY: Final = 92
PIXELS_ON_A_PI: Final = 16_000_000
"""The most pixels a Pi decodes at once: a 12-megapixel photo at its full size. A larger JPEG is decoded at a half, a
quarter or an eighth of its size, by libjpeg itself; a larger photo of another kind is refused."""
_SIDEWAYS: Final = frozenset({5, 6, 7, 8})


def picture_of(file: Path, need: FrameNeed, pixels_max: int) -> Picture:
    """NotDone `unreadable` for a file that is no still this can show."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)      # bounded below, by `pixels_max`
            Image.init()
            with Image.open(file, formats=[each for each in STILL_FORMATS if each in Image.OPEN]) as image:
                size = _stored_size(image, need)
                _decode_near(image, size, pixels_max)
                icc = image.info.get("icc_profile")
                small = image.convert("RGB")
            if small.size != size:
                small = small.resize(size, Image.Resampling.LANCZOS, reducing_gap=2.0)
            pixels = srgb_pixels(ImageOps.exif_transpose(small), icc)
            output = io.BytesIO()
            pixels.save(output, "JPEG", quality=QUALITY)
    except (MediaError, OSError, ValueError, SyntaxError, MemoryError, Image.DecompressionBombError):
        raise NotDone("unreadable") from None
    return Picture(output.getvalue(), pixels.width, pixels.height)


def _stored_size(image: Image.Image, need: FrameNeed) -> tuple[int, int]:
    """The size to make it, as its file stores it (before its turn)."""
    sideways = image.getexif().get(0x0112, 1) in _SIDEWAYS
    upright = (image.height, image.width) if sideways else image.size
    edge = copy_edge(upright, need)
    if edge >= max(upright):
        return image.size
    asked = need_at(upright, edge)
    return (asked.height, asked.width) if sideways else (asked.width, asked.height)


def _decode_near(image: Image.Image, size: tuple[int, int], pixels_max: int) -> None:
    """Ask the decoder for no more than is used, where it can (JPEG), and refuse what is still too much."""
    if image.format == "JPEG":
        width, height = image.size
        part = next((part for part in (1, 2, 4) if (width // (2 * part) < size[0] or height // (2 * part) < size[1])
                     and width * height <= pixels_max * part**2), 8)
        if part > 1:
            image.draft("RGB", (width // part, height // part))
    if image.width * image.height > pixels_max + image.width + image.height:          # its size is rounded up
        raise NotDone("unreadable")


__all__ = ["PIXELS_ON_A_PI", "QUALITY", "picture_of"]
