"""Media work (decision 0068): the picture, one piece of work in a program of its own, and the door it is asked at,
on this machine or another. Synthetic pictures; no Immich, no systemd."""
from __future__ import annotations

import asyncio
import functools
import hashlib
import io
import os
import signal
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pillow_heif
import pytest
from PIL import Image, ImageCms
from test_immich_library import ref

from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed
from media.immich import LibraryLimits, _measure
from media.library_client import FetchedRendition
from media.models import MediaError
from media.work import heif
from media.work.alone import alone
from media.work.bench import Bench
from media.work.client import AskedOf
from media.work.door import Door
from media.work.model import PICTURE_BYTES, REASONS, NotDone, Picture, PictureWanted
from media.work.picture import PIXELS_ON_A_PI, picture_of

FRAME = FrameNeed(aspect=16 / 9, width=1920, height=1080)
KEY = "synthetic-media-service-key"
LIBHEIF = str(next(Path(pillow_heif.__file__).parents[1].glob("pillow_heif.libs/libheif-*")))
RED, BLUE = (200, 30, 30), (30, 30, 200)


def photo(width: int = 4000, height: int = 3000, **changes) -> LibraryAsset:
    return LibraryAsset(**{"connection_ref": "main", "upstream_id": ref(1), "revision": "a" * 40, "kind": "image",
                           "taken_at": 1_700_000_000.0, "width": width, "height": height, **changes})


WANTED = PictureWanted(photo=photo(), need=FRAME)


