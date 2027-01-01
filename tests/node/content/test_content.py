"""Content on the Pi (decision 0063): the photos of its own show found, kept, replaced and stated, with Immich
there, away or refusing, through the real Immich client."""
from __future__ import annotations

import asyncio
import contextlib
import random
import subprocess
import sys

import httpx
import pytest
from PIL import Image
from support.home_immich import PORTRAIT, HomeImmich, face, frame, photos, query, ref, setup

from appliance.content.content import Content
from appliance.content.files import ContentFiles
from appliance.content.picture import own_picture
from appliance.content.queues import QUEUE_PHOTOS
from appliance.content.server import serve
from central.photo_library.own_show import encode_own_setup, setup_digest
from contracts.own_show import ContentStatus, OwnShows
from contracts.time import ManualClock
from media.models import MediaError


class Pi:
    """Content and what it stated last."""

    def __init__(self, directory, immich: HomeImmich) -> None:
        self.directory, self.immich = directory, immich
        self.states: list[tuple[OwnShows | None, ContentStatus]] = []
        self.content = Content(ContentFiles(directory), immich.open, lambda *state: self.states.append(state),
                               clock=ManualClock(1_800_000_000))

    @property
    def shows(self) -> OwnShows | None:
        return self.states[-1][0]

    @property
    def status(self) -> ContentStatus:
        return self.states[-1][1]

    def ids(self, output: str = "hdmi1") -> list[str]:
        queues = {queue.output_id: queue for queue in self.shows.queues}
        return [photo.variant.asset_id for photo in queues[output].photos] if output in queues else []

    async def until(self, true) -> None:
        async with asyncio.timeout(10):
            while not (self.states and true()):
                await asyncio.sleep(.005)

    @contextlib.asynccontextmanager
    async def running(self):
        task = asyncio.create_task(self.content.run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("appliance.content.content.AGAIN", (.02,))


def ids_of(immich: HomeImmich, content: Content) -> dict[str, str]:
    """Asset id to upstream id of what is held."""
    return {held.photo.variant.asset_id: held.upstream_id for held in content._queues.held()}


def test_it_fills_the_queue_and_states_it_without_the_key(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    raw = encode_own_setup(setup(key="the-secret-key"))

    async def check():
        async with pi.running():
            pi.content.take(raw)
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
    asyncio.run(check())
    assert pi.status == ContentStatus(setup=setup_digest(raw), state="holding", photos=QUEUE_PHOTOS)
    assert pi.immich.opened == ["the-secret-key"]
    assert "the-secret-key" not in repr(pi.states) + repr(setup(key="the-secret-key"))
    assert (tmp_path / "setup").stat().st_mode & 0o077 == 0


def test_a_photo_shown_is_replaced_one_for_one_and_the_one_up_is_not(tmp_path):
    """Mutation probes: leave `up` out of `_may_go`; append in `taken` instead of replacing."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            first = pi.ids()
            pi.content.presents({"hdmi1": first[0]})
            await asyncio.sleep(.05)
            assert pi.ids() == first
            pi.content.presents({"hdmi1": first[1]})
            await pi.until(lambda: pi.ids() != first)
            assert pi.ids()[1:] == first[1:] and pi.ids()[0] not in first
    asyncio.run(check())


def test_with_immich_away_it_goes_round_what_it_holds_and_comes_back_by_itself(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            pi.immich.away, first = True, pi.ids()
            for each in first:
                pi.content.presents({"hdmi1": each})
            await pi.until(lambda: pi.status.state == "unreachable")
            assert pi.ids() == first and pi.status.photos == QUEUE_PHOTOS
            pi.immich.away = False
            await pi.until(lambda: pi.status.state == "holding" and not set(pi.ids()[:-1]) & set(first))
    asyncio.run(check())


def test_started_again_it_states_the_same_with_no_immich(tmp_path):
    """Its files are what it states from. Mutation probe: state before `keep_queues`."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def fill():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
    asyncio.run(fill())
    again = Pi(tmp_path, HomeImmich())
    again.immich.away = True

    async def start():
        async with again.running():
            await again.until(lambda: True)
            assert again.states[0][0] == pi.shows
            assert again.states[0][1].setup == pi.status.setup
            await again.until(lambda: again.status.photos == QUEUE_PHOTOS)
    asyncio.run(start())
    assert not again.immich.opened, "nothing is wanted, so Immich is not asked"


def test_a_new_source_replaces_the_old_ones_photos_as_it_brings_its_own(tmp_path):
    """The Frame is never left without in between."""
    immich = HomeImmich([*photos(*range(1, 30)), *photos(*range(30, 60), fileCreatedAt="2020-01-01T00:00:00.000Z")])
    pi = Pi(tmp_path, immich)
    old = query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1_500_000_000, "end": 1_600_000_000})

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            asked = len(pi.states)
            pi.content.take(encode_own_setup(setup(source=old)))
            await pi.until(lambda: all(int(each[-12:], 16) >= 30 for each in ids_of(immich, pi.content).values()))
            assert all(len(state[0].queues[0].photos) == QUEUE_PHOTOS for state in pi.states[asked:])
    asyncio.run(check())


