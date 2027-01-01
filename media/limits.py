"""What Photo Wall accepts of a library's photo, and the decoders that read a still: read by the
preparation (media/prepare.py) and by the Immich client's fetch (media/immich.py), so the client needs
no preparation tool where nothing is prepared (a Pi's own show, decision 0063)."""
from __future__ import annotations

from typing import Final

from pydantic import Field

from contracts.models import Model, Positive

# The Pillow decoders of STILL_MEDIA_TYPES (central/photo_library/policy.py). HEIF needs pillow-heif's
# opener registered, which media/prepare.py does.
STILL_FORMATS: Final = ("JPEG", "PNG", "WEBP", "HEIF", "AVIF")
LENGTHS_AGREE: Final = .15
"""Seconds between a video's length as the library says it and as its file does; further apart, they are not one video."""


class PreparationLimits(Model):
    """What preparation accepts; the home of the size bounds the Immich client's fetch also
    checks (media.immich.LibraryLimits reads its defaults from here)."""

    max_original_bytes: int = Field(default=256 * 1024**2, ge=1, strict=True)
    max_pixels: int = Field(default=64_000_000, ge=1, strict=True)
    max_dimension: int = Field(default=16384, ge=1, strict=True)
    max_video_seconds: Positive = 300
    # A copy up to `max_pixels` (64 MP) at about 6 bits a pixel: a photo kept at its readable
    # size (central/wall_plan/fit_settings.py `scaled_copy_ratio`) may be that large. Not measured.
    max_image_bytes: int = Field(default=48 * 1024**2, ge=1, strict=True)
    max_video_bytes: int = Field(default=256 * 1024**2, ge=1, strict=True)
    max_staging_bytes: int = Field(default=512 * 1024**2, ge=1, strict=True)
    # One preparation's whole time, the watched steps apart: converting a video and checking every
    # picture of a copy take as long as the video needs, and stop when `stall_seconds` pass with
    # no new picture (decision 0045).
    wall_seconds: Positive = 180
    stall_seconds: Positive = 60
    probe_seconds: Positive = 15
    max_tool_output_bytes: int = Field(default=64 * 1024, ge=1, strict=True)
    cpu_seconds: Positive = 180
    # x265 needs more than 1 GiB of address space for a 1080p copy (malloc fails at 1 GiB, measured
    # 2026-10-18 in the pinned media image); 2 GiB is the S4 page's sanctioned limit.
    memory_bytes: int = Field(default=2 * 1024**3, ge=64 * 1024**2, strict=True)
    threads: int = Field(default=1, ge=1, le=4, strict=True)
    # Render planes S4: the HEVC encoder's threads (x265's pool). Measured 2026-10-18: x265 costs
    # ~1.8x the H.264 encoder's CPU, and 4 threads cut its wall time ~3.5x.
    video_threads: int = Field(default=4, ge=1, le=8, strict=True)
