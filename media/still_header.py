"""What a still's file says of it before its pixels are decoded: its turn, and the colours a HEIF or AVIF names."""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import Final

from PIL import Image

from media.models import MediaError
from media.srgb import HDR_TRANSFERS

SIDEWAYS: Final = frozenset({5, 6, 7, 8})
_SRGB_PRIMARIES: Final = frozenset({1, 2})


def turn_of(image: Image.Image) -> int:
    """An opened image's EXIF orientation. Pillow decodes the whole of a PNG to look for one behind its pixels: one
    that is not before them is not looked for."""
    if image.format == "PNG" and "exif" not in image.info:
        return 1
    return image.getexif().get(0x0112, 1)


def refuse_other_colours(path: Path, icc: bytes | None) -> None:
    """MediaError for a HEIF or AVIF whose colours are PQ or HLG, which nothing here tone-maps, or are not sRGB's with
    no profile that says how to convert them."""
    primaries, transfers = bmff_colour(path)
    if transfers & HDR_TRANSFERS or (not icc and primaries - _SRGB_PRIMARIES):
        raise MediaError("unsupported_color", "incompatible")


def bmff_colour(path: Path) -> tuple[set[int], set[int]]:
    """The colour primaries and transfer characteristics every `nclx` colour box of a HEIF or
    AVIF file's `meta` box names (ISO/IEC 23008-12; H.273 code points). Reads only the box
    headers and the `meta` box itself."""
    primaries: set[int] = set()
    transfers: set[int] = set()
    with path.open("rb") as stream:
        for _ in range(10000):
            header = stream.read(8)
            if len(header) < 8:
                return primaries, transfers
            size, kind = struct.unpack(">I4s", header)
            start = 8
            if size == 1:
                size, start = struct.unpack(">Q", stream.read(8))[0], 16
            elif size == 0:                       # the box runs to the end of the file
                size = start + 1024**2 + 1 if kind == b"meta" else 2**63
            if size < start:
                raise MediaError("preparation_invalid", "incompatible")
            if kind != b"meta":
                if size == 2**63:
                    return primaries, transfers
                stream.seek(size - start, os.SEEK_CUR)
                continue
            if size - start > 1024**2:
                raise MediaError("preparation_limit", "incompatible")
            box = stream.read(size - start)
            at = box.find(b"colrnclx")
            while at >= 0 and at + 14 <= len(box):
                primary, transfer = struct.unpack(">HH", box[at + 8:at + 12])
                primaries.add(primary)
                transfers.add(transfer)
                at = box.find(b"colrnclx", at + 8)
    raise MediaError("preparation_limit", "incompatible")


__all__ = ["SIDEWAYS", "bmff_colour", "refuse_other_colours", "turn_of"]