def halves(width: int, height: int) -> Image.Image:
    """Red on the left, blue on the right."""
    image = Image.new("RGB", (width, height), RED)
    image.paste(BLUE, (width // 2, 0, width, height))
    return image


def file(tmp_path: Path, image: Image.Image, kind: str = "JPEG", **how) -> Path:
    path = tmp_path / f"photo.{kind.lower()}"
    image.save(path, kind, **how)
    return path


def turned(orientation: int) -> bytes:
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010E] = "a caption nobody asked for"
    return exif.tobytes()


def opened(made: Picture) -> Image.Image:
    image = Image.open(io.BytesIO(made.jpeg))
    assert (image.format, image.mode, image.size) == ("JPEG", "RGB", (made.width, made.height))
    assert not image.getexif() and "icc_profile" not in image.info
    return image


def near(pixel, colour, within: int = 12) -> bool:
    return all(abs(a - b) <= within for a, b in zip(pixel, colour, strict=True))


# --- the picture ---------------------------------------------------------------------------

@pytest.mark.parametrize("size,need,made", [
    ((4000, 3000), FRAME, (1920, 1440)),                                              # wide as the Frame
    ((3000, 4000), FRAME, (1920, 2560)),
    ((6000, 2000), FRAME, (3240, 1080)),                                              # tall as the Frame
    ((1600, 900), FRAME, (1600, 900)),                                                # never larger than it was
    ((4000, 3000), FrameNeed(aspect=9 / 16, width=1080, height=1920), (2560, 1920))])
def test_a_picture_holds_the_frames_pixels_and_no_more(tmp_path, size, need, made):
    picture = picture_of(file(tmp_path, halves(*size)), need, PIXELS_ON_A_PI)
    assert all(abs(got - wanted) <= 2 for got, wanted in zip((picture.width, picture.height), made, strict=True))
    image = opened(picture)
    assert near(image.getpixel((20, 20)), RED) and near(image.getpixel((image.width - 20, 20)), BLUE)


def test_a_photo_on_its_side_is_made_upright_at_the_upright_size(tmp_path):
    picture = picture_of(file(tmp_path, halves(4000, 3000), exif=turned(6)), FRAME, PIXELS_ON_A_PI)     # a quarter turn right
    assert abs(picture.width - 1920) <= 2 and abs(picture.height - 2560) <= 2
    image = opened(picture)
    assert near(image.getpixel((20, 20)), RED) and near(image.getpixel((20, image.height - 20)), BLUE)


def test_a_profiles_colours_are_kept_as_srgb(tmp_path):
    """A profile that swaps nothing but the curve: the pixels change, and the picture says sRGB by saying nothing."""
    linear = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    picture = picture_of(file(tmp_path, halves(1600, 900), icc_profile=linear), FRAME, PIXELS_ON_A_PI)
    assert near(opened(picture).getpixel((20, 20)), RED)


def test_a_photo_past_the_limit_is_decoded_smaller_by_the_decoder_or_refused(tmp_path):
    limit = 1_000_000
    picture = picture_of(file(tmp_path, halves(4000, 3000)), FRAME, limit)
    assert picture.width * picture.height <= 1920 * 1440 + 4000
    opened(picture)
    with pytest.raises(NotDone, match="unreadable"):
        picture_of(file(tmp_path, halves(4000, 3000), "PNG"), FRAME, limit)


@pytest.mark.parametrize("content", [b"", b"not a picture", b"\xff\xd8\xff\xe0 and then nothing"])
def test_what_is_no_picture_is_unreadable(tmp_path, content):
    path = tmp_path / "photo"
    path.write_bytes(content)
    with pytest.raises(NotDone, match="unreadable"):
        picture_of(path, FRAME, PIXELS_ON_A_PI)


def test_a_photo_cut_short_is_unreadable(tmp_path):
    path = file(tmp_path, halves(2000, 1500))
    path.write_bytes(path.read_bytes()[:-2000])
    with pytest.raises(NotDone, match="unreadable"):
        picture_of(path, FRAME, PIXELS_ON_A_PI)


# --- HEIC, by the system's library -----------------------------------------------------------

def _heic(path: Path) -> Picture:
    heif.register(LIBHEIF)
    return picture_of(path, FRAME, PIXELS_ON_A_PI)


def heic(tmp_path: Path, size=(2400, 1800), **how) -> Path:
    path = tmp_path / "photo.heic"
    pillow_heif.from_pillow(halves(*size)).save(path, quality=90, **how)
    return path


def test_a_heic_photo_is_read_with_the_systems_library(tmp_path):
    picture = asyncio.run(alone(20, _heic, heic(tmp_path)))
    assert abs(picture.width - 1920) <= 2 and abs(picture.height - 1440) <= 2
    image = opened(picture)
    assert near(image.getpixel((20, 20)), RED) and near(image.getpixel((image.width - 20, 20)), BLUE)


def test_a_heic_photo_cut_short_is_unreadable_and_a_missing_library_is_said(tmp_path):
    path = heic(tmp_path)
    path.write_bytes(path.read_bytes()[:200])
    with pytest.raises(NotDone, match="unreadable"):
        asyncio.run(alone(20, _heic, path))
    with pytest.raises(OSError):
        heif.register("libheif-that-is-not-there.so")


# --- a program of its own ----------------------------------------------------------------------

def _refuses() -> None:
    raise NotDone("gone")


def _dies(how: int) -> None:
    os.kill(os.getpid(), how)


def _breaks() -> None:
    raise RuntimeError("a fault of the work's own")


def _tells_and_waits(path: Path) -> None:
    path.write_text(str(os.getpid()))
    time.sleep(60)


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


@pytest.mark.parametrize("work,reason", [(_refuses, "gone"), (_breaks, "lost"),
                                         (functools.partial(_dies, signal.SIGKILL), "lost"),
                                         (functools.partial(_dies, signal.SIGSEGV), "lost")])
def test_work_that_ends_badly_takes_nothing_along(work, reason):
    with pytest.raises(NotDone) as refused:
        asyncio.run(alone(20, work))
    assert refused.value.reason == reason


def test_giving_up_stops_the_program(tmp_path):
    async def go() -> int:
        said = tmp_path / "pid"
        working = asyncio.ensure_future(alone(20, _tells_and_waits, said))
        async with asyncio.timeout(20):
            while not said.exists() or not said.read_text():
                await asyncio.sleep(.01)
        working.cancel()
        with pytest.raises(asyncio.CancelledError):
            await working
        return int(said.read_text())

    assert _gone(asyncio.run(go()))


# --- the bench -------------------------------------------------------------------------------

def _reads() -> None:
    pass


class Library:
    def __init__(self, copy: Path | None = None, problem: Exception | None = None) -> None:
        self.copy, self.problem, self.closed = copy, problem, 0
        self.plans: list[tuple[str, ...]] = []

    async def fetch_rendition(self, asset, *, plan, needs, destination) -> FetchedRendition:
        self.plans.append(tuple(plan))
        assert needs == (FRAME,)
        if self.problem is not None:
            raise self.problem
        data = self.copy.read_bytes()
        destination.write_bytes(data)
        return FetchedRendition(path=destination, rendition=plan[-1], media_type="image/jpeg", size=len(data),
                                sha256=hashlib.sha256(data).hexdigest(), width=4000, height=3000, measured=())

    async def close(self) -> None:
        self.closed += 1


def bench(library: Library | None) -> Bench:
    return Bench(lambda: library, reads=_reads, pixels_max=PIXELS_ON_A_PI)


def test_the_bench_works_from_the_largest_copy_the_library_has(tmp_path):
    library = Library(file(tmp_path, halves(4000, 3000)))
    original = {"media_type": "image/jpeg", "width": 4000, "height": 3000}
    made = asyncio.run(bench(library).picture(PictureWanted(photo=photo(original=original), need=FRAME)))
    opened(made)
    assert library.plans[0][-1] == "original" and library.closed == 1


@pytest.mark.parametrize("code,reason", [("asset_changed", "gone"), ("upstream_unavailable", "library-away"),
                                         ("upstream_timeout", "library-away"), ("upstream_permission", "library-away"),
                                         ("upstream_invalid", "unreadable")])
def test_what_the_library_answers_is_told_in_the_works_own_words(code, reason):
    library = Library(problem=MediaError(code))
    with pytest.raises(NotDone) as refused:
        asyncio.run(bench(library).picture(WANTED))
    assert refused.value.reason == reason and library.closed == 1


def test_a_bench_with_no_library_says_so():
    with pytest.raises(NotDone, match="library-away"):
        asyncio.run(bench(None).picture(WANTED))


def test_a_bench_with_no_room_is_busy_and_has_room_again_once_someone_gives_up(monkeypatch):
    monkeypatch.setattr("media.work.bench.ROOM_SECONDS", .05)

    class Slow(Library):
        async def fetch_rendition(self, *_, **__):
            await asyncio.sleep(60)

    async def go() -> None:
        one = bench(Slow())
        working = asyncio.ensure_future(one.picture(WANTED))
        await asyncio.sleep(.01)
        with pytest.raises(NotDone, match="busy"):
            await one.picture(WANTED)
        working.cancel()
        with pytest.raises(asyncio.CancelledError):
            await working
        again = asyncio.ensure_future(one.picture(WANTED))
        await asyncio.sleep(.1)
        assert not again.done()
        again.cancel()

    asyncio.run(go())


# --- the door and who asks at it ----------------------------------------------------------------

class Work:
    """`MediaWork` that answers what it is given."""

    def __init__(self, answer: Picture | NotDone | None = None) -> None:
        self.answer, self.asked, self.given_up = answer, [], asyncio.Event()

    async def picture(self, wanted: PictureWanted) -> Picture:
        self.asked.append(wanted)
        if self.answer is None:
            try:
                await asyncio.sleep(60)
            finally:
                self.given_up.set()
        if isinstance(self.answer, NotDone):
            raise self.answer
        return self.answer


@asynccontextmanager
async def door(work: Work, key: str | None = None):
    listener = socket.create_server(("127.0.0.1", 0))
    serving = asyncio.ensure_future(Door(work, key=key).serve(listener))
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        serving.cancel()
        with pytest.raises(asyncio.CancelledError):
            await serving


MADE = Picture(b"\xff\xd8 synthetic \xff\xd9", 1920, 1440)


def test_what_is_asked_at_the_door_is_asked_of_the_work_and_answered_whole():
    async def go() -> None:
        work = Work(MADE)
        async with door(work, KEY) as address:
            assert await AskedOf(address, KEY).picture(WANTED) == MADE
            assert await AskedOf(address + "/", KEY).picture(WANTED) == MADE
        assert work.asked == [WANTED, WANTED]

    asyncio.run(go())


@pytest.mark.parametrize("reason", REASONS)
def test_every_reason_crosses(reason):
    async def go() -> None:
        async with door(Work(NotDone(reason))) as address:
            with pytest.raises(NotDone) as refused:
                await AskedOf(address).picture(WANTED)
            assert refused.value.reason == reason

    asyncio.run(go())


@pytest.mark.parametrize("key", [None, "another-synthetic-key"])
def test_without_the_key_nobody_is_heard(key):
    async def go() -> None:
        work = Work(MADE)
        async with door(work, KEY) as address:
            with pytest.raises(NotDone, match="lost"):
                await AskedOf(address, key).picture(WANTED)
            async with httpx.AsyncClient(trust_env=False) as client:
                assert (await client.post(address + "/v1/picture", content=b"{}")).status_code == 401
                assert (await client.get(address + "/healthz")).status_code == 200
        assert work.asked == []

    asyncio.run(go())


def test_what_is_no_ask_is_refused():
    async def go() -> None:
        work = Work(MADE)
        async with door(work) as address, httpx.AsyncClient(trust_env=False) as client:
            assert (await client.get(address + "/healthz")).status_code == 200
            assert (await client.get(address + "/v1/picture")).status_code == 404
            assert (await client.post(address + "/v1/other", content=b"{}")).status_code == 404
            for content in (b"", b"{}", b"[" * 1000, WANTED.model_dump_json().encode()[:-1]):
                assert (await client.post(address + "/v1/picture", content=content)).status_code == 400
            assert (await client.post(address + "/v1/picture", content=b" " * 20_000)).status_code == 413
        assert work.asked == []

    asyncio.run(go())


def test_hanging_up_stops_the_work():
    async def go() -> None:
        work = Work()
        async with door(work) as address:
            asking = asyncio.ensure_future(AskedOf(address).picture(WANTED))
            async with asyncio.timeout(5):
                while not work.asked:
                    await asyncio.sleep(.01)
                asking.cancel()
                await work.given_up.wait()

    asyncio.run(go())


def test_a_door_that_is_not_there_or_answers_nonsense_is_lost(tmp_path):
    def nonsense(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>")

    async def go() -> None:
        for asked in (AskedOf(tmp_path / "no.sock"), AskedOf("http://127.0.0.1:1"),
                      AskedOf("http://service.test", transport=httpx.MockTransport(nonsense))):
            with pytest.raises(NotDone, match="lost"):
                await asked.picture(WANTED)

    asyncio.run(go())


def test_a_door_on_a_socket_ends_once_nobody_asks(tmp_path):
    async def go() -> None:
        path = tmp_path / "media.sock"
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(path))
            listener.listen()
            serving = asyncio.ensure_future(Door(Work(MADE)).serve(listener, idle=.3))
            assert await AskedOf(path).picture(WANTED) == MADE
            assert not serving.done()
            async with asyncio.timeout(5):
                await serving

    asyncio.run(go())


def test_a_picture_is_never_larger_than_a_node_keeps(tmp_path):
    """Noise, which no quality makes small at once: it is made less fine until it fits."""
    noise = Image.effect_noise((2000, 1500), 60).convert("RGB")
    fine = io.BytesIO()
    noise.save(fine, "JPEG", quality=92)
    assert fine.tell() > PICTURE_BYTES / 2
    wide = FrameNeed(aspect=4 / 3, width=4000, height=3000)
    picture = picture_of(file(tmp_path, noise.resize((4000, 3000)), quality=95), wide, PIXELS_ON_A_PI)
    assert (picture.width, picture.height) == (4000, 3000) and len(picture.jpeg) <= PICTURE_BYTES


def test_a_photo_in_colours_nothing_here_converts_is_refused_alike_everywhere(tmp_path):
    """PQ, by the file's own colour box, whichever library decodes it."""
    path = tmp_path / "hdr.heic"
    pillow_heif.from_pillow(halves(800, 600)).save(path, quality=90, save_nclx_profile=True, color_primaries=9,
                                                   transfer_characteristics=16, matrix_coefficients=9)
    with pytest.raises(NotDone, match="unreadable"):
        asyncio.run(alone(20, _heic, path))


def test_a_small_file_of_many_pixels_is_refused_without_decoding_it(tmp_path, monkeypatch):
    """A PNG's turn is looked for before its pixels only. Mutation probe: ask `getexif` of every PNG."""
    path = file(tmp_path, Image.new("RGB", (6000, 6000)), "PNG")
    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.load", lambda _self: pytest.fail("decoded"))
    with pytest.raises(NotDone, match="unreadable"):
        picture_of(path, FRAME, PIXELS_ON_A_PI)
    assert _measure(path, LibraryLimits()) == (6000, 6000)


@pytest.mark.parametrize("address", ["http://media:port", "http://[fe80::1", "http://xn--a:8095"])
def test_an_address_nobody_has_is_lost_not_a_fault(address):
    with pytest.raises(NotDone, match="lost"):
        asyncio.run(AskedOf(address).picture(WANTED))


def test_an_answer_larger_than_a_picture_is_lost():
    async def go() -> None:
        for made in (Picture(bytes(PICTURE_BYTES + 1), 10, 10), Picture(b"x", 20_000, 10)):
            async with door(Work(made)) as address:
                with pytest.raises(NotDone, match="lost"):
                    await AskedOf(address).picture(WANTED)

    asyncio.run(go())


def test_whoever_does_not_read_the_answer_is_not_waited_for(monkeypatch):
    monkeypatch.setattr("media.work.door.ANSWER_SECONDS", .1)

    async def go() -> None:
        with socket.create_server(("127.0.0.1", 0)) as listener:
            serving = asyncio.ensure_future(Door(Work(Picture(bytes(30_000_000), 10, 10))).serve(listener, idle=.2))
            body = WANTED.model_dump_json().encode()
            _, writer = await asyncio.open_connection(*listener.getsockname(), limit=1024)
            writer.write(b"POST /v1/picture HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            async with asyncio.timeout(5):
                await serving
            writer.close()

    asyncio.run(go())
