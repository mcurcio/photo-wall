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

PIXELS_MAX: Final = 16_000_000
"""A larger preview (Immich set far above its default) is refused: this program's memory is small."""
QUALITY: Final = 92
OWN_RECIPE: Final = hashlib.sha256(b"photo-wall own show: preview, sRGB JPEG 92, 1").hexdigest()
"""Names what `own_picture` makes, apart from every copy of Central's; new when it makes something else."""


def own_picture(asset_id: str, copy: Path) -> tuple[Variant, bytes]:
    """MediaError for a copy that is no still this program shows."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(copy, formats=("JPEG", "WEBP", "PNG")) as image:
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