def test_a_source_with_nothing_for_the_frame_says_so_and_leaves_it_to_nothing(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 30))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            pi.content.take(encode_own_setup(setup(frame(size=PORTRAIT))))
            await pi.until(lambda: pi.status.state == "none-found")
            assert pi.ids() == []
    asyncio.run(check())


def test_a_photo_never_to_be_shown_leaves_at_once(tmp_path):
    immich = HomeImmich(photos(*range(1, 60)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            immich.away, first = True, pi.ids()
            banned = ids_of(immich, pi.content)[first[3]]
            pi.content.take(encode_own_setup(setup(never=(banned,))))
            assert pi.ids() == [*first[:3], *first[4:]]
            immich.away = False
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            assert banned not in ids_of(immich, pi.content).values()
    asyncio.run(check())


def test_a_key_immich_refuses_is_said(tmp_path):
    pi = Pi(tmp_path, HomeImmich())
    pi.immich.refuses = True

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: pi.status.state == "refused")
    asyncio.run(check())


def test_the_show_taken_away_leaves_no_photo_and_no_key(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            pi.content.take(encode_own_setup(None))
            assert (pi.shows, pi.status) == (None, ContentStatus())
    asyncio.run(check())
    assert (tmp_path / "setup").read_bytes() == b"null" and not list((tmp_path / "photos").iterdir())


def test_a_setup_it_cannot_read_changes_nothing_and_its_text_is_not_said(tmp_path):
    pi = Pi(tmp_path, HomeImmich())
    held = pi.content.take(encode_own_setup(setup())).setup
    with pytest.raises(ValueError) as refused:
        pi.content.take(b'{"api_key": "the-secret-key"}')
    assert pi.content.status.setup == held
    assert "the-secret-key" not in str(refused.value) and refused.value.__cause__ is None


# What is left out -----------------------------------------------------------------------------------------


def kept(tmp_path, immich: HomeImmich, given) -> set[str]:
    """The upstream ids a filled queue holds."""
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(given))
            await pi.until(lambda: pi.content._failures > 0 or len(pi.ids()) == QUEUE_PHOTOS)
    asyncio.run(check())
    return set(ids_of(immich, pi.content).values())


def test_the_sources_rules_and_the_fit_rule_leave_photos_out(tmp_path):
    """One photo for each rule. Mutation probe: take any one away in appliance/content/finding.py."""
    album, partner = ref(900), ref(901)
    rows = photos(1, 2, 3, 4, 5, 6, 7, 8, 9)
    rows[1]["stack"] = {"id": ref(800), "primaryAssetId": ref(700), "assetCount": 2}
    rows[2]["ownerId"] = partner
    rows[4].update(width=2160, height=3840)
    rows[5]["originalFileName"] = "screenshot-1.jpg"
    rows[6].update(type="VIDEO", duration=5000)
    rows[7]["width"] = None
    rows[8].update(width=3240, height=2160)
    immich = HomeImmich(rows)
    immich.kept_out[album] = {ref(4)}
    immich.faces[ref(9)] = [{**face(.1, .3), "boundingBoxY1": 0, "boundingBoxY2": 150},
                            {**face(.1, .3), "boundingBoxY1": 410, "boundingBoxY2": 560}]
    given = setup(source=query(exclude={"albums": (album,), "screenshots": True}))
    given = given.model_copy(update={"library": given.library.model_copy(update={"bound_user": rows[0]["ownerId"]})})
    assert kept(tmp_path, immich, given) == {ref(1)}


def test_a_face_is_kept_in_the_picture(tmp_path):
    [row] = photos(1, width=2560, height=1080)
    immich = HomeImmich([row])
    immich.faces[ref(1)] = [face(.02, .12)]
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: pi.ids())
            [photo] = pi.shows.queues[0].photos
            assert photo.crop.offset < .1
    asyncio.run(check())


def test_a_photo_is_in_one_frames_queue(tmp_path):
    immich = HomeImmich(photos(*range(1, 16)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.status.photos == 15)
            assert pi.ids("hdmi1") and pi.ids("hdmi2")
    asyncio.run(check())


def test_a_small_source_is_shared_and_a_frame_that_comes_later_is_lent_one(tmp_path):
    """No Frame stays black while another holds several. Mutation probes: fill one Frame after another; lend
    nothing in `not_wanted`."""
    immich = HomeImmich(photos(*range(1, 6)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.status.photos == 5)
            assert pi.ids("hdmi1") and pi.ids("hdmi2")
            pi.content.take(encode_own_setup(setup(frame("hdmi1"))))
            await pi.until(lambda: len(pi.ids("hdmi1")) == 5)
            pi.content.presents({"hdmi1": (up := pi.ids("hdmi1")[0])})
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.ids("hdmi2"))
            await asyncio.sleep(.1)
            assert len(pi.ids("hdmi1")) == 4 and up in pi.ids("hdmi1")
    asyncio.run(check())


def test_a_smaller_source_leaves_none_of_the_old_ones_photos(tmp_path):
    """Mutation probe: settle only a Frame nothing suits."""
    immich = HomeImmich([*photos(*range(1, 30)), *photos(30, 31, fileCreatedAt="2020-01-01T00:00:00.000Z")])
    pi = Pi(tmp_path, immich)
    old = query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1_500_000_000, "end": 1_600_000_000})

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            pi.content.take(encode_own_setup(setup(source=old)))
            await pi.until(lambda: set(ids_of(immich, pi.content).values()) == {ref(30), ref(31)})
    asyncio.run(check())


