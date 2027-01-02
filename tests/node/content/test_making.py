"""How Content has a photo made (decision 0069): by the service it was given, else by this Pi, else from the
library's own smaller copy. What makes the picture itself is tested in tests/test_media_work.py."""
from __future__ import annotations

import asyncio
import hashlib
import io

import pytest
from PIL import Image
from pydantic import SecretStr
from support.home_immich import PORTRAIT, HomeImmich, Nobody, frame, photos, setup
from test_immich_library import library_asset

from appliance.content.content import Content
from appliance.content.files import ContentFiles
from appliance.content.making.making import CannotMake, Workshops, from_the_preview
from appliance.content.workshop import _library
from central.photo_library.own_show import (
    MediaService,
    OwnShowSetup,
    decode_own_setup,
    encode_own_setup,
)
from central.photo_library.rendition import FrameNeed
from contracts.time import ManualClock
from media.models import MediaError
from media.work.model import REASONS, NotDone, Picture

SERVICE = MediaService(url="http://media.test:8095", key=SecretStr("synthetic-media-service-key"))
NEED = FrameNeed(aspect=16 / 9, width=1920, height=1080)
PHOTO = library_asset(1, width=3840, height=2160)
THEIRS, OURS = Picture(b"made by the service", 1920, 1080), Picture(b"made here", 1920, 1080)


class Work:
    def __init__(self, answer: Picture | NotDone) -> None:
        self.answer, self.asked = answer, []

    async def picture(self, wanted) -> Picture:
        self.asked.append(wanted)
        if isinstance(self.answer, NotDone):
            raise self.answer
        return self.answer


def made(immich: HomeImmich, here: Work, there: Work | None = None):
    services = []

    def of(service: MediaService) -> Work:
        services.append(service)
        return there

    workshops = Workshops(here, of)
    answer = asyncio.run(workshops(immich.open(setup().library.secret()), PHOTO, NEED, None if there is None else SERVICE))
    assert services == ([] if there is None else [SERVICE])
    return answer


def test_a_service_is_asked_first_and_this_pi_only_when_it_says_no():
    immich, here, there = HomeImmich(photos(1)), Work(OURS), Work(THEIRS)
    variant, data = made(immich, here, there)
    assert data == THEIRS.jpeg and here.asked == [] and immich.requests == []
    assert (variant.sha256, variant.size) == (hashlib.sha256(data).hexdigest(), len(data))
    assert (variant.media_type, variant.width, variant.height) == ("image/jpeg", 1920, 1080)
    assert (there.asked[0].photo, there.asked[0].need) == (PHOTO, NEED)


@pytest.mark.parametrize("reason", REASONS)
def test_whatever_the_service_says_no_with_this_pi_makes_it(reason):
    assert made(HomeImmich(photos(1)), Work(OURS), Work(NotDone(reason)))[1] == OURS.jpeg
    assert made(HomeImmich(photos(1)), Work(OURS))[1] == OURS.jpeg


def test_a_service_that_does_not_answer_is_left_alone_for_a_while(monkeypatch):
    monkeypatch.setattr("appliance.content.making.making.SERVICE_SECONDS", .05)
    now = [0.]

    class Silent(Work):
        async def picture(self, wanted) -> Picture:
            self.asked.append(wanted)
            await asyncio.sleep(60)

    there, other = Silent(THEIRS), SERVICE.model_copy(update={"url": "http://another.test"})
    workshops = Workshops(Work(OURS), lambda _: there, time=lambda: now[0])

    async def go() -> None:
        for at, service, asked in ((0., SERVICE, 1), (59., SERVICE, 1), (59., other, 2), (200., SERVICE, 3)):
            now[0] = at
            assert (await workshops(HomeImmich(), PHOTO, NEED, service))[1] == OURS.jpeg
            assert len(there.asked) == asked

    asyncio.run(go())


