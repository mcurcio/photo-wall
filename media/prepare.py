"""Bounded local preparation; source selection and blob publication live elsewhere."""

from __future__ import annotations

import asyncio
import hashlib
import io
import itertools
import json
import math
import os
import platform
import re
import resource
import shutil
import signal
import stat
import struct
import sys
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Final, Literal

import pillow_heif
from pydantic import Field, TypeAdapter, ValidationError

from central.kernel.assets import MediaReady
from central.photo_library.model import Kind, LibraryAsset
from central.photo_library.policy import STILL_MEDIA_TYPES as STILL_MEDIA_TYPES  # re-exported
from central.photo_library.rendition import FetchStep, FrameNeed, need_step
from contracts.models import Digest, Model, Positive
from contracts.playback_profile import PI_5, PlaybackProfile
from contracts.time import Clock, SystemClock
from media.library_client import FetchedRendition
from media.models import MediaError
from media.video_check import Mismatch, VideoFacts, mismatches

_TRANSFORMS = {
    1: (), 2: ("hflip",), 3: ("hflip", "vflip"), 4: ("vflip",),
    5: ("transpose=clock", "hflip"), 6: ("transpose=clock",),
    7: ("transpose=clock", "vflip"), 8: ("transpose=cclock",),
}
_PIPES = {"JPEG": "jpeg_pipe", "PNG": "png_pipe", "WEBP": "webp_pipe"}
# One picture stream and nothing about it: no sound, no metadata, no chapters, no turn.
_PICTURES_ONLY: Final = ("-map", "0:v:0", "-an", "-sn", "-dn", "-map_metadata", "-1",
                         "-map_metadata:s:v", "-1", "-map_chapters", "-1", "-metadata:s:v:0", "rotate=0")
# HEVC level 4.1's most in the Main tier, for both the rate and its buffer (H.265 table A.9).
_MAIN_TIER_KBITS: Final = 20_000
# ffprobe's packet list (about 15 bytes a picture) of the longest, fastest video accepted.
_PACKET_LISTING_BYTES: Final = 4 * 1024**2
_MATRICES = {
    (1, 0, 0, 1): 1, (-1, 0, 0, 1): 2, (-1, 0, 0, -1): 3, (1, 0, 0, -1): 4,
    (0, 1, 1, 0): 5, (0, 1, -1, 0): 6, (0, -1, -1, 0): 7, (0, -1, 1, 0): 8,
}


# HEIC and HEIF through libheif (pillow-heif), once per process: this module's importers (the
# worker, the Immich client) and its bounded inspector, which runs it as `-m media.prepare`.
# AVIF is Pillow's own (libavif). Owner, 2026-10-11: "lean on strong foundational libraries".
pillow_heif.register_heif_opener()

# STILL_MEDIA_TYPES (central/photo_library/policy.py) are the still types preparation reads;
# STILL_FORMATS are the Pillow decoders that read them.
STILL_FORMATS: Final = ("JPEG", "PNG", "WEBP", "HEIF", "AVIF")
# Decoded by Pillow, then handed to ffmpeg as one lossless PNG (ffmpeg reads JPEG, PNG and WEBP).
_DECODED_ONLY: Final = frozenset({"HEIF", "AVIF"})
# H.273 transfer characteristics of HDR stills Photo Wall does not tone-map: PQ and HLG.
_HDR_TRANSFERS: Final = frozenset({16, 18})
# H.273 colour primaries an untagged still may carry and still be sRGB: BT.709 and unspecified.
_SRGB_PRIMARIES: Final = frozenset({1, 2})


def _filters(orientation: int, width: int, height: int) -> str:
    """Upright, at `width` x `height`, with square pixels."""
    return ",".join([*_TRANSFORMS[orientation], f"scale={width}:{height}:flags=lanczos", "setsar=1"])


class StillRecipe(Model):
    """How a photo's one copy is made: upright, at most `long_edge` pixels on its longer side
    (the wall need's step, central/media_repository.py `variant_recipe`), one JPEG at
    `jpeg_quality`. A video's encoding is not here, so changing it renames no photo's copy."""

    kind: Literal["image"] = "image"
    # 2: preparation reads the photo Immich shows (roadmap 4, M3): every preparation is redone once.
    # 3: HEIC, AVIF and wide-colour photos, converted to sRGB (follow-ups 2026-10-11, A5).
    version: Literal[3] = 3
    long_edge: int = Field(default=3840, ge=2, le=16384, strict=True)
    jpeg_quality: int = Field(default=3, ge=1, le=31, strict=True)


class VideoRecipe(Model):
    """How a video's one copy is made (decision 0045). A video that fits `profile`, what the Pi
    plays, is repackaged: the same pictures in a clean MP4. Any other is converted to fit it:
    upright, square pixels, at most the profile's size and frame rate, SDR BT.709 limited range,
    HEVC Main at the profile's level in the Main tier, constant quality `crf` at x265's `preset`, a
    key frame every `gop_seconds`. Either way one `hvc1` MP4 with `+faststart` and no audio,
    subtitles, data or metadata."""

    kind: Literal["video"] = "video"
    # 1-3 were the one recipe photos and videos shared (H.264 High 4.2).
    # 4: HEVC Main, level 4.1, hvc1, by libx265 (render planes S4): every video is prepared again.
    # 5: a video that fits the profile is repackaged, not converted: prepared again once more.
    version: Literal[5] = 5
    profile: PlaybackProfile = PI_5
    crf: int = Field(default=24, ge=1, le=51, strict=True)
    preset: Literal["medium", "fast", "slow"] = "medium"
    gop_seconds: Positive = Field(default=2, le=10)