def test_a_changed_fit_rule_judges_the_photos_it_holds_again_in_their_place(tmp_path):
    """The same few photos, and never fewer in between. Mutation probe: leave every held one out of the ask."""
    immich = HomeImmich(photos(*range(1, 9)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == 8)
            first, asked = pi.ids(), len(pi.states)
            before = {held.choice for held in pi.content._queues.held()}
            pi.content.take(encode_own_setup(setup(crop_limit=.3)))
            await pi.until(lambda: not before & {held.choice for held in pi.content._queues.held()})
            await asyncio.sleep(.1)
            assert pi.ids() == first
            assert all(len(shows.queues[0].photos) == 8 for shows, _ in pi.states[asked:])
    asyncio.run(check())


def test_a_setup_overtaken_while_immich_answers_takes_nothing_away(tmp_path):
    """Mutation probe: settle without asking whether the setup is still the one looked for."""
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 30))))
    given = encode_own_setup(setup())

    async def check():
        async with pi.running():
            pi.content.take(given)
            await pi.until(lambda: len(pi.ids()) == QUEUE_PHOTOS)
            first, answers = pi.ids(), immich.handle

            def overtaken(request):
                if request.url.path == "/api/search/random":
                    pi.content.take(given)
                return answers(request)

            immich.handle = overtaken
            asked = len(pi.states)
            pi.content.take(encode_own_setup(setup(frame(size=PORTRAIT))))
            await pi.until(lambda: len(immich.asks) > 1 and pi.status.setup == setup_digest(given))
            await asyncio.sleep(.1)
            assert all(len(shows.queues[0].photos) == QUEUE_PHOTOS for shows, _ in pi.states[asked:])
            assert pi.ids() == first
    asyncio.run(check())


def test_a_large_preview_is_decoded_small_and_one_that_cannot_be_is_refused(tmp_path):
    """Its memory is small. Mutation probe: leave the `draft` out."""
    copy = tmp_path / "copy"
    Image.new("RGB", (3840, 2160)).save(copy, "JPEG")
    variant, _ = own_picture("asset", copy)
    assert (variant.width, variant.height) == (1920, 1080)
    Image.new("RGB", (3840, 2160)).save(copy, "WEBP")
    with pytest.raises(MediaError):
        own_picture("asset", copy)


def test_a_photo_is_measured_where_no_heic_decoder_is_registered(tmp_path):
    """As on a Pi, in a process of its own: preparation registers one here. Mutation probe: name every format."""
    Image.new("RGB", (16, 9)).save(tmp_path / "copy", "JPEG")
    said = subprocess.run([sys.executable, "-c", "import sys, pathlib\nfrom media.immich import LibraryLimits, _measure\n"
                           "print(_measure(pathlib.Path(sys.argv[1]), LibraryLimits()))", tmp_path / "copy"],
                          capture_output=True, text=True, check=False)
    assert said.stdout.strip() == "(16, 9)", said.stderr


def test_a_source_of_videos_alone_asks_for_nothing(tmp_path):
    immich = HomeImmich(photos(1, 2))
    assert kept(tmp_path, immich, setup(source=query(media_types=("video",)))) == set()
    assert immich.asks == []


# Served to the Player -------------------------------------------------------------------------------------


def test_the_player_is_served_a_listed_photo_and_nothing_else(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    port = random.randint(20000, 40000)

    async def check():
        async with pi.running(), await serve(pi.content.photo, port=port), httpx.AsyncClient(trust_env=False) as client:
            pi.content.take(encode_own_setup(setup()))
            await pi.until(pi.ids)
            [photo, *_] = pi.shows.queues[0].photos
            answer = await client.get(f"http://127.0.0.1:{port}{photo.variant.path}")
            assert (answer.status_code, len(answer.content)) == (200, photo.variant.size)
            for path in ("/", "/v1/media/../setup", photo.variant.path + "0"):
                assert (await client.get(f"http://127.0.0.1:{port}{path}")).status_code == 404
            assert (await client.post(f"http://127.0.0.1:{port}{photo.variant.path}")).status_code == 404
    asyncio.run(check())
