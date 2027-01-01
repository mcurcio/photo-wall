"""Videos in a Node's queue (decision 0069): picked and asked for, made into clips elsewhere while the photos go on, and
played whole."""
from __future__ import annotations

import asyncio
import hashlib
import random

import httpx
import pytest
from node.content.test_content import Pi
from node.content.test_content_and_player import House
from pydantic import SecretStr
from support.home_immich import HomeImmich, photos, query, ref, setup
from test_executor_node_queue import Alone

from appliance.content.server import serve
from appliance.content.shelf import CLIPS_TOLD, whole_turn
from central.photo_library.own_show import MediaService, encode_own_setup
from contracts.node_queue import Add, NewItem, Place, Remove
from media.work.clip import Clip
from media.work.model import NotDone

assert Alone                                                     # House stands on it
SERVICE = MediaService(url="http://media.test:8095", key=SecretStr("synthetic-media-service-key"))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("appliance.content.content.AGAIN", (.02,))
    monkeypatch.setattr("appliance.content.making.clips.AGAIN", (.02,))


def videos(*numbers: int, **changes) -> list[dict]:
    return photos(*numbers, kind="VIDEO", originalMimeType="video/mp4", duration=10_000, **changes)


class Studio:
    """A media service: it makes a clip once `opened`, or says what `refuses` says of a video."""

    def __init__(self, *, opened: bool = True) -> None:
        self.opened, self.asked, self.given_up = asyncio.Event(), [], []
        self.refuses: dict[str, str] = {}
        self.kept: dict[str, bytes] = {}
        if opened:
            self.opened.set()

    def __call__(self, service: MediaService):
        assert service == SERVICE
        return self

    async def clip(self, wanted) -> Clip:
        show = wanted.video.upstream_id
        self.asked.append(show)
        try:
            await self.opened.wait()
        except asyncio.CancelledError:
            self.given_up.append(show)
            raise
        if show in self.refuses:
            raise NotDone(self.refuses[show])
        data = f"clip of {show}, made {self.asked.count(show)}".encode()
        sha256 = hashlib.sha256(data).hexdigest()
        self.kept[sha256] = data
        return Clip(sha256=sha256, size=len(data), width=1920, height=1080, duration=wanted.video.duration)

    async def file(self, sha256: str):
        if sha256 not in self.kept:
            raise NotDone("gone")
        yield self.kept[sha256][:5]
        yield self.kept[sha256][5:]


def given(**changes) -> bytes:
    return encode_own_setup(setup(**{"media": SERVICE, "seconds": 20, "lead": 1, **changes}))


def is_video(item) -> bool:
    return item.plays is not None


def test_photos_go_on_while_clips_are_made_and_a_clip_joins_when_it_is_ready(tmp_path):
    studio = Studio(opened=False)
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 40)), *videos(*range(50, 90))]), studio)

    async def check():
        async with pi.running():
            pi.content.take(given())
            await pi.until(lambda: pi.status.state == "holding" and len(pi.ids()) >= 8)
            waiting = [item for item in pi.view().items if is_video(item)]
            assert [item.ready for item in waiting] == ["working"] * 2, "no more than two wait for a clip"
            for _ in range(6):                                   # turns go by, and neither is dropped
                item = pi.queue().items[0]
                assert item.variant.duration is None
                pi.plays(item.id)
                await asyncio.sleep(.03)
            assert {item.id for item in waiting} <= {item.id for item in pi.view().items}
            assert len(studio.asked) == 1 and not studio.given_up, "one at a time"
            studio.opened.set()
            await pi.until(lambda: {item.id for item in waiting[:1]} & set(pi.ids()))
            [clip] = [item for item in pi.queue().items if item.id == waiting[0].id]
            assert (clip.seconds, clip.variant.media_type) == (10, "video/mp4"), "as long as it plays"
    asyncio.run(check())


