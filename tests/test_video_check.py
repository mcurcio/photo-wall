"""The one check that decides between repackaging a video and converting it (decision 0045)."""

from dataclasses import replace

import pytest

from appliance.kernel.capacity import MEDIA_CACHE_BYTES
from contracts.playback_profile import PI_5, PlaybackProfile
from media.video_check import Mismatch, VideoFacts, mismatches

FITS = VideoFacts(codec="hevc", codec_profile="Main", level=123, pixel_format="yuv420p",
                  full_range=False, width=1920, height=1080, sar=1, orientation=1, fps=30.02,
                  duration=20)


def judged(profile=PI_5, *, size_bytes=PI_5.max_bytes, keyframe_gap=PI_5.max_keyframe_gap, **changes):
    return mismatches(replace(FITS, **changes), profile, size_bytes=size_bytes,
                      keyframe_gap=keyframe_gap)


@pytest.mark.parametrize("changes", [
    {}, {"width": 1080, "height": 1920}, {"width": 1440, "height": 1440}, {"level": 90},
])
def test_a_video_at_or_under_every_limit_fits(changes):
    assert judged(**changes) == ()


@pytest.mark.parametrize(("changes", "because"), [
    # H.264 numbers its levels and names its profiles its own way: only the codec is wrong.
    (dict(codec="h264", codec_profile="High", level=42), Mismatch.CODEC),
    (dict(codec_profile="Main 10", pixel_format="yuv420p10le"), Mismatch.CODEC_PROFILE),
    (dict(level=150), Mismatch.LEVEL), (dict(level=0), Mismatch.LEVEL),
    (dict(width=1922), Mismatch.SIZE), (dict(width=1600, height=1300), Mismatch.SIZE),
    (dict(fps=59.94), Mismatch.FRAME_RATE), (dict(size_bytes=PI_5.max_bytes + 1), Mismatch.BYTES),
    (dict(keyframe_gap=4.1), Mismatch.KEYFRAME_GAP), (dict(full_range=True), Mismatch.COLOUR_RANGE),
    (dict(orientation=6), Mismatch.ROTATED), (dict(sar=1.5), Mismatch.PIXEL_SHAPE),
])
def test_one_thing_wrong_is_the_one_reason(changes, because):
    assert judged(**changes) == (because,)


def test_every_reason_is_given():
    assert judged(codec="h264", width=3840, height=2160, fps=60) == (
        Mismatch.CODEC, Mismatch.SIZE, Mismatch.FRAME_RATE)


def test_a_raised_limit_lets_the_larger_video_through():
    larger = PlaybackProfile(long_edge=3840, max_pixels=3840 * 2160, max_level=153)
    assert judged(larger, width=3840, height=2160, level=150) == ()


def test_five_minutes_of_the_heaviest_minute_long_videos_fit_the_pis_media_cache():
    """The one playing and the five Central offers ahead (appliance/kernel/capacity.py)."""
    assert 6 * PI_5.max_bytes <= MEDIA_CACHE_BYTES
