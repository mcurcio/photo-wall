"""Content and the Player's executor together (decision 0067), with no Central and Immich in memory: what is asked of
a queue is what the Frame shows."""
from __future__ import annotations

import asyncio

import pytest
from node.content.test_content import AHEAD, Pi, older, show_now
from support.home_immich import HomeImmich, photos, ref, setup
from test_executor_node_queue import Alone

from central.photo_library.own_show import encode_own_setup
from contracts.node_queue import Add, NewItem, OnFrames, Place, item_of
from player.cache import Cache
from player.executor import Executor
from player.visibility import visible_now


class House(Alone):
    """A Pi with one Frame. `go` runs it and answers the photos the Frame showed, by the library's ids, each once in
    a row; None for a Frame with nothing."""

    def __init__(self, directory, pi: Pi) -> None:
        super().__init__(directory)
        self.pi = pi
        self.cache = Cache(directory / "player", 32 * 1024 * 1024)
        self.executor = Executor("player1", self.cache, self.renderer, self.clock, self.show_clock)
        self.names: dict[str, str] = {}

    async def go(self, seconds: float) -> list[str | None]:
        seen: list[str | None] = []
        for _ in range(int(seconds * 4)):
            for _ in range(20):                             # Content's turn: the in-memory Immich answers at once
                await asyncio.sleep(0)
            self.names |= {item.id: item.show for queue in self.pi.content.queues().queues
                           for item in (*queue.items, *([queue.up] if queue.up else []))}
            self.executor.accept_queues(self.pi.stated)
            for variant in self.executor.own_wanted():
                served = await self.pi.content.file(variant.path)
                if served is None:                      # it asks again, as the real one does
                    continue
                self.executor.acquire_own(variant, [part async for part in served.parts], sha256=variant.sha256, size=variant.size)
            self.executor.prepare_imminent()
            self.executor.tick()
            self.executor.maintain_cache()
            drawn = self.renderer.outputs.get("hdmi1")
            up = visible_now(drawn.layers)[-1].layer if drawn is not None and not drawn.fallback and drawn.layers else None
            item = None if up is None else item_of(up.assignment_id)
            self.pi.content.presents({} if item is None else {"hdmi1": item})
            name = None if item is None else self.names[item]
            if not seen or seen[-1] != name:
                seen.append(name)
            self.advance(.25)
            self.pi.clock.wall += .25
        return seen


def run(check) -> None:
    asyncio.run(check())


@pytest.fixture
def given():
    return encode_own_setup(setup(seconds=10, lead=1))


async def started(pi: Pi, given: bytes) -> None:
    pi.content.take(given)
    await pi.until(lambda: len(pi.ids()) >= 6)


def test_the_frame_plays_the_queue_as_it_stands_and_never_repeats_while_there_is_more(tmp_path, given):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    house = House(tmp_path, pi)

    async def check():
        async with pi.running():
            await started(pi, given)
            first = pi.shows()
            seen = await house.go(200)
            assert seen[:len(first)] == first
            assert len(seen) >= 19 and len(set(seen)) == len(seen) and None not in seen
    run(check)


def test_what_a_person_puts_first_is_next_and_a_skip_shows_it_within_two_seconds(tmp_path, given):
    pi = Pi(tmp_path, HomeImmich([*photos(*range(1, 60)), *photos(70, width=2160, height=3840)]))
    house = House(tmp_path, pi)

    async def check():
        async with pi.running():
            await started(pi, given)
            first = pi.shows()
            assert await house.go(3) == first[:1]
            pi.edit(Add(items=(NewItem(show=ref(70), stays=30),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "yes")
            pi.skip()
            assert await house.go(2) == [first[0], ref(70)]
            assert await house.go(27) == [ref(70)], "its own time"
            assert await house.go(6) == [ref(70), first[1]]
    run(check)


def test_one_put_first_as_the_frame_changes_is_not_lost(tmp_path, given):
    """The next picture is made ready some seconds before its turn, and then stands."""
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    house = House(tmp_path, pi)

    async def check():
        async with pi.running():
            await started(pi, given)
            first = pi.shows()
            await house.go(9)
            pi.edit(Add(items=(NewItem(show=first[5]),), to=Place(at="first")))
            await pi.until(lambda: pi.view().items[0].ready == "yes")
            assert await house.go(24) == [first[0], first[1], first[5], first[2]]
    run(check)


def test_a_show_now_comes_up_over_the_queue_and_the_picture_it_covered_comes_back(tmp_path, given):
    pi = older(tmp_path, *range(40, 60))
    house = House(tmp_path, pi)

    async def check():
        async with pi.running():
            await started(pi, given)
            first = pi.shows()
            await house.go(13)
            show_now(pi)
            await pi.until(lambda: pi.view("now").on_top)
            seen = await house.go(3)
            assert seen[0] == first[1] and seen[1] in {ref(number) for number in range(40, 60)}
            assert None not in await house.go(60)
            pi.content.back_to_normal(OnFrames(**pi.asked(frames=("frame-hdmi1",))))
            back = await house.go(14)
            assert back[1:] == [first[1], first[2]]
    run(check)


def test_with_immich_gone_for_an_hour_the_frame_goes_on(tmp_path, given):
    pi = Pi(tmp_path, immich := HomeImmich(photos(*range(1, 60))))
    house = House(tmp_path, pi)

    async def check():
        async with pi.running():
            await started(pi, given)
            await pi.until(lambda: len(pi.ids()) == AHEAD)
            immich.away = True
            seen = await house.go(600)
            assert None not in seen and len(seen) > 55 and len(set(seen[-30:])) >= AHEAD
    run(check)