def test_without_a_media_service_it_picks_photos_alone(tmp_path):
    studio = Studio()
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 20)), *videos(*range(50, 90))]), studio)

    async def check():
        async with pi.running():
            pi.content.take(given(media=None))
            await pi.until(lambda: len(pi.ids()) >= 8)
            assert not any(map(is_video, pi.view().items)) and studio.asked == []
    asyncio.run(check())


def test_a_source_of_videos_alone_fills_the_queue_with_clips_and_tells_the_player_of_two(tmp_path):
    pi = Pi(tmp_path, HomeImmich(videos(*range(50, 90))), Studio())

    async def check():
        async with pi.running():
            pi.content.take(given(source=query(media_types=("video",))))
            await pi.until(lambda: sum(item.ready == "yes" for item in pi.view().items) >= 8)
            assert len(pi.queue().items) == CLIPS_TOLD
            assert pi.status.state == "holding"
    asyncio.run(check())


def test_a_source_of_videos_alone_asks_immich_no_more_while_their_clips_are_made(tmp_path):
    immich = HomeImmich(videos(*range(50, 90)))
    pi = Pi(tmp_path, immich, Studio(opened=False))

    async def check():
        async with pi.running():
            pi.content.take(given(source=query(media_types=("video",))))
            await pi.until(lambda: len(pi.view().items) == 2)
            await asyncio.sleep(.1)
            asks = len(immich.asks)
            await asyncio.sleep(.2)
            assert len(immich.asks) == asks and pi.status.state == "looking"
    asyncio.run(check())


@pytest.mark.parametrize("reason", ["gone", "unreadable"])
def test_a_video_nobody_can_make_a_clip_of_says_so_if_asked_for_and_is_picked_no_more(tmp_path, reason):
    studio = Studio()
    studio.refuses = {ref(number): reason for number in range(50, 60)}
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 20)), *videos(*range(50, 60))]), studio)

    async def check():
        async with pi.running():
            pi.content.take(given())
            await pi.until(lambda: len(pi.ids()) >= 8)
            pi.edit(Add(items=(NewItem(show=ref(50)),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "cannot")
            assert pi.view().items[0].why == reason
            for _ in range(12):
                pi.plays(pi.queue().items[0].id)
                await asyncio.sleep(.02)
            assert len(studio.asked) == len(set(studio.asked)), "each is tried once"
            assert not any(is_video(item) for item in pi.view().items[1:] if item.added_by is None and item.ready != "working")
    asyncio.run(check())


def test_a_service_that_is_away_is_asked_again_and_nothing_waits_for_it(tmp_path):
    studio = Studio()
    studio.refuses = {ref(50): "lost"}
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 20)), *videos(50)]), studio)

    async def check():
        async with pi.running():
            pi.content.take(given())
            await pi.until(lambda: len(pi.ids()) >= 8 and studio.asked.count(ref(50)) >= 3)
            studio.refuses.clear()
            await pi.until(lambda: any(item.ready == "yes" for item in pi.view().items if is_video(item)))
    asyncio.run(check())


def test_taking_a_video_out_of_the_queue_gives_its_clip_up(tmp_path):
    studio = Studio(opened=False)
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 30)), *videos(50)]), studio)
    still = query(media_types=("photo",), exclude={"screenshots": False})

    async def check():
        async with pi.running():
            pi.content.take(given(source=still))
            await pi.until(lambda: len(pi.ids()) >= 8)
            added = pi.edit(Add(items=(NewItem(show=ref(50)),), to=Place(at="first"))).added
            await pi.until(lambda: studio.asked == [ref(50)])
            pi.edit(Remove(items=added))
            await pi.until(lambda: studio.given_up == [ref(50)])
    asyncio.run(check())


