"""One of Immich's preview copies as the Player shows it: an sRGB JPEG holding pixels only. The preview is
small (1,440 pixels on its long edge unless Immich is set otherwise), so it is decoded here, in memory."""
from __future__ import annotations

import hashlib
import io
import warnings
from pathlib import Path
from typing import Final

from PIL import Image, ImageOps

from contracts.models import Variant
from media.models import MediaError
from media.srgb import srgb_pixels

PIXELS_MAX: Final = 2_500_000
"""The most pixels it decodes: this program's memory is small. A larger JPEG (Immich's preview set above its
default) is decoded at a half, a quarter or an eighth of its size, by libjpeg itself; any other is refused."""
QUALITY: Final = 92
OWN_RECIPE: Final = hashlib.sha256(b"photo-wall own show: preview, sRGB JPEG 92, 1").hexdigest()
"""Names what `own_picture` makes, apart from every copy of Central's; new when it makes something else."""


def own_picture(asset_id: str, copy: Path) -> tuple[Variant, bytes]:
    """MediaError for a copy that is no still this program shows."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(copy, formats=("JPEG", "WEBP", "PNG")) as image:
                scale = next((part for part in (1, 2, 4, 8) if image.width * image.height <= PIXELS_MAX * part**2), 8)
                if scale > 1:
                    image.draft(None, (image.width // scale, image.height // scale))
                if image.width * image.height > PIXELS_MAX or image.mode not in ("RGB", "L"):
                    raise MediaError("unsupported_media", "incompatible")
                icc = image.info.get("icc_profile")
                pixels = srgb_pixels(ImageOps.exif_transpose(image).convert("RGB"), icc)
        output = io.BytesIO()
        pixels.save(output, "JPEG", quality=QUALITY)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise MediaError("unsupported_media", "incompatible") from None
    data = output.getvalue()
    return Variant(asset_id=asset_id, recipe_id=OWN_RECIPE, sha256=hashlib.sha256(data).hexdigest(), size=len(data),
                   media_type="image/jpeg", width=pixels.width, height=pixels.height), data


__all__ = ["OWN_RECIPE", "PIXELS_MAX", "own_picture"]
