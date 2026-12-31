"""Real local FFmpeg/Pillow preparation checks using public generated fixtures.

This verifies native conversion on the executing host, not Pi playback or the
production container build. Every image and video is generated under tmp_path.
"""

import asyncio
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from uuid import UUID

import pytest

from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed
from contracts.playback_profile import PlaybackProfile
from contracts.time import ManualClock
from media.models import MediaError
from media.prepare import (
    ConversionNeeded,
    HouseRecipes,
    PreparationLimits,
    Preparer,
    StillRecipe,
    VideoRecipe,
    recipe_id,
)

NEED = FrameNeed(aspect=16 / 9, width=1920, height=1080)

try:
    from PIL import Image, ImageChops, ImageCms, ImageDraw, ImageOps, ImageStat
except ImportError:
    Image = ImageChops = ImageCms = ImageDraw = ImageOps = ImageStat = None


@pytest.fixture(scope="session")
def native_tools():
    if Image is None:
        pytest.skip("Pillow is required for real preparation integration tests")
    paths = []
    for name in ("ffmpeg", "ffprobe"):
        path = shutil.which(name)
        if path is None and Path(f"/opt/homebrew/bin/{name}").is_file():
            path = f"/opt/homebrew/bin/{name}"
        if path is None:
            pytest.skip(f"{name} is required for real preparation integration tests")
        paths.append(path)
    return tuple(paths)