@dataclass(frozen=True)
class HouseRecipes:
    """The recipes Photo Wall prepares by now, one per kind: what `Preparer` uses when no recipe
    is given and what the media repository names copies by."""

    still: StillRecipe = StillRecipe()
    video: VideoRecipe = VideoRecipe()

    def of(self, kind: Kind) -> StillRecipe | VideoRecipe:
        """`still` for "image", `video` for "video"; ValueError("recipe_kind") for anything
        else. Pure."""
        if kind == "image":
            return self.still
        if kind == "video":
            return self.video
        raise ValueError("recipe_kind")


# The recipe a copy is prepared by, either kind; `kind` tells them apart, so a stored recipe reads
# back as the model it was written by (`stored_recipe`).
PreparationRecipe = Annotated[StillRecipe | VideoRecipe, Field(discriminator="kind")]
_STORED: Final = TypeAdapter(PreparationRecipe)


def stored_recipe(value: object) -> StillRecipe | VideoRecipe | None:
    """A recipe as `media_recipes.recipe` stores it (`model_dump(mode="json")`) read back by the
    current models, or None when they refuse it (a recipe from before S4, one recipe for both
    kinds, has no `kind`): a variant named by it cannot be re-made. The one reader of a stored
    recipe. Pure; never raises."""
    try:
        return _STORED.validate_python(value)
    except ValidationError:
        return None


