"""Content on the Pi (decisions 0063 and 0067): its queues filled, edited, skipped, covered by a Show now and
stated, with Immich there, away or refusing, through the real Immich client."""
from __future__ import annotations

import asyncio
import contextlib
import itertools
import random
import subprocess
import sys

import httpx
import pytest
from PIL import Image
from support.home_immich import PORTRAIT, HomeImmich, face, frame, photos, query, ref, setup

from appliance.content.content import Content
from appliance.content.files import ContentFiles
from appliance.content.making.picture import own_picture
from appliance.content.queue.model import TOPS_UP_BELOW
from appliance.content.server import serve
from central.photo_library.own_show import Scene, ShowNow, encode_own_setup, setup_digest
from contracts.models import PhotoCrop
from contracts.node_queue import (
    AHEAD,
    Add,
    Adjust,
    Asker,
    Clear,
    Done,
    EditQueue,
    Move,
    NewItem,
    NodeQueues,
    OnFrames,
    Place,
    Refused,
    Remove,
)
from contracts.own_show import ContentStatus
from contracts.photo_crop import CENTRED
from contracts.time import ManualClock
from media.models import MediaError

MATT = Asker(kind="person", name="matt")


class Pi:
    """Content, what it stated last, and a Player that shows what it is told to."""

    def __init__(self, directory, immich: HomeImmich) -> None:
        self.directory, self.immich = directory, immich
        self.states: list[tuple[NodeQueues | None, ContentStatus]] = []
        self.clock = ManualClock(1_800_000_000)
        self.content = Content(ContentFiles(directory), immich.open, lambda *state: self.states.append(state),
                               clock=self.clock)
        self.requests = 0

    @property
    def stated(self) -> NodeQueues | None:
        return self.states[-1][0]

    @property
    def status(self) -> ContentStatus:
        return self.states[-1][1]

    def queue(self, output: str = "hdmi1"):
        return next((queue for queue in self.stated.queues if queue.output_id == output), None) if self.stated else None

    def ids(self, output: str = "hdmi1") -> list[str]:
        """The items the Player is told, what is up first."""
        queue = self.queue(output)
        return [] if queue is None else [item.id for item in queue.listed()]

    def view(self, kind: str = "everyday", output: str = "hdmi1"):
        return next((queue for queue in self.content.queues().queues 
                     if queue.id.startswith(kind) and queue.frame_id == f"frame-{output}"), None)

    def shows(self, output: str = "hdmi1") -> list[str]:
        """The photos that wait there, by the library's ids."""
        return [item.show for item in self.view(output=output).items]

    def plays(self, item: str, output: str = "hdmi1") -> None:
        self.content.presents({output: item})

    def asked(self, **given) -> dict:
        self.requests += 1
        return {"request": f"r{self.requests}", "by": MATT, **given}

    def edit(self, *changes, queue: str = "everyday.frame-hdmi1", **given):
        return self.content.edit(EditQueue(**self.asked(queue=queue, changes=changes, **given)))

    def skip(self, *frames: str):
        return self.content.skip(OnFrames(**self.asked(frames=frames or ("frame-hdmi1",))))

    async def until(self, true) -> None:
        async with asyncio.timeout(10):
            while not (self.states and true()):
                await asyncio.sleep(.005)

    @contextlib.asynccontextmanager
    async def running(self):
        task = asyncio.create_task(self.content.run())
        try:
            yield task
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr("appliance.content.content.AGAIN", (.02,))


async def filled(pi: Pi, given=None) -> None:
    pi.content.take(encode_own_setup(given or setup()))
    await pi.until(lambda: pi.status.state == "holding" and len(pi.ids()) >= TOPS_UP_BELOW)