def run_tool(arguments):
    result = subprocess.run(arguments, capture_output=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr.decode(errors="replace")[-2000:]
    return result.stdout


def probe(path, tools):
    return json.loads(run_tool([
        tools[1], "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
    ]))


def original_asset(path, *, width=96, height=64, orientation=1, kind="image", duration=None):
    """The pool photo whose fetched file is `path` (its size as Immich shows it: upright)."""
    upright = (height, width) if orientation >= 5 else (width, height)
    return LibraryAsset(connection_ref="fixture", upstream_id=str(UUID(int=1)),
                        revision=hashlib.sha1(path.read_bytes()).hexdigest(), kind=kind,
                        taken_at=1767225600, width=upright[0], height=upright[1],
                        duration=duration)


def fetched(asset, path):
    """The rendition preparation reads: `path` as the worker fetched it for `asset`."""
    return rendition_of(path, rendition="original" if asset.kind == "video" else "preview",
                        media_type="video/mp4" if asset.kind == "video" else "image/jpeg",
                        width=asset.width, height=asset.height)


def preparer(tools, **changes):
    return Preparer(ffmpeg=tools[0], ffprobe=tools[1], clock=ManualClock(1767225600), **changes)


def prepare(tools, asset, original, destination, **changes):
    return asyncio.run(preparer(tools, **changes).prepare_rendition(
        asset, fetched(asset, original), destination))


def corners(size=(96, 64)):
    image = Image.new("RGB", size)
    width, height = size
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width // 2 - 1, height // 2 - 1), fill=(230, 25, 35))
    draw.rectangle((width // 2, 0, width - 1, height // 2 - 1), fill=(25, 215, 50))
    draw.rectangle((0, height // 2, width // 2 - 1, height - 1), fill=(30, 45, 225))
    draw.rectangle((width // 2, height // 2, width - 1, height - 1), fill=(225, 205, 30))
    draw.rectangle((width // 8, height // 8, width // 4, height // 4), fill="white")
    return image


def save_jpeg(path, *, orientation=1, size=(96, 64), **options):
    exif = Image.Exif()
    exif[274] = orientation
    exif[270] = "PUBLIC_SYNTHETIC_PRIVATE_METADATA_MARKER"
    corners(size).save(path, "JPEG", quality=96, subsampling=0, exif=exif, **options)
    return original_asset(path, width=size[0], height=size[1], orientation=orientation)


def assert_same_pixels(actual, expected, tolerance=10):
    assert actual.size == expected.size
    difference = ImageChops.difference(actual.convert("RGB"), expected.convert("RGB"))
    assert max(ImageStat.Stat(difference).mean) < tolerance


def assert_variant_file(result, destination, source_bytes):
    assert result.path == destination
    assert destination.is_file()
    data = destination.read_bytes()
    assert result.ready.size == len(data)
    assert result.ready.sha256 == hashlib.sha256(data).hexdigest()
    assert result.original_sha256 == hashlib.sha256(source_bytes).hexdigest()
    assert result.build is not None


@pytest.mark.parametrize("orientation", range(1, 9))
def test_all_exif_orientations_match_decoded_original_exactly_once(tmp_path, native_tools, orientation):
    source = tmp_path / "original.jpg"
    destination = tmp_path / "variant.jpg"
    asset = save_jpeg(source, orientation=orientation)
    original_bytes = source.read_bytes()
    with Image.open(source) as decoded:
        expected = ImageOps.exif_transpose(decoded).convert("RGB")

    result = prepare(native_tools, asset, source, destination)
    assert_variant_file(result, destination, original_bytes)
    assert result.ready.media_type == "image/jpeg"
    assert result.ready.duration is None
    assert (result.ready.width, result.ready.height) == expected.size
    assert source.read_bytes() == original_bytes
    with Image.open(destination) as output:
        output.load()
        assert output.format == "JPEG"
        assert output.getexif().get(274, 1) == 1
        assert 270 not in output.getexif()
        assert_same_pixels(output, expected)
    assert b"PUBLIC_SYNTHETIC_PRIVATE_METADATA_MARKER" not in destination.read_bytes()


def test_still_resize_preserves_aspect_ratio_and_does_not_upscale(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source, size=(240, 120))
    small = prepare(native_tools, asset, source, tmp_path / "small.jpg",
                    recipes=HouseRecipes(still=StillRecipe(long_edge=80)))
    assert (small.ready.width, small.ready.height) == (80, 40)
    native = prepare(native_tools, asset, source, tmp_path / "native.jpg")
    assert (native.ready.width, native.ready.height) == (240, 120)


def test_recipe_identity_is_stable_and_changes_with_quality_while_the_build_is_reused(
        tmp_path, native_tools):
    """A variant's recipe id names the recipe values and the need only (`recipe_id`); the build
    a preparation reports is the same for the same tools."""
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source)
    first = prepare(native_tools, asset, source, tmp_path / "first.jpg")
    same = prepare(native_tools, asset, source, tmp_path / "same.jpg")
    assert first.build == same.build
    assert recipe_id(StillRecipe(), NEED) == recipe_id(StillRecipe(), NEED)
    assert recipe_id(StillRecipe(), NEED) != recipe_id(StillRecipe(jpeg_quality=7), NEED)


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def save_truecolor_16bit_png(path):
    # Pillow exposes this legal 16-bit RGB PNG as RGB; IHDR must still be inspected.
    width, height = 96, 64
    row = b"\x00" + struct.pack(">HHH", 50000, 20000, 10000) * width
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, 2, 0, 0, 0))
        + png_chunk(b"IDAT", zlib.compress(row * height))
        + png_chunk(b"IEND", b"")
    )


def nonidentity_rgb_profile():
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    # Retain a valid RGB profile and its sRGB name while changing a red colorant.
    # The declared name therefore cannot replace a transform-based color check.
    count = struct.unpack_from(">I", profile, 128)[0]
    for index in range(count):
        position = 132 + index * 12
        if profile[position:position + 4] == b"rXYZ":
            offset = struct.unpack_from(">I", profile, position + 4)[0]
            red_x = struct.unpack_from(">i", profile, offset + 8)[0]
            struct.pack_into(">i", profile, offset + 8, red_x * 3 // 2)
            return bytes(profile)
    raise AssertionError("synthetic sRGB profile lacks its red colorant")


@pytest.mark.parametrize("profile", [
    "alpha", "animated", "rgb16", "cmyk", "hdr_png", "conflicting_gamma",
])
def test_unsupported_still_formats_and_color_are_rejected(tmp_path, native_tools, profile):
    source = tmp_path / "original"
    destination = tmp_path / "variant.jpg"
    if profile == "alpha":
        corners().convert("RGBA").save(source, "PNG")
    elif profile == "animated":
        corners().save(source, "PNG", save_all=True, append_images=[corners().transpose(Image.Transpose.FLIP_LEFT_RIGHT)],
                       duration=100, loop=0)
    elif profile == "rgb16":
        save_truecolor_16bit_png(source)
        with Image.open(source) as decoded:
            assert decoded.mode == "RGB"
    elif profile == "cmyk":
        corners().convert("CMYK").save(source, "JPEG")
    else:
        corners().save(source, "PNG")
        raw = source.read_bytes()
        chunk = png_chunk(b"cICP", bytes([9, 16, 9, 1])) if profile == "hdr_png" else png_chunk(
            b"gAMA", struct.pack(">I", 100000),
        )
        source.write_bytes(raw[:33] + chunk + raw[33:])
    with pytest.raises(MediaError):
        prepare(native_tools, original_asset(source), source, destination)
    assert not destination.exists()


def test_valid_srgb_icc_and_opaque_png_produce_jpeg(tmp_path, native_tools):
    source = tmp_path / "original.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    corners().save(source, "PNG", icc_profile=profile)
    result = prepare(native_tools, original_asset(source), source, tmp_path / "variant.jpg")
    assert result.ready.media_type == "image/jpeg"
    assert result.ready.duration is None
    with Image.open(result.path) as decoded:
        assert_same_pixels(decoded, corners())


@pytest.mark.parametrize("budget", ["original", "pixels", "dimension", "output", "staging"])
def test_preparation_budgets_remove_output_and_preserve_original(tmp_path, native_tools, budget):
    source = tmp_path / "original.jpg"
    destination = tmp_path / "variant.jpg"
    asset = save_jpeg(source)
    original_bytes = source.read_bytes()
    changes = {
        "original": {"max_original_bytes": 1}, "pixels": {"max_pixels": 10},
        "dimension": {"max_dimension": 10}, "output": {"max_image_bytes": 100},
        "staging": {"max_staging_bytes": len(original_bytes) + 1},
    }[budget]
    with pytest.raises(MediaError):
        prepare(native_tools, asset, source, destination, limits=PreparationLimits(**changes))
    assert not destination.exists()
    assert source.read_bytes() == original_bytes


@pytest.mark.parametrize("existing", ["file", "symlink"])
def test_existing_destination_is_never_followed_or_changed(tmp_path, native_tools, existing):
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source)
    destination = tmp_path / "variant.jpg"
    target = tmp_path / "existing"
    target.write_bytes(b"existing local bytes")
    if existing == "symlink":
        destination.symlink_to(target)
    else:
        destination.write_bytes(b"existing local bytes")
    with pytest.raises(MediaError):
        prepare(native_tools, asset, source, destination)
    assert destination.read_bytes() == target.read_bytes() == b"existing local bytes"
    assert destination.is_symlink() == (existing == "symlink")


def test_symlink_original_is_rejected_without_modifying_target(tmp_path, native_tools):
    target = tmp_path / "real-original.jpg"
    asset = save_jpeg(target)
    source = tmp_path / "original.jpg"
    source.symlink_to(target)
    original_bytes = target.read_bytes()
    destination = tmp_path / "variant.jpg"
    with pytest.raises(MediaError):
        prepare(native_tools, asset, source, destination)
    assert not destination.exists()
    assert target.read_bytes() == original_bytes


def test_corrupt_source_is_coded_and_leaves_no_output(tmp_path, native_tools):
    source = tmp_path / "PUBLIC_SYNTHETIC_PRIVATE_FILENAME.jpg"
    source.write_bytes(b"not a decodable media file: PUBLIC_SYNTHETIC_PRIVATE_CONTENT")
    destination = tmp_path / "variant.jpg"
    with pytest.raises(MediaError) as error:
        prepare(native_tools, original_asset(source), source, destination)
    assert not destination.exists()
    assert "PRIVATE" not in str(error.value)


def test_preparation_wall_deadline_is_real_with_stationary_manual_clock(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source)
    destination = tmp_path / "variant.jpg"
    with pytest.raises(MediaError):
        prepare(native_tools, asset, source, destination, limits=PreparationLimits(wall_seconds=.01))
    assert not destination.exists()


def tool_wrapper(path, executable, body):
    path.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "arguments = sys.argv[1:]\n"
        + body + "\n"
        + f"os.execv({executable!r}, [{executable!r}, *arguments])\n"
    )
    path.chmod(0o700)
    return str(path)


def test_an_unchanged_build_is_inspected_once(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source)
    marker = tmp_path / "build-inspection"
    wrapper = tool_wrapper(tmp_path / "ffmpeg-wrapper", native_tools[0],
                           "if '-version' in arguments:\n"
                           f"    with Path({str(marker)!r}).open('a') as output: output.write('check\\n')")

    async def perform():
        instance = preparer((wrapper, native_tools[1]))
        first = await instance.prepare_rendition(asset, fetched(asset, source),
                                                 tmp_path / "first.jpg")
        second = await instance.prepare_rendition(asset, fetched(asset, source),
                                                  tmp_path / "second.jpg")
        assert first.build == second.build
        assert first.build.preparation_sha256

    asyncio.run(perform())
    assert marker.read_text().splitlines() == ["check"]


def test_a_changed_executable_is_inspected_again(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    asset = save_jpeg(source)
    wrapper = Path(tool_wrapper(tmp_path / "ffmpeg-wrapper", native_tools[0], ""))

    async def perform():
        instance = preparer((str(wrapper), native_tools[1]))
        first = await instance.prepare_rendition(asset, fetched(asset, source),
                                                 tmp_path / "first.jpg")
        with wrapper.open("a") as output:
            output.write("\n# changed trusted tool deployment\n")
        second = await instance.prepare_rendition(asset, fetched(asset, source),
                                                  tmp_path / "second.jpg")
        assert first.build.ffmpeg_sha256 != second.build.ffmpeg_sha256
        assert first.build.ffmpeg_version == second.build.ffmpeg_version

    asyncio.run(perform())


def test_build_change_during_conversion_fails_and_removes_output(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    destination = tmp_path / "variant.jpg"
    asset = save_jpeg(source)
    wrapper = tool_wrapper(tmp_path / "ffmpeg-wrapper", native_tools[0],
                           "if '-i' in arguments:\n"
                           "    with Path(__file__).open('a') as output: output.write('\\n# mutated\\n')")
    with pytest.raises(MediaError) as error:
        prepare((wrapper, native_tools[1]), asset, source, destination)
    assert error.value.code == "preparation_build_changed"
    assert not destination.exists()


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_tool_output_overflow_is_bounded_and_cleans_destination(tmp_path, native_tools, stream):
    source = tmp_path / "original.jpg"
    destination = tmp_path / "variant.jpg"
    asset = save_jpeg(source)
    wrapper = tool_wrapper(tmp_path / "ffmpeg-wrapper", native_tools[0],
                           "if '-i' in arguments:\n"
                           f"    sys.{stream}.write('x' * (128 * 1024))\n"
                           f"    sys.{stream}.flush()\n"
                           "    time.sleep(30)")
    with pytest.raises(MediaError) as error:
        prepare((wrapper, native_tools[1]), asset, source, destination)
    assert error.value.code == "preparation_limit"
    assert not destination.exists()


@pytest.mark.parametrize("stage", ["probe", "decode"])
def test_failed_output_verification_removes_encoded_file_and_sanitizes_tool_error(tmp_path, native_tools, stage):
    source = tmp_path / "original.mp4"
    destination = tmp_path / "variant.mp4"
    marker = tmp_path / "verification-attempted"
    make_video(source, native_tools)
    asset = video_asset(source, native_tools)
    if stage == "probe":
        condition = f"{str(destination)!r} in arguments"
        index = 1
    else:
        condition = (
            f"'-i' in arguments and arguments[arguments.index('-i') + 1] == {str(destination)!r}"
        )
        index = 0
    body = (
        f"if {condition}:\n"
        f"    Path({str(marker)!r}).write_text('attempted')\n"
        "    sys.stderr.write('PUBLIC_SYNTHETIC_PRIVATE_TOOL_ERROR')\n"
        "    raise SystemExit(2)"
    )
    tools = list(native_tools)
    tools[index] = tool_wrapper(tmp_path / "fault-tool", tools[index], body)
    with pytest.raises(MediaError) as error:
        prepare(tuple(tools), asset, source, destination)
    assert marker.is_file(), "the fixture must reach output validation before failing"
    assert not destination.exists()
    assert "PRIVATE" not in str(error.value)


def test_cancellation_reaps_active_native_process_and_cleans_destination(tmp_path, native_tools):
    source = tmp_path / "original.jpg"
    destination = tmp_path / "variant.jpg"
    marker = tmp_path / "active-pid"
    asset = save_jpeg(source)
    wrapper = tool_wrapper(tmp_path / "slow-ffmpeg", native_tools[0],
                           "if '-i' in arguments:\n"
                           # Written whole, then renamed: the test polls for the marker and reads it.
                           f"    Path({str(marker) + '.partial'!r}).write_text(str(os.getpid()))\n"
                           f"    os.replace({str(marker) + '.partial'!r}, {str(marker)!r})\n"
                           "    time.sleep(30)")

    async def perform():
        task = asyncio.create_task(preparer((wrapper, native_tools[1])).prepare_rendition(
            asset, fetched(asset, source), destination))
        try:
            # Generous: this asserts reaping, not start-up speed under a loaded -n auto runner.
            async with asyncio.timeout(30):
                while not marker.exists():
                    if task.done():
                        await task
                        pytest.fail("preparation ended before the fault process started")
                    await asyncio.sleep(.01)
            process_id = int(marker.read_text())
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return process_id
        finally:
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    process_id = asyncio.run(perform())
    assert not destination.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(process_id, 0)


def make_video(path, tools, *, hdr=False):
    run_tool([
        tools[0], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=size=160x96:rate=48:duration=0.5", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=48000:duration=0.5", "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-color_primaries", "bt2020" if hdr else "bt709", "-color_trc",
        "smpte2084" if hdr else "bt709", "-colorspace", "bt2020nc" if hdr else "bt709",
        "-c:a", "aac", "-t", "0.5", "-movflags", "+faststart", str(path),
    ])


def video_asset(path, tools, *, orientation=1):
    stream = next(stream for stream in probe(path, tools)["streams"] if stream["codec_type"] == "video")
    return original_asset(path, width=stream["width"], height=stream["height"], kind="video",
                          duration=float(stream["duration"]), orientation=orientation)


def first_video_frame(path, tools):
    data = run_tool([
        tools[0], "-nostdin", "-v", "error", "-i", str(path), "-frames:v", "1", "-f",
        "image2pipe", "-c:v", "png", "pipe:1",
    ])
    with Image.open(io.BytesIO(data)) as decoded:
        return decoded.convert("RGB")


def assert_hevc_copy(path, tools):
    """The copy the Pi's hardware decoder takes (VideoRecipe): one HEVC Main level 4.1 (123)
    `hvc1` stream, 8-bit 4:2:0, square pixels, BT.709 limited range, at most 30 frames a second,
    `moov` before `mdat`, decodable to its last frame. Returns the stream."""
    output = probe(path, tools)
    assert len(output["streams"]) == 1
    stream = output["streams"][0]
    assert stream["codec_type"] == "video"
    assert (stream["codec_name"], stream["codec_tag_string"]) == ("hevc", "hvc1")
    assert (stream["profile"], stream["level"]) == ("Main", 123)
    assert stream["pix_fmt"] == "yuv420p"
    assert stream["sample_aspect_ratio"] == "1:1"
    assert (stream["color_space"], stream["color_transfer"], stream["color_primaries"]) == ("bt709",) * 3
    assert stream["color_range"] == "tv"
    numerator, denominator = map(int, stream["avg_frame_rate"].split("/"))
    assert numerator / denominator <= 30
    data = path.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
    run_tool([tools[0], "-nostdin", "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"])
    return stream


def test_video_with_audio_becomes_silent_sdr_hevc_and_is_fully_decodable(tmp_path, native_tools):
    source = tmp_path / "original.mp4"
    destination = tmp_path / "variant.mp4"
    make_video(source, native_tools)
    original_bytes = source.read_bytes()
    assert {stream["codec_type"] for stream in probe(source, native_tools)["streams"]} == {"audio", "video"}
    result = prepare(native_tools, video_asset(source, native_tools), source, destination)
    assert_variant_file(result, destination, original_bytes)
    assert result.ready.media_type == "video/mp4"
    assert result.ready.duration > 0
    assert (result.ready.width, result.ready.height) == (160, 96)
    stream = assert_hevc_copy(destination, native_tools)
    assert all(side.get("rotation", 0) == 0 for side in stream.get("side_data_list", []))
    assert abs(result.ready.duration - float(stream["duration"])) < .05
    assert source.read_bytes() == original_bytes


def test_rotated_video_matches_the_displayed_original_without_residual_orientation(tmp_path, native_tools):
    unrotated = tmp_path / "unrotated.mp4"
    source = tmp_path / "rotated.mp4"
    make_video(unrotated, native_tools)
    run_tool([native_tools[0], "-nostdin", "-v", "error", "-y", "-i", str(unrotated),
              "-map", "0", "-c", "copy", "-metadata:s:v:0", "rotate=90", str(source)])
    stream = next(stream for stream in probe(source, native_tools)["streams"] if stream["codec_type"] == "video")
    if not any("rotation" in side for side in stream.get("side_data_list", [])):
        # FFmpeg 8 sets this input display property instead of the legacy rotate tag.
        run_tool([native_tools[0], "-nostdin", "-v", "error", "-y", "-display_rotation", "90",
                  "-i", str(unrotated), "-map", "0", "-c", "copy", str(source)])
        stream = next(stream for stream in probe(source, native_tools)["streams"] if stream["codec_type"] == "video")
    rotation = next(side["rotation"] for side in stream["side_data_list"] if "rotation" in side)
    assert rotation in (-90, 90)
    orientation = 8 if rotation == 90 else 6
    result = prepare(native_tools, video_asset(source, native_tools, orientation=orientation), source,
                     tmp_path / "variant.mp4")
    assert (result.ready.width, result.ready.height) == (96, 160)
    assert_same_pixels(first_video_frame(result.path, native_tools), first_video_frame(source, native_tools),
                       tolerance=15)
    output = assert_hevc_copy(result.path, native_tools)
    assert all(side.get("rotation", 0) == 0 for side in output.get("side_data_list", []))


def test_hdr_video_transfer_is_rejected_before_output(tmp_path, native_tools):
    source = tmp_path / "hdr.mp4"
    destination = tmp_path / "variant.mp4"
    make_video(source, native_tools, hdr=True)
    with pytest.raises(MediaError):
        prepare(native_tools, video_asset(source, native_tools), source, destination)
    assert not destination.exists()


def test_sdr_hevc_mov_normalizes_sample_aspect_ratio_to_square_pixels(tmp_path, native_tools):
    source = tmp_path / "original.mov"
    run_tool([
        native_tools[0], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=size=160x96:rate=12:duration=0.5", "-vf", "setsar=2", "-an",
        "-c:v", "libx265", "-threads", "1", "-x265-params", "pools=1:frame-threads=1:log-level=error",
        "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-colorspace", "bt709", "-t", "0.5", str(source),
    ])
    source_stream = probe(source, native_tools)["streams"][0]
    assert source_stream["codec_name"] == "hevc"
    assert source_stream["sample_aspect_ratio"] == "2:1"
    result = prepare(native_tools, video_asset(source, native_tools), source, tmp_path / "variant.mp4")
    assert (result.ready.width, result.ready.height) == (160, 48)
    output_stream = assert_hevc_copy(result.path, native_tools)
    assert float(output_stream["duration"]) == pytest.approx(.5)


def test_a_1440p_h264_video_prepares_to_exactly_1080p_under_the_default_limits(
        tmp_path, native_tools):
    """x265 at 1080p fits the worker's limits (on Linux `RLIMIT_AS` and the threads' CPU)."""
    source = tmp_path / "original.mp4"
    run_tool([
        native_tools[0], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=size=2560x1440:rate=30:duration=1", "-c:v", "libx264", "-preset", "ultrafast",
        "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-colorspace", "bt709", "-movflags", "+faststart", str(source),
    ])
    destination = tmp_path / "variant.mp4"
    result = prepare(native_tools, video_asset(source, native_tools), source, destination)
    assert (result.ready.width, result.ready.height) == (1920, 1080)
    stream = assert_hevc_copy(destination, native_tools)
    assert (stream["width"], stream["height"]) == (1920, 1080)


def make_fitting_video(path, tools, *, seconds=1.0, extra=(), x265="", tags=True):
    """A phone's HEVC recording that the Pi already plays: sound, a place and a title beside it."""
    colour = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
              "-color_range", "tv"] if tags else []
    run_tool([tools[0], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
              f"testsrc2=size=320x192:rate=30:duration={seconds}", "-f", "lavfi", "-i",
              f"sine=frequency=440:duration={seconds}", "-map", "0:v:0", "-map", "1:a:0",
              "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "30",
              "-x265-params", "log-level=error:pools=2" + x265, *colour, *extra, "-c:a", "aac",
              "-metadata", "location=+PRIVATE-PLACE/", "-metadata", "title=PRIVATE-TITLE",
              "-metadata:s:v:0", "handler_name=PRIVATE-HANDLER", str(path)])


def pictures(path, tools):
    """The MD5 of every decoded picture."""
    return run_tool([tools[0], "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
                     "-f", "framemd5", "-"]).decode().split("#dimensions", 1)[1].split("\n")[2:]


@pytest.mark.parametrize("tags", [True, False])
def test_a_video_the_pi_already_plays_is_repackaged_with_every_picture_untouched(
        tmp_path, native_tools, tags):
    """Decision 0045. A source that does not state its colour is SDR BT.709 (as a conversion
    takes it), and its copy says so. Mutation probe: always convert -> the pictures differ."""
    source, destination = tmp_path / "original.mov", tmp_path / "variant.mp4"
    make_fitting_video(source, native_tools, tags=tags)
    result = asyncio.run(preparer(native_tools).prepare_rendition(
        asset := video_asset(source, native_tools), fetched(asset, source), destination,
        may_convert=False))
    assert result.ready.converted_because == ()
    assert_variant_file(result, destination, source.read_bytes())
    stream = probe(destination, native_tools)["streams"]
    assert len(stream) == 1 and stream[0]["codec_tag_string"] == "hvc1"
    assert [stream[0][name] for name in ("color_space", "color_transfer", "color_primaries",
                                         "color_range")] == ["bt709", "bt709", "bt709", "tv"]
    assert [line.split(",")[-1] for line in pictures(source, native_tools)] == [
        line.split(",")[-1] for line in pictures(destination, native_tools)]
    data = destination.read_bytes()
    assert b"PRIVATE" not in data and data.index(b"moov") < data.index(b"mdat")


@pytest.mark.parametrize(("change", "because"), [
    (dict(extra=("-vf", "setsar=2")), ("pixel_shape",)),
    (dict(seconds=5.0, extra=("-g", "300"), x265=":keyint=300:scenecut=0"), ("keyframe_gap",)),
])
def test_a_video_that_does_not_fit_is_named_before_any_output_and_converted_when_allowed(
        tmp_path, native_tools, change, because):
    source, destination = tmp_path / "original.mov", tmp_path / "variant.mp4"
    make_fitting_video(source, native_tools, **change)
    asset = video_asset(source, native_tools)
    with pytest.raises(ConversionNeeded) as needed:
        asyncio.run(preparer(native_tools).prepare_rendition(
            asset, fetched(asset, source), destination, may_convert=False))
    assert needed.value.because == because and not destination.exists()
    result = prepare(native_tools, asset, source, destination)
    assert result.ready.converted_because == because
    assert_hevc_copy(destination, native_tools)


def test_a_repackaging_that_does_not_check_out_is_converted_instead(tmp_path, native_tools):
    source, destination = tmp_path / "original.mov", tmp_path / "variant.mp4"
    make_fitting_video(source, native_tools)
    tool = tool_wrapper(tmp_path / "copy-fails", native_tools[0],
                        "if 'copy' in arguments:\n    raise SystemExit(1)")
    result = prepare((tool, native_tools[1]), video_asset(source, native_tools), source, destination)
    assert result.ready.converted_because == ("repackage_failed",)
    assert_hevc_copy(destination, native_tools)


def test_a_failed_check_of_the_copy_leaves_time_to_convert_it(tmp_path, native_tools):
    """Mutation probe: restore the deadline only after a good step -> preparation_timeout."""
    source, destination = tmp_path / "original.mov", tmp_path / "variant.mp4"
    make_fitting_video(source, native_tools)
    marker = tmp_path / "checked"
    tool = tool_wrapper(tmp_path / "check-fails", native_tools[0],
                        f"if 'null' in arguments and not Path({str(marker)!r}).exists():\n"
                        f"    Path({str(marker)!r}).touch()\n    raise SystemExit(1)")
    result = prepare((tool, native_tools[1]), video_asset(source, native_tools), source, destination)
    assert result.ready.converted_because == ("repackage_failed",)
    assert_hevc_copy(destination, native_tools)


def test_a_conversion_stays_under_the_most_a_video_may_weigh(tmp_path, native_tools):
    """Noise, which no encoder can shrink, over its limit. Mutation probe: no rate ceiling -> the
    copy is heavier than the original it was converted to shrink."""
    source, destination = tmp_path / "original.mp4", tmp_path / "variant.mp4"
    run_tool([native_tools[0], "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
              "testsrc2=size=640x360:rate=30:duration=8,noise=alls=40:allf=t", "-c:v", "libx265",
              "-preset", "ultrafast", "-crf", "24", "-pix_fmt", "yuv420p", "-g", "30",
              "-x265-params", "log-level=error:pools=2", str(source)])
    profile = PlaybackProfile(max_bytes=source.stat().st_size // 2)
    asset = video_asset(source, native_tools)
    result = asyncio.run(preparer(native_tools).prepare_rendition(
        asset, fetched(asset, source), destination, recipe=VideoRecipe(profile=profile)))
    assert result.ready.converted_because == ("bytes",)
    assert .5 * profile.max_bytes < result.ready.size <= profile.max_bytes
    assert_hevc_copy(destination, native_tools)


def test_a_conversion_outlasts_the_deadline_while_it_makes_pictures_and_stops_when_it_stalls(
        tmp_path, native_tools):
    """Mutation probes: do not pause the deadline -> the slow one times out; never move the stall
    limit on -> it too; no stall limit -> the stuck one runs its 30 s."""
    source = tmp_path / "original.mp4"
    make_video(source, native_tools)
    asset = video_asset(source, native_tools)

    def converting(step):
        return tool_wrapper(tmp_path / f"ffmpeg-{step}", native_tools[0],
                            "if 'libx265' in arguments:\n"
                            f"    for made in range({step}):\n"
                            "        print(f'frame={made + 1}', flush=True)\n"
                            "        time.sleep(.5)\n"
                            f"    if {step} == 1:\n"
                            "        time.sleep(30)")
    limits = PreparationLimits(wall_seconds=10, stall_seconds=3)
    slow = prepare((converting(24), native_tools[1]), asset, source, tmp_path / "slow.mp4",
                   limits=limits)
    assert slow.ready.converted_because == ("codec", "frame_rate")
    started = time.monotonic()
    with pytest.raises(MediaError, match="preparation_timeout"):
        prepare((converting(1), native_tools[1]), asset, source, tmp_path / "stuck.mp4", limits=limits)
    assert time.monotonic() - started < 15
    assert not (tmp_path / "stuck.mp4").exists()


def test_a_recipe_of_the_other_kind_is_refused_before_the_file_is_read(tmp_path, native_tools):
    """A video given a StillRecipe, or a photo given a VideoRecipe: preparation_invalid, and
    nothing is read or left at the destination (the source is gone, so a read would be
    preparation_io)."""
    video = tmp_path / "original.mp4"
    make_video(video, native_tools)
    still = tmp_path / "original.jpg"
    for asset, source, recipe in ((video_asset(video, native_tools), video, StillRecipe()),
                                  (save_jpeg(still), still, VideoRecipe())):
        rendition = fetched(asset, source)
        source.unlink()
        destination = tmp_path / "variant"
        with pytest.raises(MediaError) as caught:
            asyncio.run(preparer(native_tools).prepare_rendition(asset, rendition, destination,
                                                                 recipe=recipe))
        assert caught.value.code == "preparation_invalid"
        assert not destination.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("limits", [
    {"max_pixels": 0}, {"wall_seconds": 0}, {"memory_bytes": -1},
    {"probe_seconds": float("inf")}, {"threads": 0},
])
def test_invalid_preparation_limits_are_rejected_without_native_tools(limits):
    with pytest.raises(ValueError):
        PreparationLimits(**limits)


# -- roadmap 4 (M3): the photo Immich shows, as fetched ---------------------------------------


def rendition_of(path, *, rendition="preview", media_type="image/jpeg", size=None, width=96,
                 height=64):
    from media.library_client import FetchedRendition
    data = path.read_bytes()
    return FetchedRendition(path=path, rendition=rendition, media_type=media_type,
                            size=len(data) if size is None else size,
                            sha256=hashlib.sha256(data).hexdigest(), width=width, height=height,
                            measured=())


def pool_asset(*, width=96, height=64):
    return LibraryAsset(connection_ref="fixture", upstream_id=str(UUID(int=1)),
                        revision="a" * 40, kind="image", taken_at=1767225600,
                        width=width, height=height)


def prepare_rendition(tools, asset, rendition, destination, **changes):
    return asyncio.run(preparer(tools, **changes).prepare_rendition(asset, rendition,
                                                                    destination))


def test_a_webp_preview_prepares_to_a_jpeg_of_the_recipes_size(tmp_path, native_tools):
    source = tmp_path / "preview"
    corners((800, 400)).save(source, "WEBP", quality=90)
    result = prepare_rendition(native_tools, pool_asset(width=800, height=400),
                               rendition_of(source, width=800, height=400),
                               tmp_path / "variant",
                               recipes=HouseRecipes(still=StillRecipe(long_edge=200)))
    assert (result.ready.media_type, result.ready.width, result.ready.height) == (
        "image/jpeg", 200, 100)
    assert result.original_sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    with Image.open(tmp_path / "variant") as image:
        assert image.format == "JPEG" and image.size == (200, 100)


def test_a_full_size_jpeg_carrying_exif_orientation_six_prepares_upright(tmp_path, native_tools):
    source = tmp_path / "fullsize"
    save_jpeg(source, orientation=6, size=(96, 64))
    result = prepare_rendition(native_tools, pool_asset(width=64, height=96),
                               rendition_of(source, rendition="fullsize", width=64, height=96),
                               tmp_path / "variant")
    assert (result.ready.width, result.ready.height) == (64, 96)
    with Image.open(tmp_path / "variant") as image:
        assert image.size == (64, 96) and image.getexif().get(0x0112, 1) == 1


def test_a_rendition_whose_size_differs_from_the_fetch_is_an_integrity_failure(
        tmp_path, native_tools):
    source = tmp_path / "preview"
    save_jpeg(source)
    with pytest.raises(MediaError) as caught:
        prepare_rendition(native_tools, pool_asset(),
                          rendition_of(source, size=source.stat().st_size + 1),
                          tmp_path / "variant")
    assert caught.value.code == "asset_integrity"
    assert not (tmp_path / "variant").exists()


# -- follow-ups 2026-10-11 (slice A5): the originals Immich keeps -----------------------------
# Owner, 2026-10-11: "I would rather lean on strong foundational libraries than reinvent the
# wheel": HEIC through libheif (pillow-heif), AVIF through Pillow's libavif, colour through
# LittleCMS (Pillow's ImageCms).


def s15(value):
    return struct.pack(">i", round(value * 65536))


def icc_tag(kind, body):
    data = kind + b"\0\0\0\0" + body
    return data + b"\0" * (-len(data) % 4)


def mluc(text):
    encoded = text.encode("utf-16-be")
    return icc_tag(b"mluc", struct.pack(">II2s2sII", 1, 12, b"en", b"US", len(encoded), 28)
                   + encoded)


def display_p3_profile():
    """A Display P3 matrix/TRC ICC v4 profile: Apple's D50-adapted P3 colorants and the sRGB
    tone curve (a parametric curve of type 3)."""
    xyz = {name: icc_tag(b"XYZ ", b"".join(s15(v) for v in values)) for name, values in {
        b"wtpt": (0.964203, 1.0, 0.824905), b"rXYZ": (0.515102, 0.241182, -0.001050),
        b"gXYZ": (0.291965, 0.692236, 0.041882), b"bXYZ": (0.157153, 0.066582, 0.784186),
    }.items()}
    curve = icc_tag(b"para", struct.pack(">HH", 3, 0) + b"".join(
        s15(v) for v in (2.4, 1 / 1.055, 0.055 / 1.055, 1 / 12.92, 0.04045)))
    tags = [(b"desc", mluc("Display P3 (test)")), (b"cprt", mluc("Public domain")), *xyz.items(),
            (b"rTRC", curve), (b"gTRC", curve), (b"bTRC", curve)]
    table, data = b"", b""
    start = 128 + 4 + 12 * len(tags)
    for name, body in tags:
        table += struct.pack(">4sII", name, start + len(data), len(body))
        data += body
    size = start + len(data)
    header = (struct.pack(">I4sI4s4s4s", size, b"\0\0\0\0", 0x04300000, b"mntr", b"RGB ",
                          b"XYZ ") + b"\0" * 12 + b"acsp" + b"\0" * 24 + struct.pack(">I", 0)
              + s15(0.9642) + s15(1.0) + s15(0.8249) + b"\0" * 48)
    assert len(header) == 128
    return header + struct.pack(">I", len(tags)) + table + data


def p3_to_srgb(colour):
    """The Display P3 colour as sRGB (both D65, linear-light matrix; the colour is in gamut)."""
    def linear(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    def encoded(value):
        value = 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
        return round(255 * value)
    red, green, blue = (linear(value) for value in colour)
    matrix = ((1.2249401, -0.2249404, 0.0), (-0.0420569, 1.0420571, 0.0),
              (-0.0196376, -0.0786361, 1.0982735))
    return tuple(encoded(row[0] * red + row[1] * green + row[2] * blue) for row in matrix)


def heif_file(path, image, **options):
    import pillow_heif
    pillow_heif.from_pillow(image).save(path, quality=95, **options)


def test_a_heic_prepares_to_a_jpeg_of_the_recipes_size_upright(tmp_path, native_tools):
    """A5 case 1. Mutation probe: drop `register_heif_opener` and the inspector cannot open it."""
    source = tmp_path / "original"
    heif_file(source, corners((400, 300)))
    result = prepare_rendition(native_tools, pool_asset(width=400, height=300),
                               rendition_of(source, rendition="original", width=400,
                                            height=300, media_type="image/heic"),
                               tmp_path / "variant",
                               recipes=HouseRecipes(still=StillRecipe(long_edge=200)))
    assert (result.ready.media_type, result.ready.width, result.ready.height) == (
        "image/jpeg", 200, 150)
    assert result.ready.made_from == "original"
    with Image.open(tmp_path / "variant") as image:
        assert image.format == "JPEG"
        assert_same_pixels(image, corners((400, 300)).resize((200, 150)))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["original", "variant"]


def test_a_display_p3_jpeg_prepares_to_its_srgb_colour(tmp_path, native_tools):
    """A5 case 2: LittleCMS converts it (perceptual), and no profile is left. Mutation probe:
    skip the conversion and the P3 values pass through, about 10 off in red."""
    colour = (170, 110, 90)
    source = tmp_path / "original"
    Image.new("RGB", (64, 48), colour).save(source, "JPEG", quality=100, subsampling=0,
                                            icc_profile=display_p3_profile())
    result = prepare_rendition(native_tools, pool_asset(width=64, height=48),
                               rendition_of(source, width=64, height=48), tmp_path / "variant")
    expected = p3_to_srgb(colour)
    assert max(abs(a - b) for a, b in zip(expected, colour, strict=True)) > 5
    with Image.open(result.path) as image:
        assert "icc_profile" not in image.info
        mean = ImageStat.Stat(image.convert("RGB")).mean
    assert all(abs(a - b) <= 2 for a, b in zip(mean, expected, strict=True)), (mean, expected)


def test_another_rgb_profile_is_converted_too(tmp_path, native_tools):
    """An RGB profile that is not sRGB was refused before A5 (unsupported_color)."""
    source = tmp_path / "original"
    corners().save(source, "JPEG", quality=96, icc_profile=nonidentity_rgb_profile())
    result = prepare(native_tools, original_asset(source), source, tmp_path / "variant.jpg")
    assert (result.ready.width, result.ready.height) == (96, 64)


def test_an_avif_prepares(tmp_path, native_tools):
    """A5 case 3."""
    source = tmp_path / "original"
    corners((96, 64)).save(source, "AVIF", quality=90)
    result = prepare_rendition(native_tools, pool_asset(),
                               rendition_of(source, rendition="original",
                                            media_type="image/avif"),
                               tmp_path / "variant")
    assert (result.ready.width, result.ready.height) == (96, 64)
    with Image.open(result.path) as image:
        assert_same_pixels(image, corners((96, 64)))


@pytest.mark.parametrize("transfer", [16, 18])
def test_a_pq_or_hlg_still_is_refused(tmp_path, native_tools, transfer):
    """A5 case 4: Photo Wall does not tone-map HDR stills."""
    source = tmp_path / "original"
    heif_file(source, corners(), color_primaries=9, transfer_characteristics=transfer,
              matrix_coefficients=9)
    with pytest.raises(MediaError) as caught:
        prepare_rendition(native_tools, pool_asset(),
                          rendition_of(source, rendition="original", media_type="image/heic"),
                          tmp_path / "variant")
    assert caught.value.code == "unsupported_color"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["original"]


def test_a_gain_map_photo_prepares_from_its_base_image(tmp_path, native_tools):
    """An Ultra HDR or Apple adaptive HDR JPEG names its gain map in XMP; its base image is an
    ordinary SDR photo (refused before A5)."""
    source = tmp_path / "original"
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/'
           b'02/22-rdf-syntax-ns#"><rdf:Description xmlns:hdrgm="http://ns.adobe.com/hdr-gain-'
           b'map/1.0/" hdrgm:Version="1.0"/></rdf:RDF></x:xmpmeta>')
    corners().save(source, "JPEG", quality=96, xmp=xmp)
    result = prepare(native_tools, original_asset(source), source, tmp_path / "variant.jpg")
    with Image.open(result.path) as image:
        assert_same_pixels(image, corners())


@pytest.mark.parametrize(("recipe", "version"), [(StillRecipe(), 3), (VideoRecipe(), 5)])
def test_each_kinds_recipe_version_has_its_own_id(recipe, version):
    """A5 case 5 (still version 3) and decision 0045 (video version 5): a kind's version bump
    prepares every copy of that kind again once."""
    earlier = type(recipe).model_construct(**{**recipe.model_dump(), "version": version - 1})
    assert recipe.version == version
    assert recipe_id(recipe, NEED) != recipe_id(earlier, NEED)