def recipe_id(recipe: PreparationRecipe, need: FrameNeed) -> str:
    """The one home of what a media variant's recipe id hashes: the recipe values and the step
    of the wall need they size for (`need_step`, its long edge; follow-up S1: one copy per
    photo for the whole wall, so photos of every shape on one step share a recipe;
    `<asset_id>.<recipe_id>` names a variant, kernel/types.py). The renderer build is left out
    (follow-up design, the owner's open choice, default "drop"): a worker upgrade does not
    re-name every variant. Keeping it is a change to this body only."""
    return hashlib.sha256(json.dumps(
        dict(recipe=recipe.model_dump(mode="json"), need=need_step(need)),
        sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()).hexdigest()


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


class ConversionNeeded(Exception):
    """This video does not fit the Pi, and the caller did not allow converting it (`may_convert`):
    the media worker converts one video at a time, in its own lane."""

    def __init__(self, because: tuple[Mismatch, ...]) -> None:
        super().__init__(",".join(because))
        self.because = because


class BuildIdentity(Model):
    preparation_sha256: Digest
    ffmpeg_sha256: Digest
    ffprobe_sha256: Digest
    ffmpeg_version: str
    ffprobe_version: str
    python_version: str
    pillow_version: str
    littlecms_version: str
    libheif_version: str
    jpeg_version: str
    zlib_version: str
    platform: str
    memory_limit_enforced: bool


class PreparedMedia(Model):
    path: Path
    # The file's facts as the variant's record keeps them: its bytes, what a Player needs to
    # show it, and which of Immich's copies it was made from (`FetchedRendition.rendition`;
    # follow-ups 2026-10-11, owner item 6).
    ready: MediaReady
    original_sha256: Digest
    build: BuildIdentity


@dataclass
class _Deadline:
    clock: Clock
    start: float
    end: float

    def remaining(self) -> float:
        now = self.clock.monotonic()
        if not math.isfinite(now) or now < self.start:
            raise MediaError("clock_invalid")
        if now >= self.end:
            raise MediaError("preparation_timeout")
        return self.end - now

    @contextmanager
    def paused(self, wall: asyncio.Timeout) -> Iterator[None]:
        """A watched step: neither this budget nor its real-time twin `wall` runs meanwhile."""
        self.remaining()
        started, loop = self.clock.monotonic(), asyncio.get_running_loop()
        left = (wall.when() or loop.time()) - loop.time()
        wall.reschedule(None)
        try:
            yield
        finally:
            self.end += self.clock.monotonic() - started
            wall.reschedule(loop.time() + left)


def _file_hashes(path: Path, maximum: int, deadline: _Deadline | None = None) -> tuple[int, str, str]:
    """Bounded regular-file read; refuse a symlink and mutation during the read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise MediaError("unsupported_media", "incompatible")
            if not 0 < before.st_size <= maximum:
                raise MediaError("preparation_limit", "incompatible")
            sha1, sha256, size = hashlib.sha1(), hashlib.sha256(), 0
            while chunk := stream.read(64 * 1024):
                if deadline:
                    deadline.remaining()
                size += len(chunk)
                if size > maximum:
                    raise MediaError("preparation_limit", "incompatible")
                sha1.update(chunk)
                sha256.update(chunk)
            after = os.fstat(stream.fileno())
            if (size != before.st_size or before.st_mtime_ns != after.st_mtime_ns
                    or before.st_size != after.st_size):
                raise MediaError("asset_integrity")
            return size, sha1.hexdigest(), sha256.hexdigest()
    except OSError:
        raise MediaError("preparation_io") from None


def _png_profile(path: Path) -> None:
    """Read only bounded headers; Pillow intentionally ignores some new HDR chunks."""
    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise MediaError("unsupported_media", "incompatible")
        count = 0
        while True:
            count += 1
            if count > 10000:
                raise MediaError("preparation_limit", "incompatible")
            header = stream.read(8)
            if len(header) != 8:
                raise MediaError("preparation_invalid", "incompatible")
            length, kind = struct.unpack(">I4s", header)
            if kind == b"IHDR":
                data = stream.read(length) if length == 13 else b""
                if len(data) != 13 or data[8] != 8 or data[9] not in (0, 2):
                    raise MediaError("unsupported_media", "incompatible")
            elif kind in (b"cICP", b"mDCv", b"cLLi"):
                raise MediaError("unsupported_color", "incompatible")
            else:
                stream.seek(length, os.SEEK_CUR)
            if len(stream.read(4)) != 4:
                raise MediaError("preparation_invalid", "incompatible")
            if kind == b"IEND":
                return


def _icc_kind(data: bytes) -> Literal["srgb", "rgb"]:
    """Whether an ICC profile is sRGB or another RGB profile LittleCMS converts from; anything
    else (not RGB, unreadable, a PQ or HLG transfer in its `cicp` tag) is unsupported_color.
    Validate profile behavior, never an attacker-controlled profile description."""
    from PIL import Image, ImageCms

    if len(data) > 1024**2:
        raise MediaError("preparation_limit", "incompatible")
    if _icc_transfer(data) in _HDR_TRANSFERS:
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


def _bmff_colour(path: Path) -> tuple[set[int], set[int]]:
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


def _bounded_decoders(limits: dict) -> None:
    """Pillow's bounds for one inspector process (runs only there)."""
    from PIL import Image, ImageFile, PngImagePlugin

    Image.MAX_IMAGE_PIXELS = limits["max_pixels"]
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    PngImagePlugin.MAX_TEXT_CHUNK = 1024**2
    PngImagePlugin.MAX_TEXT_MEMORY = 2 * 1024**2
    warnings.simplefilter("error")


def _inspect_still(path: Path, limits: dict) -> dict:
    """This function runs only in the disposable, bounded inspector process.

    `intermediate`: the still goes to ffmpeg through one lossless sRGB PNG (`_intermediate`):
    a HEIC or AVIF (ffmpeg reads neither), or a still whose RGB ICC profile is not sRGB (owner,
    2026-10-11, item 3: LittleCMS converts it). A PQ or HLG still is refused; a gain-map photo
    is read as its base image (the decoders return the primary image)."""
    from PIL import Image

    _bounded_decoders(limits)
    with Image.open(path, formats=STILL_FORMATS) as image:
        width, height = image.size
        if (width > limits["max_dimension"] or height > limits["max_dimension"]
                or width * height > limits["max_pixels"]):
            raise MediaError("preparation_limit", "incompatible")
        if (image.mode not in ("RGB", "L") or getattr(image, "n_frames", 1) != 1
                or "transparency" in image.info):
            raise MediaError("unsupported_media", "incompatible")
        if image.format == "PNG":
            _png_profile(path)
        icc = image.info.get("icc_profile")
        if image.format in _DECODED_ONLY:
            primaries, transfers = _bmff_colour(path)
            if transfers & _HDR_TRANSFERS or (not icc and primaries - _SRGB_PRIMARIES):
                raise MediaError("unsupported_color", "incompatible")
        exif = image.getexif()
        orientation = exif.get(274, 1)
        if type(orientation) is not int or orientation not in _TRANSFORMS:
            raise MediaError("metadata_mismatch", "incompatible")
        color_space = exif.get(40961)
        # ColorSpace normally lives in the EXIF sub-IFD, not the top-level IFD.
        if 34665 in exif:
            color_space = exif.get_ifd(34665).get(40961, color_space)
        if color_space not in (None, 1, 65535):
            raise MediaError("unsupported_color", "incompatible")
        if icc is not None and not isinstance(icc, bytes):
            raise MediaError("unsupported_color", "incompatible")
        convert = bool(icc) and _icc_kind(icc) == "rgb"
        if color_space == 65535 and not icc:
            raise MediaError("unsupported_color", "incompatible")
        gamma = image.info.get("gamma")
        if gamma is not None and (not isinstance(gamma, (int, float)) or abs(gamma - .45455) > .0001):
            raise MediaError("unsupported_color", "incompatible")
        chroma = image.info.get("chromaticity")
        srgb = (.3127, .3290, .64, .33, .30, .60, .15, .06)
        if chroma is not None and (len(chroma) != 8 or any(
            abs(a - b) > .0001 for a, b in zip(chroma, srgb, strict=True)
        )):
            raise MediaError("unsupported_color", "incompatible")
        image.load()
        return dict(format=image.format, width=width, height=height, orientation=orientation,
                    intermediate=convert or image.format in _DECODED_ONLY)


def _intermediate(path: Path, output: Path, limits: dict) -> dict:
    """The still as one lossless sRGB PNG, upright, holding pixels only (runs only in the
    bounded inspector process, after `_inspect_still` accepted `path`): an RGB ICC profile is
    converted to sRGB by LittleCMS (perceptual intent)."""
    from PIL import Image, ImageCms, ImageOps

    _bounded_decoders(limits)
    with Image.open(path, formats=STILL_FORMATS) as image:
        icc = image.info.get("icc_profile")
        pixels = ImageOps.exif_transpose(image).convert("RGB")
    if icc and _icc_kind(icc) == "rgb":
        pixels = ImageCms.profileToProfile(
            pixels, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"),
            renderingIntent=ImageCms.Intent.PERCEPTUAL, outputMode="RGB")
    clean = Image.new("RGB", pixels.size)
    clean.paste(pixels)
    with output.open("xb") as stream:
        clean.save(stream, "PNG", compress_level=1)
    return dict(width=clean.width, height=clean.height)


def _worker(payload: dict) -> None:
    """Set limits after a fresh exec, avoiding preexec_fn in a threaded worker."""
    limits = payload["limits"]
    if not payload["watched"]:  # a watched tool runs while it makes progress
        cpu = max(1, math.ceil(limits["cpu_seconds"]))
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_FSIZE, (payload["file_limit"], payload["file_limit"]))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (limits["memory_bytes"], limits["memory_bytes"]))
    operation = payload["operation"]
    if operation == "exec":
        os.execv(payload["argv"][0], payload["argv"])
    if operation == "inspect":
        result = _inspect_still(Path(payload["path"]), limits)
    elif operation == "intermediate":
        result = _intermediate(Path(payload["path"]), Path(payload["output"]), limits)
    elif operation == "identity":
        import PIL
        from PIL import features
        result = dict(
            python_version=platform.python_version(), pillow_version=PIL.__version__,
            littlecms_version=features.version("littlecms2") or "unavailable",
            libheif_version=pillow_heif.libheif_version() or "unavailable",
            jpeg_version=features.version("jpg") or "unavailable",
            zlib_version=features.version("zlib") or "unavailable",
        )
    else:
        raise MediaError("preparation_invalid", "incompatible")
    print(json.dumps(result, allow_nan=False))