def test_a_clip_passes_through_to_the_player_and_one_the_service_lost_is_made_again(tmp_path):
    studio = Studio()
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 20)), *videos(50)]), studio)
    port = random.randint(20000, 40000)

    def clip():
        return next((item for item in (pi.queue().items if pi.queue() else ()) if item.variant.duration), None)

    async def check():
        async with pi.running(), await serve(pi.content.file, port=port), httpx.AsyncClient(trust_env=False) as client:
            pi.content.take(given())
            await pi.until(clip)
            path = clip().variant.path
            answer = await client.get(f"http://127.0.0.1:{port}{path}")
            assert (answer.content, answer.headers["content-type"]) == (studio.kept[clip().variant.sha256], "video/mp4")
            assert not [file for file in (tmp_path / "photos").iterdir() if file.name == clip().variant.sha256], "not kept here"
            item, studio.kept = clip().id, {}
            assert (await client.get(f"http://127.0.0.1:{port}{path}")).status_code == 404
            await pi.until(lambda: clip() is not None and clip().variant.path != path)
            assert clip().id == item, "the same item, in its place"
    asyncio.run(check())


def test_started_again_it_knows_its_clips_and_goes_on_waiting_for_the_rest(tmp_path):
    immich = HomeImmich([*photos(*range(1, 20)), *videos(50)])
    studio = Studio(opened=False)

    async def first():
        pi = Pi(tmp_path, immich, studio)
        async with pi.running():
            pi.content.take(given())
            await pi.until(lambda: len(pi.ids()) >= 8 and studio.asked)
        return [item.id for item in pi.view().items if is_video(item)]
    waited = asyncio.run(first())
    studio = Studio()

    async def then():
        pi = Pi(tmp_path, immich, studio)
        async with pi.running():
            await pi.until(lambda: [item.id for item in pi.view().items if is_video(item) and item.ready == "yes"] == waited)
        immich.away = True
        again = Pi(tmp_path, immich, Studio())
        assert [item.ready for item in again.view().items if is_video(item)] == ["yes"]
    asyncio.run(then())


def test_the_service_taken_away_leaves_what_was_asked_for_and_says_why(tmp_path):
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 30)), *videos(50, 51)]), Studio(opened=False))

    async def check():
        async with pi.running():
            pi.content.take(given())
            await pi.until(lambda: len(pi.ids()) >= 8)
            [asked] = pi.edit(Add(items=(NewItem(show=ref(50)),), to=Place(at="first"))).added
            await pi.until(lambda: pi.view().items[0].ready == "working" and is_video(pi.view().items[0]))
            pi.content.take(given(media=None))
            await pi.until(lambda: pi.view().items[0].ready == "cannot")
            assert (pi.view().items[0].id, pi.view().items[0].why) == (asked, "needs-a-media-service")
            assert not any(map(is_video, pi.view().items))
    asyncio.run(check())


@pytest.mark.parametrize("plays, stays", [(3, 6), (5, 5), (4.9, 9.8), (61.5, 61.5)])
def test_a_video_stays_once_through_or_as_often_as_the_shortest_turn_needs(plays, stays):
    assert whole_turn(plays) == pytest.approx(stays)


def test_the_frame_plays_a_video_whole_between_two_photos(tmp_path):
    """Its first picture comes with the fade that brings it, its last with the one that takes it away."""
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 30)), *videos(50)]), Studio())
    house = House(tmp_path, pi)
    still = query(media_types=("photo",), exclude={"screenshots": False})

    async def check():
        async with pi.running():
            pi.content.take(given(source=still))
            await pi.until(lambda: len(pi.ids()) >= 6)
            await house.go(3)
            pi.edit(Add(items=(NewItem(show=ref(50)),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "yes")
            layers = {}
            for _ in range(160):
                await house.go(.25)
                layers |= {a.layer.assignment_id: a.layer for a in house.executor._assignments.values()
                           if a.layer.variant is not None and a.layer.variant.duration is not None}
            [layer] = layers.values()
            assert layer.end - layer.start == pytest.approx(10) and layer.fade_in == 1
            assert layer.media_origin == layer.start and layer.ends_early == "hold_last"
            seen = await house.go(1)
            assert seen != [ref(50)], "and it goes on"
    asyncio.run(check())