def test_it_fills_the_queue_and_states_it_without_the_key(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    raw = encode_own_setup(setup(key="the-secret-key"))

    async def check():
        async with pi.running():
            pi.content.take(raw)
            await pi.until(lambda: len(pi.ids()) == TOPS_UP_BELOW)
    asyncio.run(check())
    assert pi.status == ContentStatus(setup=setup_digest(raw), state="holding", photos=TOPS_UP_BELOW)
    assert pi.immich.opened == ["the-secret-key"]
    assert "the-secret-key" not in repr(pi.states) + repr(setup(key="the-secret-key"))
    assert not {show for show in pi.shows() if show in repr(pi.states)}, "nor an Immich id"
    assert (tmp_path / "setup").stat().st_mode & 0o077 == 0


def test_each_photo_that_starts_brings_a_new_one_at_the_end(tmp_path):
    """Mutation probe: leave `_look_again` out of `presents`."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first, seen = pi.ids(), set(pi.shows())
            for number in range(1, 4):
                pi.plays(first[number - 1])
                await pi.until(lambda: len(pi.ids()) == TOPS_UP_BELOW + 1)
                assert pi.ids()[:TOPS_UP_BELOW + 1 - number] == first[number - 1:]
                assert pi.shows()[-1] not in seen
                seen |= set(pi.shows())
    asyncio.run(check())


def test_with_immich_away_it_goes_round_what_it_holds_and_comes_back_by_itself(tmp_path):
    """Mutation probe: go round only what was picked for this choice, and the changed source below goes dark."""
    immich = HomeImmich(photos(*range(1, 200)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            await filled(pi)
            immich.away = True
            pi.content.take(encode_own_setup(setup(crop_limit=.3)))
            played = []
            for _ in range(40):
                queue = pi.queue()
                assert queue.items, "something always follows"
                played.append(queue.items[0].variant.asset_id)
                pi.plays(queue.items[0].id)
                await pi.until(lambda: pi.status.state == "unreachable" and len(pi.queue().items) >= 4)
            assert all(one != next_one for one, next_one in itertools.pairwise(played))
            assert len(set(played[-20:])) >= TOPS_UP_BELOW
            immich.away = False
            await pi.until(lambda: pi.status.state == "holding" and len(pi.ids()) > TOPS_UP_BELOW)
    asyncio.run(check())


def test_started_again_it_states_the_same_with_no_immich(tmp_path):
    """Its files are what it states from. Mutation probe: state before `keep_shelf`."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def fill():
        async with pi.running():
            await filled(pi)
    asyncio.run(fill())
    again = Pi(tmp_path, HomeImmich())
    again.immich.away = True

    async def start():
        async with again.running():
            await again.until(lambda: True)
            assert again.states[0] == pi.states[-1]
            await asyncio.sleep(.05)
    asyncio.run(start())
    assert not again.immich.opened, "nothing is wanted, so Immich is not asked"


def test_a_file_lost_is_made_again(tmp_path):
    immich = HomeImmich([*photos(*range(1, 60)), *photos(70, width=2160, height=3840)])
    pi = Pi(tmp_path, immich)

    async def fill():
        async with pi.running():
            await filled(pi)
            pi.edit(Add(items=(NewItem(show=ref(70)),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "yes")
    asyncio.run(fill())
    for name in (item.variant.sha256 for item in pi.queue().items[:2]):
        (tmp_path / "photos" / name).unlink()
    again = Pi(tmp_path, immich)
    assert [item.ready for item in again.view().items[:3]] == ["working", "working", "yes"]
    assert again.shows() == pi.shows()

    async def check():
        async with again.running():
            await again.until(lambda: again.content.queues() == pi.content.queues())
    asyncio.run(check())


def test_no_more_files_are_kept_than_what_is_up_what_comes_soon_and_the_last_few(tmp_path):
    """Its memory holds them all. Mutation probe: keep every item's file in `with_programme`."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first = pi.ids()
            pi.edit(Add(items=tuple(NewItem(show=ref(number)) for number in range(1, 30)), to=Place(at="first")))
            await pi.until(lambda: len(pi.ids()) == AHEAD and not set(pi.ids()) & set(first))
            assert len(list((tmp_path / "photos").iterdir())) == AHEAD
            pi.edit(Remove(items=tuple(item.id for item in pi.view().items[:29])))
            await pi.until(lambda: pi.ids() == first)
    asyncio.run(check())

def test_a_new_source_replaces_the_old_ones_photos_as_it_brings_its_own(tmp_path):
    """The Frame is never left without in between."""
    immich = HomeImmich([*photos(*range(1, 30)), *photos(*range(30, 60), fileCreatedAt="2020-01-01T00:00:00.000Z")])
    pi = Pi(tmp_path, immich)
    old = query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1_500_000_000, "end": 1_600_000_000})

    async def check():
        async with pi.running():
            await filled(pi)
            asked = len(pi.states)
            pi.content.take(encode_own_setup(setup(source=old)))
            await pi.until(lambda: all(int(each[-12:], 16) >= 30 for each in pi.shows()))
            assert all(len(state[0].queues[0].items) == TOPS_UP_BELOW for state in pi.states[asked:])
    asyncio.run(check())


def test_a_source_with_nothing_for_the_frame_says_so_and_leaves_it_to_nothing(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 30))))

    async def check():
        async with pi.running():
            await filled(pi)
            pi.content.take(encode_own_setup(setup(frame(size=PORTRAIT))))
            await pi.until(lambda: pi.status.state == "none-found")
            assert pi.ids() == []
    asyncio.run(check())


def test_a_photo_never_to_be_shown_leaves_at_once(tmp_path):
    immich = HomeImmich(photos(*range(1, 60)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            await filled(pi)
            immich.away, first, banned = True, pi.ids(), pi.shows()[3]
            pi.content.take(encode_own_setup(setup(never=(banned,))))
            assert pi.ids() == [*first[:3], *first[4:]]
            immich.away = False
            await pi.until(lambda: len(pi.ids()) == TOPS_UP_BELOW)
            assert banned not in pi.shows()
            refused = pi.edit(Add(items=(NewItem(show=banned),)))
            assert (refused.reason, refused.about) == ("never-show", banned)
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
            await filled(pi)
            pi.content.take(encode_own_setup(None))
            assert (pi.stated, pi.status) == (None, ContentStatus())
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
            await pi.until(lambda: pi.content._failures > 0 or len(pi.ids()) == TOPS_UP_BELOW)
    asyncio.run(check())
    return set(pi.shows())


def test_the_sources_rules_and_the_fit_rule_leave_photos_out(tmp_path):
    """One photo for each rule. Mutation probe: take any one away in appliance/content/choosing/finding.py."""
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
            photo = pi.queue().items[0]
            assert photo.crop.offset < .1
    asyncio.run(check())


def test_a_photo_is_picked_for_one_frame(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 16))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.status.photos == 15)
            assert pi.ids("hdmi1") and pi.ids("hdmi2")
            assert not set(pi.shows("hdmi1")) & set(pi.shows("hdmi2"))
    asyncio.run(check())


def test_a_small_source_is_shared_and_a_frame_that_comes_later_is_lent_one(tmp_path):
    """No Frame stays black while another holds several. Mutation probes: fill one Frame after another; lend
    nothing in `not_to_pick`."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 6))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.status.photos == 5)
            assert pi.ids("hdmi1") and pi.ids("hdmi2")
            pi.content.take(encode_own_setup(setup(frame("hdmi1"))))
            await pi.until(lambda: len(pi.ids("hdmi1")) == 5)
            pi.plays(up := pi.ids("hdmi1")[0])
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.ids("hdmi2"))
            await asyncio.sleep(.1)
            assert len(pi.ids("hdmi1")) == 4 and pi.queue("hdmi1").up.id == up
    asyncio.run(check())


def test_a_smaller_source_leaves_none_of_the_old_ones_photos(tmp_path):
    """Mutation probe: settle only a queue nothing suits."""
    immich = HomeImmich([*photos(*range(1, 30)), *photos(30, 31, fileCreatedAt="2020-01-01T00:00:00.000Z")])
    pi = Pi(tmp_path, immich)
    old = query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1_500_000_000, "end": 1_600_000_000})

    async def check():
        async with pi.running():
            await filled(pi)
            pi.content.take(encode_own_setup(setup(source=old)))
            await pi.until(lambda: set(pi.shows()) == {ref(30), ref(31)})
    asyncio.run(check())


