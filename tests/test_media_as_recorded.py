"""Clips of videos as they were recorded (decision 0071), from real files: what a Player plays is passed on picture for
picture and nothing else with it, and what it does not play is left for a conversion."""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import shutil
import struct
import subprocess
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

import media.work.mp4
from central.photo_library.model import ConnectionSecret, LibraryAsset
from media.immich import ImmichClient
from media.models import MediaError
from media.work.as_recorded import LOOK_BYTES, AsRecorded
from media.work.clip import ClipWanted
from media.work.model import NotDone
from media.work.mp4 import NotPlain, box_at, recorded

with_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required for real preparation integration tests")
BT709 = ("-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv")
PLAIN = Path(__file__).with_name("fixtures") / "plain-video.mp4"
"""`film(PLAIN, "-crf", "45", size="160x120")`: two seconds, for wherever there is no ffmpeg."""
PLACE = (b"earth", b"12.3456")                                  # as an MP4 and as QuickTime name it
ASSET = "10000000-0000-4000-8000-000000000001"


def film(to: Path, *more: str, size: str = "640x360", rate: str = "30", seconds: float = 2, x265: str = "keyint=30",
         coder: str = "libx265", pixels: str = "yuv420p", colour=BT709, sound: bool = True) -> Path:
    """A phone's video: its tables last, with sound, a place and a time."""
    heard = ("-f", "lavfi", "-i", f"sine=duration={seconds}", "-c:a", "aac") if sound else ()
    coded = ("-tag:v", "hvc1", "-x265-params", f"log-level=none:pools=1:{x265}") if coder == "libx265" else ()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}",
                    *heard[:4], "-c:v", coder, "-preset", "ultrafast", "-pix_fmt", pixels, *coded, *colour, *heard[4:],
                    "-metadata", "location=+12.3456-098.7654/", "-metadata", "creation_time=2026-07-04T12:00:00Z",
                    *more, str(to)], check=True)
    return to


def video(duration: float = 2, **changes) -> LibraryAsset:
    return LibraryAsset(**{"connection_ref": "main", "upstream_id": ASSET, "revision": "a" * 40, "kind": "video",
                           "taken_at": 1_700_000_000, "width": 640, "height": 360, "duration": duration, **changes})


class Shelf:
    """The library's one file, by ranges."""

    def __init__(self, data: bytes) -> None:
        self.data, self.sent, self.asked, self.error, self.closed = data, 0, 0, None, 0

    def __call__(self):
        return self

    async def unchanged(self, asset) -> None:
        if self.error is not None:
            raise self.error

    async def original_part(self, asset, start, count):
        self.asked += 1
        part = self.data[start:start + count]
        self.sent += len(part)
        return part, len(self.data)

    async def original_bytes(self, asset, start, stop):
        if self.error is not None:
            raise self.error
        pieces = random.Random(stop)
        while start < stop:
            count = min(pieces.choice((1, 700, 65_536)), stop - start)
            yield self.data[start:start + count]
            start += count

    async def close(self) -> None:
        self.closed += 1


def made(library: Shelf, duration: float = 2, **changes) -> tuple[object, bytes]:
    async def check():
        maker = AsRecorded(library)
        clip = await maker.clip(ClipWanted(video=video(duration, **changes)))
        return clip, b"".join([part async for part in maker.file(clip.sha256)])
    return asyncio.run(check())


def probe(path: Path, *ask: str) -> dict:
    return json.loads(subprocess.run(["ffprobe", "-v", "error", *ask, "-of", "json", str(path)], check=True, capture_output=True).stdout)


def pictures(path: Path) -> list[str]:
    """Each picture's time and digest, as a decoder has them."""
    lines = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "framemd5", "-"],
                           check=True, capture_output=True, text=True).stdout.splitlines()
    fields = [line.split(",") for line in lines if not line.startswith("#")]
    scale = next(line for line in lines if line.startswith("#tb")).split(":")[1].split("/")
    return [f"{int(each[2]) * int(scale[0]) / int(scale[1]):.3f} {each[5].strip()}" for each in fields]


