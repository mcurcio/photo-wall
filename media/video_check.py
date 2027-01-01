"""Whether a video already is what the Pi plays (decision 0045): the check that decides between
repackaging it (its pictures untouched) and converting it. Pure; `media/prepare.py` and, on a Pi, `media/work/mp4.py` read the
facts and refuses what cannot be shown at all (HDR, damage, over a limit) before asking.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from contracts.playback_profile import PlaybackProfile

# A phone's 30 fps recording averages a little above or below 30.
_FPS_TOLERANCE: Final = 0.5


class Mismatch(StrEnum):
    """Why a video must be converted; recorded on its copy (`MediaReady.converted_because`)."""

    CODEC = "codec"                      # not HEVC (H.264, most often)
    CODEC_PROFILE = "codec_profile"      # 10-bit, 4:2:2 and the like
    LEVEL = "level"
    SIZE = "size"
    FRAME_RATE = "frame_rate"
    BYTES = "bytes"
    KEYFRAME_GAP = "keyframe_gap"
    COLOUR_RANGE = "colour_range"        # full range
    ROTATED = "rotated"                  # stored on its side, with a note to turn it
    PIXEL_SHAPE = "pixel_shape"          # pixels that are not square
    REPACKAGE_FAILED = "repackage_failed"  # it looked right, but its clean copy did not


@dataclass(frozen=True, slots=True)
class VideoFacts:
    """One video file, in ffprobe's words."""

    codec: str
    codec_profile: str
    level: int
    pixel_format: str
    full_range: bool
    width: int
    height: int
    sar: float
    orientation: int       # EXIF's numbers; 1 is upright
    fps: float
    duration: float


def mismatches(video: VideoFacts, profile: PlaybackProfile, *, size_bytes: int,
               keyframe_gap: float) -> tuple[Mismatch, ...]:
    """Everything about `video` that `profile` does not take, in `Mismatch` order; () fits."""
    found = {
        Mismatch.CODEC: video.codec != profile.codec,
        Mismatch.CODEC_PROFILE: (video.codec == profile.codec
                                 and (video.codec_profile != profile.codec_profile
                                      or video.pixel_format != profile.pixel_format)),
        # Levels are numbered per codec: another codec's says nothing here.
        Mismatch.LEVEL: (video.codec == profile.codec
                         and not 0 < video.level <= profile.max_level),
        Mismatch.SIZE: (max(video.width, video.height) > profile.long_edge
                        or video.width * video.height > profile.max_pixels),
        Mismatch.FRAME_RATE: video.fps > profile.max_fps + _FPS_TOLERANCE,
        Mismatch.BYTES: size_bytes > profile.max_bytes,
        Mismatch.KEYFRAME_GAP: keyframe_gap > profile.max_keyframe_gap,
        Mismatch.COLOUR_RANGE: video.full_range != profile.full_range,
        Mismatch.ROTATED: video.orientation != 1,
        Mismatch.PIXEL_SHAPE: video.sar != 1,
    }
    return tuple(reason for reason, holds in found.items() if holds)