def test_a_changed_fit_rule_judges_the_photos_it_holds_again_in_their_place(tmp_path):
    """The same few photos, and never fewer in between. Mutation probe: leave every held one out of the ask."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 9))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == 8)
            first, before, asked = pi.shows(), set(pi.ids()), len(pi.states)
            pi.content.take(encode_own_setup(setup(crop_limit=.3)))
            await pi.until(lambda: not before & set(pi.ids()))
            await asyncio.sleep(.1)
            assert pi.shows() == first
            assert all(len(queues.queues[0].items) == 8 for queues, _ in pi.states[asked:])
    asyncio.run(check())


def test_a_setup_overtaken_while_immich_answers_takes_nothing_away(tmp_path):
    """Mutation probe: make `_check` do nothing."""
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 30))))
    given = encode_own_setup(setup())

    async def check():
        async with pi.running():
            await filled(pi)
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
            assert all(len(queues.queues[0].items) == TOPS_UP_BELOW for queues, _ in pi.states[asked:])
            assert pi.ids() == first
    asyncio.run(check())


# What others put there ------------------------------------------------------------------------------------


def test_what_someone_adds_is_made_ready_and_told_to_the_player_with_its_own_time_and_crop(tmp_path):
    """Whatever the source, the shape or the rules say of it."""
    immich = HomeImmich([*photos(*range(1, 40)), *photos(50, width=2160, height=3840)])
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            await filled(pi)
            first = pi.ids()
            said = pi.edit(Add(items=(NewItem(show=ref(50), stays=300), NewItem(show=pi.shows()[-1], crop=PhotoCrop(offset=.1))),
                               to=Place(at="first")))
            assert [item.ready for item in said.queue.items[:3]] == ["working", "working", "yes"]
            assert [item.crop for item in said.queue.items[:3]] == [None, PhotoCrop(offset=.1), None], "only what was asked"
            assert pi.ids() == first, "what is not ready is not told"
            await pi.until(lambda: pi.ids()[:2] == list(said.added))
            one, two, three = pi.queue().items[:3]
            assert (one.seconds, two.seconds, three.seconds) == (300, 60, 60)
            assert (one.crop, two.crop) == (CENTRED, PhotoCrop(offset=.1))
            assert len(pi.ids()) == AHEAD
    asyncio.run(check())


def test_an_edit_while_immich_is_asked_for_picks_goes_first(tmp_path):
    """Mutation probe: make what was asked for only at the start of a look."""
    immich = HomeImmich(photos(*range(1, 60)))
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            while not pi.states or len(pi.ids()) < 2:
                await asyncio.sleep(0)
            pi.edit(Add(items=(NewItem(show=ref(59)),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "yes")
            assert len(pi.ids()) < 6
    asyncio.run(check())


@pytest.mark.parametrize("show, why", [(ref(1000), "gone"), (ref(51), "not-a-photo"), (ref(52), "unreadable")])
def test_one_that_cannot_be_shown_says_why_and_stands_in_nobodys_way(tmp_path, show, why):
    immich = HomeImmich([*photos(*range(1, 40)), *photos(51, type="VIDEO", duration=5000), *photos(52, width=None)])
    pi = Pi(tmp_path, immich)

    async def check():
        async with pi.running():
            await filled(pi)
            first = pi.ids()
            pi.edit(Add(items=(NewItem(show=show),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "cannot")
            assert pi.view().items[0].why == why
            await pi.until(lambda: pi.ids() == first)
            pi.plays(first[0])
            assert show not in pi.shows()
    asyncio.run(check())


def test_with_immich_away_what_was_asked_for_waits_and_the_rest_goes_on(tmp_path):
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first, immich.away = pi.ids(), True
            pi.edit(Add(items=(NewItem(show=ref(59)),), to=Place(at="first")))
            await pi.until(lambda: pi.view().picks == "unreachable")
            assert pi.view().items[0].ready == "working" and pi.ids() == first
            immich.away = False
            await pi.until(lambda: pi.view().items[0].ready == "yes" and pi.view().picks == "fine")
    asyncio.run(check())


def test_a_queue_is_moved_adjusted_and_emptied_and_tops_itself_up(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first = pi.ids()
            pi.edit(Move(items=(first[-1],), to=Place(at="first")), Adjust(item=first[0], stays=9), Remove(items=(first[1],)))
            assert pi.ids()[:3] == [first[-1], first[0], first[2]] and pi.queue().items[1].seconds == 9
            pi.plays(first[-1])
            pi.edit(Clear())
            assert pi.ids() == [first[-1]]
            await pi.until(lambda: len(pi.ids()) == TOPS_UP_BELOW + 1)
            assert pi.edit(Clear(), queue="now.x.frame-hdmi1").reason == "unknown-queue"
    asyncio.run(check())


def test_another_library_leaves_nothing_that_was_asked_of_the_old_one(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            pi.edit(Add(items=(NewItem(show=ref(59)),)))
            given = setup()
            pi.content.take(encode_own_setup(given.model_copy(update={"library": given.library.model_copy(update={"bound_user": ref(5)})})))
            assert all(item.added_by is None for item in pi.view().items)
    asyncio.run(check())


@pytest.mark.parametrize("asked", [3, 5, 8, 12])
def test_with_immich_away_however_much_is_put_first_the_rest_goes_round(tmp_path, asked):
    """Mutation probes: state only those of the next eight that are ready; count what has no file as waiting."""
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 100))))

    async def check():
        async with pi.running():
            await filled(pi)
            immich.away = True
            others = [ref(number) for number in range(1, 100) if ref(number) not in pi.shows()][:asked]
            said = pi.edit(Add(items=tuple(NewItem(show=other) for other in others), to=Place(at="first")))
            await pi.until(lambda: pi.status.state == "unreachable")
            played = []
            for _ in range(30):
                played.append(pi.queue().items[0].variant.asset_id)
                pi.plays(pi.queue().items[0].id)
                await asyncio.sleep(.005)
            assert len(set(played[-16:])) >= 7
            assert [item.id for item in pi.view().items[:asked]] == list(said.added), "and what was asked for waits"
            immich.away = False
            await pi.until(lambda: pi.ids()[1:3] == list(said.added[:2]))
    asyncio.run(check())


def test_a_kept_file_of_another_moment_or_another_release_is_no_end(tmp_path):
    """The setup is kept first, then the queues. Mutation probe: take the kept queues as they are."""
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 60))))

    async def fill():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            await pi.until(lambda: pi.ids("hdmi1") and pi.ids("hdmi2"))
    asyncio.run(fill())

    async def starts():
        again = Pi(tmp_path, immich)
        async with again.running():
            await again.until(lambda: again.status.state == "holding" and len(again.ids()) == TOPS_UP_BELOW)
            assert again.view(output="hdmi2") is None
    (tmp_path / "setup").write_bytes(encode_own_setup(setup()))
    asyncio.run(starts())
    (tmp_path / "queues").write_text('{"frames": {"hdmi1": []}}')
    asyncio.run(starts())


def test_a_setup_that_comes_as_a_look_ends_is_no_end(tmp_path):
    """Mutation probe: go round by the setup the look began with."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    opened, two = pi.content._open, encode_own_setup(setup(frame("hdmi1"), frame("hdmi2")))

    def opens(secret):
        library = opened(secret)
        close = library.close

        async def closes():
            await close()
            if pi.view(output="hdmi2") is None:
                pi.content.take(two)
        library.close = closes
        return library
    pi.content._open = opens

    async def check():
        async with pi.running() as task:
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: pi.ids("hdmi2") and pi.status.state == "holding")
            assert not task.done()
    asyncio.run(check())


