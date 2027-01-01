"""Clips at a media service (decision 0070): made once however many ask, kept on disk, and handed over at the door."""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import socket
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError
from test_immich_library import library_asset

from media.library_client import FetchedRendition
from media.models import MediaError
from media.prepare import Preparer
from media.work.client import AskedOf
from media.work.clip import Clip, ClipWanted
from media.work.clip_room import ClipRoom, prepared
from media.work.door import CLIP_PATH, Door
from media.work.model import REASONS, NotDone

KEY = "synthetic-media-service-key"


def wanted(number: int = 1, **changes) -> ClipWanted:
    return ClipWanted(video=library_asset(number, kind="video", **changes))


class Maker:
    """`Make`: so many bytes of a clip, once `opened`."""

    def __init__(self, size: int = 1000, *, opened: bool = True) -> None:
        self.size, self.made, self.given_up, self.opened = size, [], 0, asyncio.Event()
        if opened:
            self.opened.set()
        self.refuses: NotDone | None = None

    async def __call__(self, wanted: ClipWanted, to: Path) -> Clip:
        self.made.append(wanted.video.upstream_id)
        try:
            await self.opened.wait()
        except asyncio.CancelledError:
            self.given_up += 1
            raise
        if self.refuses:
            raise self.refuses
        data = wanted.video.upstream_id.encode().ljust(self.size, b".")
        to.write_bytes(data)
        return Clip(sha256=hashlib.sha256(data).hexdigest(), size=len(data), width=1920, height=1080, duration=10)


def room(folder: Path, make: Maker, recipe: str = "one", **given) -> ClipRoom:
    return ClipRoom(make, recipe, folder, **{"keeps": 10_000, **given})


async def read(clips, sha256: str) -> bytes:
    return b"".join([part async for part in clips.file(sha256)])


def test_a_clip_is_made_once_for_all_who_ask_and_after_a_restart_too(tmp_path):
    async def check():
        make = Maker()
        clips = room(tmp_path, make)
        first, second = await asyncio.gather(clips.clip(wanted()), clips.clip(wanted()))
        assert first == second == await clips.clip(wanted()) and len(make.made) == 1
        again = Maker()
        clips = room(tmp_path, again)
        assert await clips.clip(wanted()) == first and again.made == []
        assert hashlib.sha256(await read(clips, first.sha256)).hexdigest() == first.sha256
        await room(tmp_path, again, recipe="another").clip(wanted())
        assert len(again.made) == 1, "what another recipe made is not what is asked for"
    asyncio.run(check())


def test_work_is_given_up_only_when_nobody_waits_for_it(tmp_path):
    async def check():
        make = Maker(opened=False)
        clips = room(tmp_path, make)
        one, other = (asyncio.ensure_future(clips.clip(wanted())) for _ in range(2))
        await asyncio.sleep(.01)
        one.cancel()
        await asyncio.sleep(.01)
        assert make.given_up == 0
        other.cancel()
        await asyncio.wait((one, other))
        assert make.given_up == 1 and list(tmp_path.iterdir()) == [], "and leaves nothing"
        make.opened.set()
        assert (await clips.clip(wanted())).size == 1000
    asyncio.run(check())


def test_one_is_made_at_a_time_and_one_that_cannot_be_made_is_told_to_all_who_ask(tmp_path):
    async def check():
        make = Maker(opened=False)
        clips = room(tmp_path, make)
        asked = [asyncio.ensure_future(clips.clip(wanted(number))) for number in (1, 2)]
        await asyncio.sleep(.01)
        assert len(make.made) == 1
        make.refuses = NotDone("unreadable")
        make.opened.set()
        for answer in await asyncio.gather(*asked, return_exceptions=True):
            assert isinstance(answer, NotDone) and answer.reason == "unreadable"
    asyncio.run(check())


def test_the_clips_longest_unused_make_space_for_new_ones(tmp_path):
    async def check():
        clips = room(tmp_path, Maker(), keeps=2000)
        one, two = await clips.clip(wanted(1)), await clips.clip(wanted(2))
        await read(clips, one.sha256)
        await clips.clip(wanted(3))
        assert await read(clips, one.sha256)
        with pytest.raises(NotDone) as gone:
            await read(clips, two.sha256)
        assert gone.value.reason == "gone"
        assert len(list(tmp_path.glob("*.mp4"))) == len(list(tmp_path.glob("*.json"))) == 2
    asyncio.run(check())


