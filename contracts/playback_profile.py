"""What a Player can play: the one definition Central's worker prepares videos by and the Player
builds its decoder from (decision 0045).

A `PlaybackProfile` states facts about the hardware a video meets on the wall; a video that fits
it is kept as it is, picture for picture. The worker's recipe holds the profile, so a changed limit
names, and makes, every video's copy again. Raise one only on a bench result (docs/runbook.md, the
render bench), and with what it rests on: the Pi's media cache for `max_bytes`, the worker's memory
(`PreparationLimits.memory_bytes` and its container's) for a larger picture.
"""

from __future__ import annotations

from typing import Final, Literal

from pydantic import Field

from contracts.models import Model, Positive


class PlaybackProfile(Model):
    """The videos one kind of Player plays. Every limit is inclusive; a frame rate may
    average half a frame over (`media/video_check.py`), as a phone's recording does."""

    codec: Literal["hevc"] = "hevc"
    codec_profile: Literal["Main"] = "Main"           # 8-bit 4:2:0
    pixel_format: Literal["yuv420p"] = "yuv420p"
    full_range: Literal[False] = False
    max_level: int = Field(default=123, ge=30, le=186, strict=True)        # 30 x the level: 4.1
    long_edge: int = Field(default=1920, ge=2, le=4096, strict=True)
    max_pixels: int = Field(default=2_073_600, ge=4, le=4096 * 2160, strict=True)
    max_fps: Positive = Field(default=30, le=60)
    # The most a video kept as it is may weigh, and what a conversion aims under: the one playing
    # and five minutes of one-minute videos ahead fit the Pi's media cache
    # (appliance/kernel/capacity.py `MEDIA_CACHE_BYTES`; tests/test_video_check.py).
    max_bytes: int = Field(default=32 * 1024**2, ge=1, strict=True)
    # A Player joins a playing video at a key frame, so this is the furthest off it may start.
    max_keyframe_gap: Positive = Field(default=4, le=10)


# The Raspberry Pi 5's hardware decoder at what the bench has shown (decision 0029).
PI_5: Final = PlaybackProfile()