@with_ffmpeg
@pytest.mark.parametrize("how", [
    {}, {"size": "1920x1080", "seconds": 1}, {"size": "1080x1920", "seconds": 1}, {"rate": "30000/1001"}, {"sound": False},
    {"colour": ()}, {"x265": "keyint=60:bframes=4:b-pyramid=1"}, {"x265": "keyint=30:bframes=0:scaling-list=default"},
    {"x265": "keyint=30:ref=4:sar=1:sao=0:amp=1"}, {"more": ("-movflags", "+faststart")}, {"more": ("-f", "mov")},
    {"more": ("-movflags", "+negative_cts_offsets")},
], ids=str)
def test_what_a_player_plays_is_passed_on_picture_for_picture_and_nothing_with_it(tmp_path, how):
    source = film(tmp_path / "phone.mp4", *(how := dict(how)).pop("more", ()), **how)
    seconds = how.get("seconds", 2)
    clip, data = made(Shelf(source.read_bytes()), seconds)
    assert (clip.size, clip.sha256) == (len(data), hashlib.sha256(data).hexdigest())
    (to := tmp_path / "clip.mp4").write_bytes(data)
    told = probe(to, "-show_format", "-show_streams")
    [stream] = told["streams"]
    assert (stream["codec_name"], stream["codec_tag_string"], stream.get("color_space", "bt709")) == ("hevc", "hvc1", "bt709")
    assert (stream["width"], stream["height"]) == (clip.width, clip.height) == tuple(map(int, how.get("size", "640x360").split("x")))
    assert abs(float(stream["duration"]) - clip.duration) < .001 and abs(clip.duration - seconds) < .05
    assert any(place in source.read_bytes() for place in PLACE) and not any(place in data for place in PLACE)
    assert "creation_time" not in json.dumps(told)
    assert pictures(to) == pictures(source)


@with_ffmpeg
@pytest.mark.parametrize("how, why", [
    ({"coder": "libx264"}, "not plain HEVC"), ({"pixels": "yuv420p10le"}, "codec_profile"), ({"pixels": "yuv444p"}, "codec_profile"),
    ({"size": "1920x1090", "seconds": .5}, "size"), ({"rate": "60"}, "frame_rate"), ({"x265": "keyint=300", "seconds": 5}, "keyframe_gap"),
    ({"colour": ("-color_primaries", "bt2020", "-color_trc", "arib-std-b67", "-colorspace", "bt2020nc")}, "colour"),
    ({"x265": "keyint=30:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc", "colour": ()}, "colour"),
    ({"colour": (*BT709[:-1], "pc")}, "colour_range"), ({"more": ("-vf", "setsar=16/11")}, "pixel_shape"),
    ({"more": ("-movflags", "+frag_keyframe+empty_moov")}, "in pieces"), ({"more": ("-tag:v", "hev1")}, "not plain HEVC"),
    ({"more": ("-f", "matroska")}, "box"),
], ids=str)
def test_what_a_player_does_not_play_is_told_from_a_small_part_of_the_file(tmp_path, caplog, how, why):
    caplog.set_level("INFO")
    source = film(tmp_path / "phone.mp4", *(how := dict(how)).pop("more", ()), **how)
    library = Shelf(source.read_bytes() + bytes(1 << 20))
    with pytest.raises(NotDone) as no:
        made(library, how.get("seconds", 2))
    assert no.value.reason == "unreadable" and library.closed == 1
    assert library.sent <= 4 * LOOK_BYTES
    assert caplog.messages[-1] == f"media work: a video to be converted: {why}"


def test_the_clean_file_holds_the_same_pictures_and_neither_sound_nor_place():
    """The same as with ffmpeg above, for where there is none: the pictures' bytes, by both files' own tables."""
    source = PLAIN.read_bytes()
    clip, data = made(Shelf(source))
    def held(file: bytes) -> tuple[object, bytes]:
        found = recorded(file[file.index(b"moov") + 4:], len(file))
        return found.facts, b"".join(file[start:stop] for start, stop in found.parts())
    assert held(data) == held(source) and (clip.width, clip.height, clip.duration) == (160, 120, 2)
    assert any(place in source for place in PLACE) and not any(place in data for place in PLACE) and b"mp4a" not in data


@with_ffmpeg
def test_one_held_on_its_side_or_cut_is_left_for_a_conversion(tmp_path):
    source = film(tmp_path / "phone.mp4")
    for name, how in {"turned": ("-display_rotation", "90", "-i", source, "-c", "copy"),
                      "cut": ("-ss", "0.5", "-i", source, "-c", "copy")}.items():
        subprocess.run(["ffmpeg", "-v", "error", *how, to := tmp_path / f"{name}.mp4"], check=True)
        with pytest.raises(NotDone):
            made(Shelf(to.read_bytes()), 2 if name == "turned" else 1.5)