def test_what_a_stop_left_half_done_is_not_taken_for_a_clip(tmp_path):
    async def check():
        made = await room(tmp_path, Maker()).clip(wanted())
        [file] = tmp_path.glob("*.mp4")
        file.write_bytes(b"cut")
        (tmp_path / "making-left").mkdir()
        make = Maker()
        clips = room(tmp_path, make)
        assert not (tmp_path / "making-left").exists() and not file.exists()
        assert await clips.clip(wanted()) == made and len(make.made) == 1
    asyncio.run(check())


def test_a_clip_whose_file_someone_removed_is_made_again(tmp_path):
    async def check():
        make = Maker()
        clips = room(tmp_path, make)
        clip = await clips.clip(wanted())
        for file in tmp_path.iterdir():
            file.unlink()
        with pytest.raises(NotDone, match="gone"):
            await read(clips, clip.sha256)
        assert await clips.clip(wanted()) == clip and len(make.made) == 2
        assert await read(clips, clip.sha256)
    asyncio.run(check())


@pytest.mark.parametrize("reason, tries", [("unreadable", 1), ("lost", 2), ("library-away", 2)])
def test_what_cannot_be_read_is_fetched_once_and_what_failed_for_now_again(tmp_path, reason, tries):
    async def check():
        make = Maker()
        make.refuses = NotDone(reason)
        clips = room(tmp_path, make)
        for _ in range(2):
            with pytest.raises(NotDone, match=reason):
                await clips.clip(wanted())
        assert len(make.made) == tries
    asyncio.run(check())


def test_a_clip_is_asked_of_a_video_alone_and_is_no_longer_than_any_converted():
    with pytest.raises(ValidationError):
        ClipWanted(video=library_asset(1))
    with pytest.raises(ValidationError):
        Clip(sha256="0" * 64, size=1, width=1, height=1, duration=90_000)


# The door ------------------------------------------------------------------------------------------------


@asynccontextmanager
async def door(clips: ClipRoom | None, key: str | None = None):
    listener = socket.create_server(("127.0.0.1", 0))
    serving = asyncio.ensure_future(Door(None, clips=clips, key=key).serve(listener))
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        serving.cancel()
        await asyncio.wait((serving,))


def test_a_clip_is_asked_for_waited_for_and_fetched_through_the_door(tmp_path, monkeypatch):
    """A wait longer than the asker's patience with silence. Mutation probe: no beat."""
    monkeypatch.setattr("media.work.door.BEAT_SECONDS", .02)
    monkeypatch.setattr("media.work.client._CLIP_TIMES", httpx.Timeout(5, read=1))         # a busy machine can stop for some of it

    async def check():
        make = Maker(300_000, opened=False)
        async with door(room(tmp_path, make, keeps=10**6), KEY) as address:
            asked = asyncio.ensure_future(AskedOf(address, KEY).clip(wanted()))
            await asyncio.sleep(1.5)
            assert not asked.done()
            make.opened.set()
            clip = await asked
            data = await read(AskedOf(address, KEY), clip.sha256)
            assert (len(data), hashlib.sha256(data).hexdigest()) == (clip.size, clip.sha256)
            for stranger in (AskedOf(address), AskedOf(address, "another-key-altogether")):
                with pytest.raises(NotDone):
                    await stranger.clip(wanted())
                with pytest.raises(NotDone):
                    await read(stranger, clip.sha256)
            with pytest.raises(NotDone) as gone:
                await read(AskedOf(address, KEY), "0" * 64)
            assert gone.value.reason == "gone"
    asyncio.run(check())


@pytest.mark.parametrize("reason", REASONS)
def test_every_reason_crosses(tmp_path, reason):
    async def check():
        make = Maker()
        make.refuses = NotDone(reason)
        async with door(room(tmp_path, make)) as address:
            with pytest.raises(NotDone) as refused:
                await AskedOf(address).clip(wanted())
            assert refused.value.reason == reason
    asyncio.run(check())


