"""A still's colours as sRGB: what its ICC profile means, and the pixels converted. Used by the preparation's
bounded inspector (media/prepare.py) and by a Pi for its own show (appliance/content/making/picture.py)."""
from __future__ import annotations

import io
import itertools
import struct
from typing import Final, Literal

from PIL import Image, ImageCms

from media.models import MediaError

# H.273 transfer characteristics of HDR stills Photo Wall does not tone-map: PQ and HLG.
HDR_TRANSFERS: Final = frozenset({16, 18})


def icc_kind(data: bytes) -> Literal["srgb", "rgb"]:
    """Whether an ICC profile is sRGB or another RGB profile LittleCMS converts from; anything
    else (not RGB, unreadable, a PQ or HLG transfer in its `cicp` tag) is unsupported_color.
    Validate profile behavior, never an attacker-controlled profile description."""
    if len(data) > 1024**2:
        raise MediaError("preparation_limit", "incompatible")
    if _icc_transfer(data) in HDR_TRANSFERS:
        raise MediaError("unsupported_color", "incompatible")
    try:
        source = ImageCms.ImageCmsProfile(io.BytesIO(data))
        if source.profile.xcolor_space.strip() != "RGB":
            raise MediaError("unsupported_color", "incompatible")
        levels = list(range(0, 256, 16)) + [255]
        colors = list(itertools.product(levels, repeat=3)) + [(i, i, i) for i in range(256)]
        grid = Image.new("RGB", (len(colors), 1))
        grid.putdata(colors)
        transformed = ImageCms.profileToProfile(
            grid, source, ImageCms.createProfile("sRGB"), renderingIntent=1, outputMode="RGB",
        )
    except (ValueError, TypeError, OSError, ImageCms.PyCMSError):
        raise MediaError("unsupported_color", "incompatible") from None
    same = all(abs(a - b) <= 2 for a, b in zip(grid.tobytes(), transformed.tobytes(), strict=True))
    return "srgb" if same else "rgb"


def _icc_transfer(data: bytes) -> int | None:
    """The transfer characteristic of an ICC profile's `cicp` tag (ICC 4.4), if it has one."""
    if len(data) < 132:
        return None
    count = struct.unpack(">I", data[128:132])[0]
    for index in range(min(count, (len(data) - 132) // 12)):
        signature, offset, size = struct.unpack(">4sII", data[132 + 12 * index:144 + 12 * index])
        if signature == b"cicp" and size >= 12 and offset + 12 <= len(data):
            return data[offset + 9]
    return None


def srgb_pixels(pixels: Image.Image, icc: bytes | None) -> Image.Image:
    """RGB `pixels` in sRGB, in a new image that holds nothing else (no metadata): converted from the RGB
    profile `icc` by LittleCMS (perceptual intent) unless that is sRGB already or absent."""
    if icc and icc_kind(icc) == "rgb":
        pixels = ImageCms.profileToProfile(
            pixels, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"),
            renderingIntent=ImageCms.Intent.PERCEPTUAL, outputMode="RGB")
    clean = Image.new("RGB", pixels.size)
    clean.paste(pixels)
    return clean