# Skip -----------------------------------------------------------------------------------------------------


def test_a_skip_ends_what_is_up_and_the_player_still_showing_it_does_not_bring_it_back(tmp_path):
    """Mutation probe: act on every report of the Player's, changed or not."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first = pi.ids()
            assert pi.skip().reason == "nothing-on-screen"
            pi.plays(first[0])
            assert pi.view().on_screen and pi.skip() == Done()
            assert not pi.view().on_screen and pi.queue().up is None and pi.ids()[0] == first[1]
            pi.plays(first[0])
            assert pi.queue().up is None
            assert pi.skip().reason == "nothing-on-screen", "it is on its way out already"
            pi.plays(first[1])
            assert pi.queue().up.id == first[1]
    asyncio.run(check())


def test_a_skip_repeated_counts_once_and_one_with_nothing_to_follow_is_refused(tmp_path):
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 60))))

    async def check():
        async with pi.running():
            await filled(pi)
            first, ask = pi.ids(), OnFrames(**pi.asked(frames=("frame-hdmi1",)))
            pi.plays(first[0])
            pi.content.skip(ask)
            pi.plays(first[1])
            assert pi.content.skip(ask) == Done() and pi.queue().up.id == first[1]
            immich.away = True
            pi.edit(Clear())
            assert pi.skip() == Refused(reason="nothing-next", about="frame-hdmi1")
            assert pi.skip("frame-x") == Refused(reason="unknown-frame", about="frame-x")
    asyncio.run(check())


# Show now -------------------------------------------------------------------------------------------------


OLDER = query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1_500_000_000, "end": 1_600_000_000})


def older(tmp_path, *numbers: int) -> Pi:
    return Pi(tmp_path, HomeImmich([*photos(*range(1, 40)), *photos(*numbers, fileCreatedAt="2020-01-01T00:00:00.000Z")]))


def show_now(pi: Pi, **given):
    return pi.content.show_now(ShowNow(**pi.asked(**{"frames": ("frame-hdmi1",), "scene": Scene(query=OLDER, seconds=20), **given})))


def test_a_show_now_covers_a_frame_once_it_has_something_and_ends_where_it_began(tmp_path):
    """Mutation probe: put a Show now on top before it is ready, and the Frame has nothing to show."""
    pi = older(tmp_path, *range(40, 60))

    async def check():
        async with pi.running():
            await filled(pi)
            first, asked = pi.ids(), len(pi.states)
            pi.plays(first[0])
            assert show_now(pi) == Done()
            assert pi.ids()[0] == first[0], "until then the Frame goes on"
            await pi.until(lambda: pi.view("now").on_top and len(pi.view("now").items) == TOPS_UP_BELOW)
            assert all(queues.queues for queues, _ in pi.states[asked:])
            assert not pi.view().on_top and {item.seconds for item in pi.queue().items} == {20}
            pi.plays(pi.ids()[0])
            assert pi.edit(Add(items=(NewItem(show=ref(3)),)), queue=pi.view("now").id).done
            assert pi.content.back_to_normal(OnFrames(**pi.asked(frames=("frame-hdmi1",)))) == Done()
            assert pi.view("now") is None and pi.queue().up.id == first[0] and pi.ids()[:AHEAD] == first[:AHEAD]
    asyncio.run(check())


def test_a_show_now_ends_by_the_clock_and_one_asked_for_later_takes_its_place(tmp_path):
    pi = older(tmp_path, *range(40, 60))

    async def check():
        async with pi.running():
            await filled(pi)
            assert show_now(pi, until=pi.clock.utc()).reason == "already-over"
            show_now(pi)
            await pi.until(lambda: pi.view("now").on_top)
            show_now(pi, until=pi.clock.utc() + .2, scene=Scene(query=OLDER, seconds=7))
            await pi.until(lambda: pi.view("now").on_top)
            assert pi.queue().items[0].seconds == 7
            pi.clock.wall += .2
            await pi.until(lambda: pi.view("now") is None)
            assert pi.view().on_top
    asyncio.run(check())


def test_a_second_show_now_takes_over_from_the_first_with_nothing_of_the_everyday_queue_between(tmp_path):
    """And is another queue: an edit meant for the first is refused. Mutation probe: drop the first at once."""
    pi = older(tmp_path, *range(40, 60))

    async def check():
        async with pi.running():
            await filled(pi)
            show_now(pi)
            await pi.until(lambda: pi.view("now").on_top)
            first, held = pi.view("now"), set(pi.ids())
            pi.immich.away = True
            show_now(pi, scene=Scene(query=OLDER, seconds=7))
            assert pi.edit(Clear(), queue=first.id).reason == "unknown-queue"
            await pi.until(lambda: pi.view("now").picks == "unreachable")
            assert set(pi.ids()) <= held and not pi.view("now").on_top
            pi.immich.away = False
            await pi.until(lambda: pi.view("now").on_top)
            assert {item.seconds for item in pi.queue().items} == {7}
            show_now(pi, scene=Scene(query=query(exclude={"screenshots": False}, taken={"kind": "between", "start": 1, "end": 2}), seconds=20))
            await pi.until(lambda: pi.view().on_top)
    asyncio.run(check())


def test_a_show_now_on_one_frame_leaves_the_other_frames_alone(tmp_path):
    pi = older(tmp_path, *range(40, 60))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup(frame("hdmi1"), frame("hdmi2"))))
            show_now(pi)
            show_now(pi, frames=("frame-hdmi2",))
            await pi.until(lambda: pi.view("now", "hdmi1").on_top and pi.view("now", "hdmi2").on_top)
            pi.content.back_to_normal(OnFrames(**pi.asked(frames=("frame-hdmi2",))))
            assert pi.view("now", "hdmi1").on_top and pi.view("now", "hdmi2") is None
    asyncio.run(check())


def test_a_repeated_back_to_normal_leaves_a_later_show_now(tmp_path):
    pi = older(tmp_path, *range(40, 60))
    pi.content.take(encode_own_setup(setup()))
    show_now(pi)
    ask = OnFrames(**pi.asked(frames=("frame-hdmi1",)))
    pi.content.back_to_normal(ask)
    show_now(pi)
    assert pi.content.back_to_normal(ask) == Done() and pi.view("now") is not None


def test_a_small_show_now_has_all_its_photos_though_the_everyday_queue_holds_them(tmp_path):
    """Mutation probe: leave out of a Show now's picks what the queue beneath holds."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 7))))

    async def check():
        async with pi.running():
            pi.content.take(encode_own_setup(setup()))
            await pi.until(lambda: len(pi.ids()) == 6)
            show_now(pi, scene=Scene(query=query(exclude={"screenshots": False}), seconds=20))
            await pi.until(lambda: pi.view("now") and len(pi.view("now").items) == 6)
            assert len(pi.view().items) == 6
    asyncio.run(check())