def test_hanging_up_stops_the_work(tmp_path):
    async def check():
        make = Maker(opened=False)
        async with door(room(tmp_path, make)) as address:
            asked = asyncio.ensure_future(AskedOf(address).clip(wanted()))
            async with asyncio.timeout(5):
                while not make.made:
                    await asyncio.sleep(.01)
                asked.cancel()
                while not make.given_up:
                    await asyncio.sleep(.01)
    asyncio.run(check())


def test_a_door_that_makes_no_clips_or_breaks_off_is_lost():
    async def check():
        async with door(None) as address:
            with pytest.raises(NotDone) as refused:
                await AskedOf(address).clip(wanted())
            assert refused.value.reason == "lost"
        for body in (b"", b"\n\n", b"\n{\"clip\": ", b"[]\n", b'{"reason": "tired"}\n', b'{"clip": {"sha256": 1}}\n', b"x" * 9000):
            answers = httpx.MockTransport(lambda request, body=body: httpx.Response(200, content=body))
            with pytest.raises(NotDone) as refused:
                await AskedOf("http://media.test", transport=answers).clip(wanted())
            assert refused.value.reason == "lost"
    asyncio.run(check())


def test_what_is_no_clip_path_is_refused(tmp_path):
    async def check():
        async with door(room(tmp_path, Maker())) as address, httpx.AsyncClient(trust_env=False) as client:
            for path in ("/v1/clips/", "/v1/clips/../secret", "/v1/clips/" + "g" * 64, "/v1/clips/" + "0" * 65):
                assert (await client.get(address + path)).status_code == 404
            still = {"video": library_asset(1).model_dump(mode="json")}
            assert (await client.post(address + CLIP_PATH, content=json.dumps(still))).status_code == 400
    asyncio.run(check())


# What makes them -----------------------------------------------------------------------------------------


class Library:
    def __init__(self, file: Path | None = None, error: Exception | None = None) -> None:
        self.file, self.error, self.closed = file, error, 0

    async def fetch_rendition(self, asset, *, plan, needs, destination) -> FetchedRendition:
        if self.error:
            raise self.error
        assert tuple(plan) == ("original",)
        shutil.copy(self.file, destination)
        data = destination.read_bytes()
        return FetchedRendition(path=destination, rendition="original", media_type="video/mp4", size=len(data),
                                sha256=hashlib.sha256(data).hexdigest(), width=asset.width, height=asset.height, measured=())

    async def close(self) -> None:
        self.closed += 1


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required for real preparation integration tests")
def test_a_phones_video_becomes_what_the_players_play(tmp_path):
    """H.264 with sound in, HEVC without out."""
    video = tmp_path / "phone.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1", "-f", "lavfi",
                    "-i", "sine=duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", video], check=True)
    library = Library(video)

    async def check():
        clips = ClipRoom(prepared(lambda: library, Preparer()), "house", tmp_path / "clips", keeps=10**8)
        clip = await clips.clip(wanted(width=640, height=360, duration=1.0))
        file = tmp_path / "fetched.mp4"
        file.write_bytes(await read(clips, clip.sha256))
        assert (clip.width, clip.height, round(clip.duration, 1)) == (640, 360, 1)
        said = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", file],
                              capture_output=True, text=True, check=True)
        assert said.stdout.split() == ["hevc"] and library.closed == 1
        assert sorted(path.suffix for path in (tmp_path / "clips").iterdir()) == [".json", ".mp4"], "the original is not kept"
    asyncio.run(check())


@pytest.mark.parametrize("error, reason", [(MediaError("upstream_timeout"), "library-away"), (MediaError("asset_changed"), "gone"),
                                           (MediaError("asset_missing"), "gone"), (MediaError("asset_permission", "permission"), "library-away"),
                                           (MediaError("staging_io"), "lost"), (MediaError("preparation_timeout"), "lost"),
                                           (MediaError("unsupported_color", "incompatible"), "unreadable")])
def test_what_stands_in_the_way_is_told_in_the_works_own_words(tmp_path, error, reason):
    async def check():
        clips = ClipRoom(prepared(lambda: Library(error=error), None), "house", tmp_path, keeps=1)
        with pytest.raises(NotDone) as refused:
            await clips.clip(wanted())
        assert refused.value.reason == reason
    asyncio.run(check())