class Preparer:
    """Prepares one copy of a photo or a video by its kind's recipe (`HouseRecipes`, or the
    variant's own), each tool in a fresh process bounded by `limits`: a still to one upright sRGB
    JPEG, a video to one `hvc1` MP4 the Pi plays (`VideoRecipe`), repackaged when it already is one
    and converted when not, checked against its recipe before it is handed back."""

    def __init__(self, ffmpeg: str = "ffmpeg", ffprobe: str = "ffprobe", *,
                 recipes: HouseRecipes = HouseRecipes(),
                 limits: PreparationLimits = PreparationLimits(), clock: Clock | None = None) -> None:
        self.recipes, self.limits, self.clock = recipes, limits, clock or SystemClock()
        self.ffmpeg, self.ffprobe = self._executable(ffmpeg), self._executable(ffprobe)
        self._build: BuildIdentity | None = None
        self._build_key: tuple[str, str, str] | None = None

    @staticmethod
    def _executable(name: str) -> Path:
        path = shutil.which(name)
        if path is None:
            raise MediaError("preparation_tool_missing", "incompatible")
        try:
            return Path(path).resolve(strict=True)
        except OSError:
            raise MediaError("preparation_tool_missing", "incompatible") from None

    async def _run(self, payload: dict, deadline: _Deadline, *, seconds: float | None = None,
                   file_limit: int | None = None, output_limit: int | None = None) -> bytes:
        """`payload` in one process bounded by time, CPU, memory, file size and output."""
        return await self._process(payload, min(deadline.remaining(),
                                                seconds or self.limits.wall_seconds),
                                   file_limit=file_limit, output_limit=output_limit,
                                   alive=deadline.remaining)

    async def _watched(self, argv: list[str], deadline: _Deadline, wall: asyncio.Timeout, *,
                       file_limit: int | None = None) -> None:
        """An ffmpeg command that runs for as long as it makes pictures: `stall_seconds` without
        a new one is preparation_timeout. Its memory and file size stay bounded; its time and CPU
        do not, and the deadline waits meanwhile."""
        with deadline.paused(wall):
            await self._process(dict(operation="exec", argv=[argv[0], "-progress", "pipe:1",
                                                             "-nostats", *argv[1:]]),
                                self.limits.stall_seconds, file_limit=file_limit, watched=True)

    async def _process(self, payload: dict, seconds: float, *, file_limit: int | None = None,
                       output_limit: int | None = None, watched: bool = False,
                       alive: Callable[[], object] = lambda: None) -> bytes:
        message = json.dumps({**payload, "limits": self.limits.model_dump(),
                              "file_limit": file_limit or self.limits.max_video_bytes,
                              "watched": watched}).encode()
        if len(message) > 64 * 1024:
            raise MediaError("preparation_limit", "incompatible")
        process = None
        completed = False
        tasks: list[asyncio.Task] = []
        try:
            async with asyncio.timeout(seconds) as limit:
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "media.prepare", "_worker",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, start_new_session=True,
                )

                async def read(stream: asyncio.StreamReader) -> bytes:
                    chunks, size = [], 0
                    while chunk := await stream.read(16 * 1024):
                        alive()
                        size += len(chunk)
                        if size > (output_limit or self.limits.max_tool_output_bytes):
                            raise MediaError("preparation_limit", "incompatible")
                        chunks.append(chunk)
                    return b"".join(chunks)

                async def follow(stream: asyncio.StreamReader) -> bytes:
                    """ffmpeg's `-progress` report: each new picture moves the limit on."""
                    made = 0
                    try:
                        while line := await stream.readline():
                            name, _, value = line.partition(b"=")
                            if name == b"frame" and value.strip().isdigit() and int(value) > made:
                                made = int(value)
                                limit.reschedule(asyncio.get_running_loop().time() + seconds)
                    except ValueError:  # a line longer than the stream's buffer: not ffmpeg's report
                        raise MediaError("preparation_limit", "incompatible") from None
                    return b""

                tasks = [asyncio.create_task((follow if watched else read)(process.stdout)),
                         asyncio.create_task(read(process.stderr)),
                         asyncio.create_task(process.wait())]
                process.stdin.write(message)
                await process.stdin.drain()
                process.stdin.close()
                output, _, returncode = await asyncio.gather(*tasks)
                alive()
                if returncode:
                    code = ("preparation_limit" if returncode in (-signal.SIGXFSZ, -signal.SIGXCPU)
                            else "preparation_invalid")
                    raise MediaError(code, "incompatible")
                completed = True
                return output
        except TimeoutError:
            raise MediaError("preparation_timeout") from None
        except OSError:
            raise MediaError("preparation_io") from None
        finally:
            if process is not None and not completed:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if process.returncode is None:
                    await process.wait()
            for task in tasks:
                if not task.done():
                    task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)

    async def _json(self, payload: dict, deadline: _Deadline, *, seconds: float | None = None,
                    file_limit: int | None = None) -> dict:
        data = await self._run(payload, deadline, seconds=seconds or self.limits.probe_seconds,
                               file_limit=file_limit)
        try:
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError
            if "error" in result:
                code = result["error"]
                if code not in {"preparation_limit", "preparation_invalid", "unsupported_media",
                                "unsupported_color", "metadata_mismatch"}:
                    code = "preparation_invalid"
                raise MediaError(code, "incompatible")
            return result
        except (ValueError, RecursionError, UnicodeError):
            raise MediaError("preparation_invalid", "incompatible") from None

    async def _identity(self, deadline: _Deadline) -> BuildIdentity:
        def fingerprint() -> tuple[str, str, str]:
            return (_file_hashes(self.ffmpeg, 128 * 1024**2, deadline)[2],
                    _file_hashes(self.ffprobe, 128 * 1024**2, deadline)[2],
                    _file_hashes(Path(__file__), 1024**2, deadline)[2])

        key = fingerprint()
        if self._build is None or self._build_key != key:
            ffmpeg_version = await self._run(dict(operation="exec", argv=[str(self.ffmpeg), "-version"]),
                                              deadline, seconds=self.limits.probe_seconds)
            ffprobe_version = await self._run(dict(operation="exec", argv=[str(self.ffprobe), "-version"]),
                                               deadline, seconds=self.limits.probe_seconds)
            inspector = await self._json(dict(operation="identity"), deadline)
            if fingerprint() != key:
                raise MediaError("preparation_build_changed")
            self._build = BuildIdentity(
                ffmpeg_sha256=key[0], ffprobe_sha256=key[1], preparation_sha256=key[2],
                ffmpeg_version=ffmpeg_version.decode("utf-8", errors="replace"),
                ffprobe_version=ffprobe_version.decode("utf-8", errors="replace"),
                **inspector, platform=platform.platform(),
                memory_limit_enforced=sys.platform.startswith("linux"),
            )
            self._build_key = key
        return self._build

    def _input_flags(self) -> list[str]:
        return ["-max_alloc", str(self.limits.memory_bytes // 2),
                "-protocol_whitelist", "file",
                "-format_whitelist", "jpeg_pipe,png_pipe,webp_pipe,mov",
                "-probesize", "5000000", "-analyzeduration", "1000000",
                "-threads", str(self.limits.threads)]

    async def _probe(self, path: Path, deadline: _Deadline) -> dict:
        entries = ("stream=index,codec_name,codec_type,width,height,duration,avg_frame_rate,"
                   "r_frame_rate,pix_fmt,sample_aspect_ratio,color_space,color_primaries,"
                   "color_transfer,color_range,profile,level,codec_tag_string:stream_side_data:"
                   "format=format_name,duration:stream_tags=rotate")
        return await self._json(dict(operation="exec", argv=[str(self.ffprobe), "-v", "error",
                                *self._input_flags(), "-show_entries", entries,
                                "-of", "json", str(path)]), deadline)

    @staticmethod
    def _orientation(stream: dict) -> int:
        matrices = [side for side in stream.get("side_data_list", [])
                    if side.get("side_data_type") == "Display Matrix"]
        if len(matrices) > 1:
            raise MediaError("unsupported_media", "incompatible")
        if matrices:
            value = matrices[0].get("displaymatrix")
            try:
                numbers = [int(n) for line in value.strip().splitlines()
                           for n in line.split(":", 1)[1].split()]
                if len(numbers) != 9 or any(numbers[i] for i in (2, 5, 6, 7)) or numbers[8] != 1 << 30:
                    raise ValueError
                corners = tuple(numbers[i] for i in (0, 1, 3, 4))
                if any(n not in (-65536, 0, 65536) for n in corners):
                    raise ValueError
                return _MATRICES[tuple(n // 65536 for n in corners)]
            except (ValueError, KeyError, IndexError, AttributeError, TypeError):
                raise MediaError("unsupported_media", "incompatible") from None
        rotation = stream.get("tags", {}).get("rotate", "0")
        try:
            number = float(rotation)
            if not math.isfinite(number) or number % 90:
                raise ValueError
            return {0: 1, 90: 8, 180: 3, 270: 6}[number % 360]
        except (ValueError, TypeError):
            raise MediaError("unsupported_media", "incompatible") from None

    @staticmethod
    def _number(value: object) -> float:
        try:
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError
            if isinstance(value, str) and len(value) > 64:
                raise ValueError
            result = float(value)
            if not math.isfinite(result) or result <= 0:
                raise ValueError
            return result
        except (ValueError, OverflowError, TypeError):
            raise MediaError("preparation_invalid", "incompatible") from None

    @classmethod
    def _fraction(cls, value: object, *, default: str | None = None) -> float:
        if value in (None, "N/A", "0/0", "0:1") and default is not None:
            value = default
        try:
            if not isinstance(value, str) or len(value) > 32:
                raise ValueError
            return cls._number(float(Fraction(value.replace(":", "/"))))
        except (ValueError, ZeroDivisionError, OverflowError):
            raise MediaError("preparation_invalid", "incompatible") from None

    async def _keyframe_gap(self, path: Path, duration: float, deadline: _Deadline) -> float:
        """The longest stretch of a video, in seconds, with no key frame to start from."""
        listing = await self._run(dict(operation="exec", argv=[
            str(self.ffprobe), "-v", "error", *self._input_flags(), "-select_streams", "v:0",
            "-show_entries", "packet=pts_time,flags", "-of", "csv=p=0", str(path)]), deadline,
            output_limit=_PACKET_LISTING_BYTES)
        times = []
        for line in listing.decode("ascii", "replace").splitlines():
            at, _, flags = line.partition(",")
            if flags.startswith("K"):
                try:
                    times.append(float(at))
                except ValueError:
                    return math.inf  # a key frame with no time: nothing to start from
        if not times:
            return math.inf
        times.sort()
        return max(b - a for a, b in itertools.pairwise([*times, max(times[0] + duration,
                                                                     times[-1])]))

    def _video(self, probe: dict, *, output: bool = False) -> VideoFacts:
        streams = probe.get("streams")
        if not isinstance(streams, list) or len(streams) > 16:
            raise MediaError("unsupported_media", "incompatible")
        videos = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"]
        if len(videos) != 1 or (output and len(streams) != 1):
            raise MediaError("unsupported_media", "incompatible")
        stream = videos[0]
        if stream.get("codec_name") not in (("hevc",) if output else ("h264", "hevc")):
            raise MediaError("unsupported_media", "incompatible")
        width, height = stream.get("width"), stream.get("height")
        if (type(width) is not int or type(height) is not int
                or not 0 < width <= self.limits.max_dimension
                or not 0 < height <= self.limits.max_dimension
                or width * height > self.limits.max_pixels):
            raise MediaError("preparation_limit", "incompatible")
        fmt = probe.get("format", {})
        if not isinstance(fmt, dict) or "mov" not in fmt.get("format_name", "").split(","):
            raise MediaError("unsupported_media", "incompatible")
        duration = self._number(stream.get("duration", fmt.get("duration")))
        if duration > self.limits.max_video_seconds:
            raise MediaError("preparation_limit", "incompatible")
        fps = self._fraction(stream.get("avg_frame_rate"), default=stream.get("r_frame_rate", "30/1"))
        if fps > 240:
            raise MediaError("preparation_limit", "incompatible")
        sar = self._fraction(stream.get("sample_aspect_ratio"), default="1:1")
        if not .1 <= sar <= 10:
            raise MediaError("unsupported_media", "incompatible")
        for field in ("color_space", "color_primaries", "color_transfer"):
            accepted = ("bt709",) if output else (None, "unknown", "unspecified", "bt709")
            if stream.get(field) not in accepted:
                raise MediaError("unsupported_color", "incompatible")
        for side in stream.get("side_data_list", []):
            name = str(side.get("side_data_type", "")).lower()
            if any(marker in name for marker in ("mastering", "light level", "dovi", "dolby", "hdr")):
                raise MediaError("unsupported_color", "incompatible")
        # A copy states its colour range; whether the Pi plays it is `mismatches`'s to say.
        if output and (stream.get("codec_tag_string") != "hvc1"
                       or stream.get("color_range") != "tv"):
            raise MediaError("preparation_invalid", "incompatible")
        level = stream.get("level")
        return VideoFacts(
            codec=stream["codec_name"], codec_profile=str(stream.get("profile")),
            level=level if type(level) is int else 0, pixel_format=str(stream.get("pix_fmt")),
            full_range=stream.get("color_range") == "pc", width=width, height=height, sar=sar,
            orientation=self._orientation(stream), fps=fps, duration=duration)

    @staticmethod
    def _size(width: int, height: int, recipe: StillRecipe | VideoRecipe, *, sar: float = 1,
              orientation: int = 1) -> tuple[int, int]:
        video = isinstance(recipe, VideoRecipe)
        long_edge = recipe.profile.long_edge if video else recipe.long_edge
        display_width, display_height = width * sar, float(height)
        if orientation >= 5:
            width, height = height, width
            display_width, display_height = display_height, display_width
        # Keep display aspect while fitting the original raster's oriented bounds.
        scale = min(1, width / display_width, height / display_height,
                    long_edge / max(display_width, display_height))
        if video:
            scale = min(scale, math.sqrt(recipe.profile.max_pixels / (display_width * display_height)))
        if not video:
            # Rounded to the nearest pixel (as central/photo_library/rendition.py `need_at`
            # rounds), so a copy at a Frame's exact need is never a pixel short of it; `scale`
            # keeps each side within the oriented raster.
            return (max(1, math.floor(display_width * scale + 0.5)),
                    max(1, math.floor(display_height * scale + 0.5)))
        step = 2
        result = (math.floor(display_width * scale / step) * step,
                  math.floor(display_height * scale / step) * step)
        if min(result) < step:
            raise MediaError("unsupported_media", "incompatible")
        return result

    async def prepare_rendition(self, asset: LibraryAsset, rendition: FetchedRendition,
                                destination: Path, *,
                                recipe: PreparationRecipe | None = None,
                                may_convert: bool = True) -> PreparedMedia:
        """The photo as Immich shows it (C10): a preview, full-size copy or original of any
        STILL_MEDIA_TYPES type, or a video's original, encoded by `recipe` (the variant's; the
        house recipe of the asset's kind when None). A recipe of the other kind is
        preparation_invalid before the file is read. Integrity is the fetched file's own sha256
        and size; its size and orientation are the file's (a preview is upright, a JPEG full-size
        copy may carry EXIF). A video that must be converted raises ConversionNeeded, before any
        output, unless `may_convert`."""
        recipe = recipe or self.recipes.of(asset.kind)
        if recipe.kind != asset.kind:
            raise MediaError("preparation_invalid", "incompatible")

        def verify(size: int, sha1: str, sha256: str) -> None:
            if sha256 != rendition.sha256 or size != rendition.size:
                raise MediaError("asset_integrity")
        return await self._prepare(rendition.path, destination, verify=verify,
                                   duration=asset.duration, made_from=rendition.rendition,
                                   recipe=recipe, may_convert=may_convert)

    def _repackage_argv(self, source: Path, destination: Path) -> list[str]:
        """The source's own pictures, untouched, in a clean MP4: one stream, no metadata. The
        filter writes the colour the check found into the stream's header, where a source may
        have left it out."""
        return [str(self.ffmpeg), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
                *self._input_flags(), "-i", str(source), *_PICTURES_ONLY, "-c:v", "copy", "-bsf:v",
                "hevc_metadata=colour_primaries=1:transfer_characteristics=1:"
                "matrix_coefficients=1:video_full_range_flag=0",
                "-tag:v", "hvc1", "-movflags", "+faststart", "-f", "mp4", str(destination)]

    def _reading_argv(self, build: BuildIdentity) -> list[str]:
        """ffmpeg reading one input as it is stored: the filters turn it, never the reader."""
        argv = [str(self.ffmpeg), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
                "-filter_threads", str(self.limits.threads), *self._input_flags(), "-noautorotate"]
        major = re.search(r"ffmpeg version (\d+)", build.ffmpeg_version)
        if major and int(major.group(1)) >= 6:
            argv += ["-display_rotation", "0"]
        return argv

    @staticmethod
    def _rate_limit(profile: PlaybackProfile, duration: float) -> str:
        """x265's bitrate ceiling (kbit/s and kbit) that keeps a copy `duration` long under the
        profile's `max_bytes`: only a long or a busy video meets it, and is then coarser."""
        total = profile.max_bytes * 8 / 1000 * .9  # x265 may run a little over
        window = min(_MAIN_TIER_KBITS, total / 4)
        rate = min(_MAIN_TIER_KBITS, (total - window) / duration)
        return f"vbv-maxrate={max(1, int(rate))}:vbv-bufsize={max(1, int(window))}"

    def _convert_argv(self, source: Path, destination: Path, video: VideoFacts,
                      size: tuple[int, int], recipe: VideoRecipe, build: BuildIdentity) -> list[str]:
        """`source` encoded to fit the recipe's profile at `size`."""
        profile, threads = recipe.profile, self.limits.video_threads
        fps = min(video.fps, profile.max_fps)
        level = f"{profile.max_level / 30:.1f}"
        filters = (f"{_filters(video.orientation, *size)},fps={fps:.8g},"
                   f"colorspace=iall=bt709:irange={'pc' if video.full_range else 'tv'}:"
                   "all=bt709:range=tv:format=yuv420p")
        return [*self._reading_argv(build), "-i", str(source), *_PICTURES_ONLY,
                "-vf", filters, "-c:v", "libx265", "-preset", recipe.preset,
                "-crf", str(recipe.crf), "-profile:v", "main",
                "-g", str(max(1, math.ceil(fps * recipe.gop_seconds))),
                "-threads", str(threads), "-x265-params",
                f"log-level=error:pools={threads}:level-idc={level}:high-tier=0:"
                + self._rate_limit(profile, video.duration),
                "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
                "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                "-color_range", "tv", "-movflags", "+faststart", "-f", "mp4", str(destination)]

    async def _made_video(self, destination: Path, source: VideoFacts, size: tuple[int, int],
                          recipe: VideoRecipe, deadline: _Deadline, wall: asyncio.Timeout,
                          ) -> VideoFacts:
        """The copy at `destination`, proved to be what the Pi plays and as long as its source,
        and decoded whole; anything else is preparation_invalid. Its weight and key frames were
        checked on the source or are the encoder's (`_rate_limit`, `gop_seconds`): a copy a little
        over its weight is still shown."""
        made = self._video(await self._probe(destination, deadline), output=True)
        if (mismatches(made, recipe.profile, size_bytes=0, keyframe_gap=0)
                or (made.width, made.height) != size
                or abs(made.duration - source.duration)
                > 1 / min(source.fps, recipe.profile.max_fps) + .05):
            raise MediaError("preparation_invalid", "incompatible")
        await self._watched([str(self.ffmpeg), "-nostdin", "-v", "error", "-xerror",
                             *self._input_flags(), "-noautorotate", "-i", str(destination),
                             "-map", "0:v:0", "-f", "null", "-"], deadline, wall)
        return made

    async def _prepare(self, original: Path, destination: Path, *, verify,
                       duration: float | None, made_from: FetchStep,
                       recipe: StillRecipe | VideoRecipe, may_convert: bool) -> PreparedMedia:
        video = isinstance(recipe, VideoRecipe)
        original, destination = Path(original).absolute(), Path(destination).absolute()
        start = self.clock.monotonic()
        if not math.isfinite(start):
            raise MediaError("clock_invalid")
        deadline = _Deadline(self.clock, start, start + self.limits.wall_seconds)
        created = False
        intermediate = destination.with_name(destination.name + ".png")
        decoded = False
        try:
            async with asyncio.timeout(self.limits.wall_seconds) as wall:
                size, sha1, original_sha256 = _file_hashes(original, self.limits.max_original_bytes, deadline)
                verify(size, sha1, original_sha256)
                cap = self.limits.max_video_bytes if video else self.limits.max_image_bytes
                if size + cap > self.limits.max_staging_bytes:
                    raise MediaError("preparation_limit", "incompatible")
                build = await self._identity(deadline)

                def claim() -> None:
                    nonlocal created
                    try:
                        os.close(os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
                    except FileExistsError:
                        raise MediaError("destination_exists", "incompatible") from None
                    created = True

                because: tuple[Mismatch, ...] | None = None
                if isinstance(recipe, VideoRecipe):
                    source = self._video(await self._probe(original, deadline))
                    if duration is None or abs(source.duration - duration) > .15:
                        raise MediaError("metadata_mismatch", "incompatible")
                    because = mismatches(source, recipe.profile, size_bytes=size, keyframe_gap=
                                         await self._keyframe_gap(original, source.duration, deadline))
                    made: VideoFacts | None = None
                    if not because:
                        claim()
                        try:
                            await self._run(dict(operation="exec", argv=self._repackage_argv(
                                original, destination)), deadline, file_limit=cap)
                            made = await self._made_video(destination, source, (source.width, source.height),
                                                          recipe, deadline, wall)
                        except MediaError as error:
                            if error.code != "preparation_invalid":
                                raise
                            because = (Mismatch.REPACKAGE_FAILED,)
                    if made is None:
                        if not may_convert:
                            raise ConversionNeeded(because)
                        fitted = self._size(source.width, source.height, recipe, sar=source.sar,
                                            orientation=source.orientation)
                        if not created:
                            claim()
                        await self._watched(self._convert_argv(original, destination, source, fitted,
                                                               recipe, build), deadline, wall,
                                            file_limit=cap)
                        made = await self._made_video(destination, source, fitted, recipe, deadline, wall)
                    width, height, shown_for = made.width, made.height, made.duration
                else:
                    facts = await self._json(dict(operation="inspect", path=str(original)), deadline)
                    still = original
                    if facts["intermediate"]:
                        decoded = True
                        await self._json(dict(operation="intermediate", path=str(original),
                                              output=str(intermediate)), deadline,
                                         seconds=self.limits.wall_seconds,
                                         file_limit=self.limits.max_staging_bytes)
                        facts = await self._json(dict(operation="inspect", path=str(intermediate)),
                                                 deadline)
                        if facts["format"] != "PNG" or facts["intermediate"] or facts["orientation"] != 1:
                            raise MediaError("preparation_invalid", "incompatible")
                        still = intermediate
                    orientation = facts["orientation"]
                    width, height = self._size(facts["width"], facts["height"], recipe,
                                               orientation=orientation)
                    shown_for = None
                    claim()
                    argv = [*self._reading_argv(build), "-f", _PIPES[facts["format"]], "-i", str(still),
                            *_PICTURES_ONLY, "-vf", _filters(orientation, width, height),
                            "-frames:v", "1", "-c:v", "mjpeg",
                            "-q:v", str(recipe.jpeg_quality), "-pix_fmt", "yuvj444p",
                            "-threads", str(self.limits.threads), "-f", "image2", "-update", "1",
                            str(destination)]
                    await self._run(dict(operation="exec", argv=argv), deadline, file_limit=cap)
                    copy = await self._json(dict(operation="inspect", path=str(destination)), deadline)
                    if (copy.get("format"), copy.get("width"), copy.get("height"),
                            copy.get("orientation")) != ("JPEG", width, height, 1):
                        raise MediaError("preparation_invalid", "incompatible")
                output_size, _, digest = _file_hashes(destination, cap, deadline)
                verify(*_file_hashes(original, self.limits.max_original_bytes, deadline))
                with destination.open("rb") as stream:
                    os.fsync(stream.fileno())
                deadline.remaining()
                if await self._identity(deadline) != build:
                    raise MediaError("preparation_build_changed")
                return PreparedMedia(
                    path=destination, original_sha256=original_sha256, build=build,
                    ready=MediaReady(sha256=digest, size=output_size, width=width, height=height,
                                     media_type="video/mp4" if video else "image/jpeg",
                                     duration=shown_for, made_from=made_from,
                                     converted_because=None if because is None
                                     else tuple(reason.value for reason in because)),
                )
        except TimeoutError:
            raise MediaError("preparation_timeout") from None
        except OSError:
            raise MediaError("preparation_io") from None
        finally:
            try:
                if decoded:
                    intermediate.unlink(missing_ok=True)
                if created and sys.exc_info()[0] is not None:
                    destination.unlink(missing_ok=True)
            except OSError:
                raise MediaError("staging_cleanup") from None


if __name__ == "__main__":
    if sys.argv[1:] != ["_worker"]:
        raise SystemExit(2)
    try:
        encoded = sys.stdin.buffer.read(64 * 1024 + 1)
        if len(encoded) > 64 * 1024:
            raise MediaError("preparation_limit", "incompatible")
        _worker(json.loads(encoded))
    except MediaError as error:
        print(json.dumps({"error": error.code}))
    except Exception:
        print(json.dumps({"error": "preparation_invalid"}))