def test_a_show_now_with_nothing_for_the_frame_says_so_and_never_takes_it(tmp_path):
    pi = older(tmp_path)

    async def check():
        async with pi.running():
            await filled(pi)
            show_now(pi)
            await pi.until(lambda: pi.view("now").picks == "none-found")
            assert pi.view().on_top and pi.status.state == "holding"
    asyncio.run(check())


def test_a_show_now_needs_a_source_this_node_can_ask_and_its_own_frames(tmp_path):
    pi = older(tmp_path)
    assert show_now(pi).reason == "no-source"
    pi.content.take(encode_own_setup(setup()))
    other = OLDER.model_copy(update={"connection_ref": "other"})
    assert show_now(pi, scene=Scene(query=other, seconds=20)).reason == "no-source"
    assert show_now(pi, frames=("frame-x",)) == Refused(reason="unknown-frame", about="frame-x")


def test_what_was_asked_outlives_a_restart(tmp_path):
    pi = older(tmp_path, *range(40, 60))

    async def check():
        async with pi.running():
            await filled(pi)
            show_now(pi)
            await pi.until(lambda: pi.view("now").on_top)
            pi.edit(Add(items=(NewItem(show=ref(3)),)))
    asyncio.run(check())
    again = Pi(tmp_path, pi.immich)
    assert again.content.queues() == pi.content.queues()


# The file the Player shows --------------------------------------------------------------------------------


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
            [photo, *_] = pi.queue().items
            answer = await client.get(f"http://127.0.0.1:{port}{photo.variant.path}")
            assert (answer.status_code, len(answer.content)) == (200, photo.variant.size)
            for path in ("/", "/v1/media/../setup", photo.variant.path + "0"):
                assert (await client.get(f"http://127.0.0.1:{port}{path}")).status_code == 404
            assert (await client.post(f"http://127.0.0.1:{port}{photo.variant.path}")).status_code == 404
    asyncio.run(check())