def test_a_show_now_is_looked_for_at_once_though_a_picture_takes_long(tmp_path):
    asked, given_up = [], []

    async def make(copies, asset, need, service):
        asked.append(asset)
        if len(asked) == 1:
            try:
                await asyncio.sleep(60)
            finally:
                given_up.append(asset)
        return await from_the_preview(copies, asset, need, service)

    async def go() -> None:
        immich = HomeImmich(photos(1, 2, 3))
        content = Content(ContentFiles(tmp_path), immich.open, lambda *_: None, clock=ManualClock(1_800_000_000), clips=lambda service: Nobody(), make=make)
        running = asyncio.create_task(content.run())
        content.take(encode_own_setup(setup()))
        async with asyncio.timeout(10):
            while not asked:
                await asyncio.sleep(.005)
            content.take(encode_own_setup(setup(seconds=90)))
            while len(asked) < 2:
                await asyncio.sleep(.005)
        assert given_up == asked[:1] and not running.done()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    asyncio.run(go())


@pytest.mark.parametrize("reason", REASONS)
def test_what_neither_makes_is_shown_from_the_librarys_smaller_copy(reason):
    variant, data = made(HomeImmich(photos(1)), Work(NotDone(reason)), Work(NotDone(reason)))
    assert (variant.width, variant.height) == (160, 90)
    assert Image.open(io.BytesIO(data)).size == (160, 90)


def test_with_the_library_away_it_waits_and_a_photo_that_is_gone_is_said():
    immich = HomeImmich(photos(1))
    immich.away = True
    with pytest.raises(MediaError):
        made(immich, Work(NotDone("library-away")))

    class Changed:
        async def fetch_rendition(self, *_, **__):
            raise MediaError("asset_changed")

    with pytest.raises(CannotMake) as cannot:
        asyncio.run(Workshops(Work(NotDone("gone")), lambda _: None)(Changed(), PHOTO, NEED, None))
    assert cannot.value.why == "gone"


def test_content_asks_for_its_frames_pixels_of_the_service_in_its_setup(tmp_path):
    asked = []

    async def make(copies, asset, need, service):
        asked.append((need, service))
        return await from_the_preview(copies, asset, need, service)

    async def go() -> None:
        immich = HomeImmich([*photos(1, 2), *photos(3, 4, width=2160, height=3840)])
        content = Content(ContentFiles(tmp_path), immich.open, lambda *_: None, clock=ManualClock(1_800_000_000), clips=lambda service: Nobody(), make=make)
        running = asyncio.create_task(content.run())
        content.take(encode_own_setup(setup(frame(), frame("hdmi2", PORTRAIT), media=SERVICE)))
        async with asyncio.timeout(10):
            while len(asked) < 4:
                await asyncio.sleep(.005)
        running.cancel()

    asyncio.run(go())
    assert {service for _, service in asked} == {SERVICE}
    assert {(need.width, need.height) for need, _ in asked} == {(1920, 1080), (1080, 1920)}


# --- the setup ----------------------------------------------------------------------------------

def test_a_setup_without_a_service_reads_as_it_did_before_there_was_one():
    given = encode_own_setup(setup())
    assert b"media" not in given.replace(b"media_type", b"") and decode_own_setup(given) == setup()
    with_one = setup(media=SERVICE)
    assert decode_own_setup(encode_own_setup(with_one)) == with_one
    assert "synthetic-media-service-key" not in repr(with_one)


@pytest.mark.parametrize("url", ["ftp://media.test", "media.test:8095", "http://", "http://a b"])
def test_a_services_address_is_an_http_one(url):
    with pytest.raises(ValueError):
        OwnShowSetup.model_validate({**setup().model_dump(), "media": {"url": url, "key": "k" * 16}})


def test_this_pis_media_work_reads_the_library_with_the_setup_content_keeps(tmp_path):
    files = ContentFiles(tmp_path)
    assert _library(files) is None
    files.keep_setup(encode_own_setup(setup()))
    assert _library(files) is not None