def test_a_made_clip_is_answered_again_without_the_library_and_a_lost_one_is_gone():
    library = Shelf(PLAIN.read_bytes())

    async def check():
        maker, wanted = AsRecorded(library), ClipWanted(video=video())
        clip = await maker.clip(wanted)
        asked = library.asked
        assert await maker.clip(wanted) == clip and library.asked == asked
        library.error = MediaError("upstream_unavailable")
        with pytest.raises(NotDone) as no:                     # nothing is sent of a file that will not come
            await anext(maker.file(clip.sha256))
        assert no.value.reason == "library-away"
        with pytest.raises(NotDone) as no:
            await anext(AsRecorded(library).file(clip.sha256))
        assert no.value.reason == "gone"
    asyncio.run(check())


def test_a_damaged_file_is_refused_whatever_is_wrong_with_it():
    """Mutation probe: let another error than NotPlain out of `recorded`."""
    data = PLAIN.read_bytes()
    at = data.index(b"moov") + 4
    tables, chance = data[at:], random.Random(71)
    assert recorded(tables, len(data)).facts.fps == 30
    for _ in range(3000):
        broken = bytearray(tables)
        for _ in range(chance.randint(1, 4)):
            where = chance.randrange(len(broken))
            broken[where:where + 4] = struct.pack(">I", chance.choice((0, 1, 0xff, 1 << 20, 0xffffffff, chance.getrandbits(32))))
        try:
            found = recorded(bytes(broken[:chance.choice((len(broken), where))]), len(data))
        except NotPlain:
            continue
        assert all(0 <= start < stop <= len(data) for start, stop in found.parts())


def test_a_video_of_no_size_is_left_for_a_conversion(monkeypatch):
    """Mutation probe: let it through to the clip, which refuses it with another error."""
    plain = media.work.mp4.stream_of
    monkeypatch.setattr(media.work.mp4, "stream_of", lambda unit: plain(unit)._replace(width=0, height=0))
    with pytest.raises(NotDone) as no:
        made(Shelf(PLAIN.read_bytes().replace(struct.pack(">HH", 160, 120), bytes(4))))
    assert no.value.reason == "unreadable"


def tables() -> tuple[bytes, int]:
    data = PLAIN.read_bytes()
    return data[data.index(b"moov") + 4:], len(data)


def test_the_shape_of_the_pixels_is_also_told_by_the_size_a_track_is_shown_at():
    held, whole = tables()
    shown = struct.pack(">II", 160 << 16, 120 << 16)
    assert shown in held
    held = held.replace(b"pasp", b"btrt").replace(shown, struct.pack(">II", 120 << 16, 120 << 16))
    assert recorded(held, whole).facts.sar == pytest.approx(.75)


def test_a_file_full_of_boxes_or_with_a_picture_out_of_time_is_refused():
    held, whole = tables()
    with pytest.raises(NotPlain, match="long"):
        recorded(held + b"\0\0\0\x08free" * 1000, whole)
    at = held.index(b"ctts") + 12
    with pytest.raises(NotPlain, match="out of time"):
        recorded(held[:at + 4] + struct.pack(">I", 1 << 30) + held[at + 8:], whole)


@pytest.mark.parametrize("waits, taken", [(100, True), (400, False)])
def test_a_picture_that_begins_just_after_the_sound_is_no_cut(waits, taken):
    """Milliseconds."""
    held, whole = tables()
    at = held.index(b"edts") - 4
    size = int.from_bytes(held[at:at + 4])
    [length, start, pace] = struct.unpack_from(">IiI", held, at + 24)
    edits = struct.pack(">I4sI4sIIIiIIiI", 48, b"edts", 40, b"elst", 0, 2, waits, -1, 1 << 16, length, start, pace)
    held = held[:at] + edits + held[at + size:]
    grown = len(edits) - size
    track = held.rindex(b"trak", 0, at) - 4
    held = held[:track] + struct.pack(">I", int.from_bytes(held[track:track + 4]) + grown) + held[track + 4:]
    if taken:
        assert recorded(held, whole).facts.duration == 2
    else:
        with pytest.raises(NotPlain, match="cut"):
            recorded(held, whole)


@pytest.mark.parametrize("error", [MediaError("asset_missing"), MediaError("asset_unavailable")])
def test_a_clip_whose_video_left_the_library_is_gone_and_is_not_remembered(error):
    library = Shelf(PLAIN.read_bytes())

    async def check():
        maker, wanted = AsRecorded(library), ClipWanted(video=video())
        clip = await maker.clip(wanted)
        library.error = error
        for asked in (anext(maker.file(clip.sha256)), maker.clip(wanted)):
            with pytest.raises(NotDone) as no:
                await asked
            assert no.value.reason == "gone"
    asyncio.run(check())


def test_a_library_that_gave_no_ranges_for_a_while_is_asked_again():
    library = Shelf(PLAIN.read_bytes())

    async def check():
        maker, wanted, part = AsRecorded(library), ClipWanted(video=video()), library.original_part

        async def no_ranges(*_):
            raise MediaError("range_refused", "incompatible")
        library.original_part = no_ranges
        with pytest.raises(NotDone):
            await maker.clip(wanted)
        library.original_part = part
        assert await maker.clip(wanted)
    asyncio.run(check())


@pytest.mark.parametrize("error, reason", [(MediaError("asset_changed", "incompatible"), "gone"), (MediaError("upstream_timeout"), "library-away"),
                                           (MediaError("asset_permission", "permission"), "library-away"), (MediaError("upstream_unavailable"), "library-away")])
def test_what_stands_in_the_way_is_told_in_the_works_own_words(error, reason):
    library = Shelf(b"")
    library.error = error
    with pytest.raises(NotDone) as no:
        made(library)
    assert no.value.reason == reason


def test_an_edited_video_or_no_library_makes_no_clip():
    with pytest.raises(NotDone) as no:
        made(Shelf(b""), revision="a" * 40 + "-" + "b" * 16)
    assert no.value.reason == "unreadable"
    with pytest.raises(NotDone) as no:
        made(lambda: None)
    assert no.value.reason == "library-away"


def test_a_box_ends_where_what_holds_it_does():
    assert box_at(b"\0\0\0\x0cfree" + bytes(8), 100, 200) == (b"free", 108, 112)
    assert box_at(b"\0\0\0\0mdat" + bytes(8), 100, 200) == (b"mdat", 108, 200)
    assert box_at(b"\0\0\0\x01mdat" + struct.pack(">Q", 1 << 33), 0, 1 << 34) == (b"mdat", 16, 1 << 33)
    for head in (b"\0\0\0\x07free" + bytes(8), b"\0\0\1\0free" + bytes(8), b"\0\0"):
        with pytest.raises(NotPlain):
            box_at(head, 100, 200)


# The library's ranges -------------------------------------------------------------------------------------------------

def client(answer) -> ImmichClient:
    return ImmichClient.for_connection(ConnectionSecret(connection_ref="main", base_url="http://immich.test/api", api_key=SecretStr("synthetic-key")),
                                       transport=httpx.MockTransport(answer))


def test_a_range_of_an_original_is_asked_for_and_taken():
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == f"/api/assets/{ASSET}/original" and request.headers["x-api-key"] == "synthetic-key"
        start, stop = map(int, request.headers["range"].removeprefix("bytes=").split("-"))
        data = bytes(range(100))[start:stop + 1]
        return httpx.Response(206, content=data, headers={"content-range": f"bytes {start}-{start + len(data) - 1}/100"})

    async def check():
        library = client(answer)
        assert await library.original_part(video(), 90, 50) == (bytes(range(90, 100)), 100)
        assert b"".join([part async for part in library.original_bytes(video(), 10, 20)]) == bytes(range(10, 20))
        with pytest.raises(MediaError, match="asset_integrity"):
            assert [part async for part in library.original_bytes(video(), 90, 120)]
    asyncio.run(check())


@pytest.mark.parametrize("answer, code", [
    (httpx.Response(200, content=b"the whole file"), "range_refused"), (httpx.Response(416), "range_refused"),
    (httpx.Response(206, content=b"abc", headers={"content-range": "bytes 5-7/100"}), "range_refused"),
    (httpx.Response(404), "asset_missing"), (httpx.Response(403), "asset_permission"), (httpx.Response(503), "upstream_unavailable")])
def test_an_answer_that_is_no_range_is_refused(answer, code):
    with pytest.raises(MediaError, match=code):
        asyncio.run(client(lambda _: answer).original_part(video(), 0, 10))
