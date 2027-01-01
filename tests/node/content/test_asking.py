"""What is asked of a Node's queues, in the bytes that cross the bus (decision 0067): each method of `content` reads
the ask and its answer is read back as what it is."""
from __future__ import annotations

import asyncio

import pytest
from node.content.test_content import Pi, filled
from pydantic import ValidationError
from support.home_immich import HomeImmich, photos, ref, setup

from appliance.content.runner import answers_of
from central.photo_library.own_show import Scene, ShowNow, encode_own_setup
from contracts.models import PhotoCrop
from contracts.node_queue import (
    ANSWER_BYTES,
    BACK_TO_NORMAL_METHOD,
    EDIT_QUEUE_METHOD,
    QUEUE_MAX,
    QUEUES_METHOD,
    SECONDS_MAX,
    SECONDS_MIN,
    SHOW_NOW_METHOD,
    SKIP_METHOD,
    Add,
    Adjust,
    Asker,
    Clear,
    Done,
    Edited,
    EditQueue,
    ItemView,
    Move,
    NewItem,
    OnFrames,
    Place,
    QueuesView,
    QueueView,
    Refused,
    Remove,
    Replace,
    ShownNow,
    decode_answer,
    encode_answer,
    encode_ask,
)
from contracts.own_show import SETUP_METHOD, decode_content_status

FRAMES = ("frame-hdmi1",)
WHO = Asker(kind="person", name="someone")


def test_every_method_reads_what_is_asked_and_its_answer_is_read_back(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    answers = answers_of(pi.content)

    def asks(method, kind, ask=None):
        return decode_answer(kind, answers[method](b"null" if ask is None else encode_ask(ask)))

    async def check():
        async with pi.running():
            assert decode_content_status(answers[SETUP_METHOD](encode_own_setup(setup()))).setup
            await filled(pi)
            everyday = asks(QUEUES_METHOD, QueuesView).queues[0]
            first, second, third = (item.id for item in everyday.items[:3])
            crop = PhotoCrop(offset=.25)
            said = asks(EDIT_QUEUE_METHOD, Edited, EditQueue(request="r1", by=WHO, queue=everyday.id, changes=(
                Add(items=(NewItem(show=ref(50), stays=20, crop=crop),), to=Place(at="before", item=first)),
                Replace(item=first, by=NewItem(show=ref(51))), Adjust(item=second, stays=30),
                Move(items=(second,), to=Place(at="first")), Remove(items=(third,)))))
            assert said.queue.items[0].id == second and said.queue.items[0].stays == 30
            assert [(item.show, item.crop, item.added_by) for item in said.queue.items[1:3]] == [(ref(50), crop, WHO), (ref(51), None, WHO)]
            assert asks(EDIT_QUEUE_METHOD, Edited, EditQueue(request="r2", by=WHO, queue=everyday.id, changes=(Clear(),))).added == ()
            gone = asks(EDIT_QUEUE_METHOD, Edited, EditQueue(request="r3", by=WHO, queue=everyday.id, changes=(Remove(items=(first,)),)))
            assert isinstance(gone, Refused) and (gone.reason, gone.change, gone.about) == ("item-gone", 0, first)
            await pi.until(lambda: len(pi.ids()) > 1)
            pi.plays(pi.ids()[0])
            assert asks(SKIP_METHOD, Done, OnFrames(request="r4", by=WHO, frames=FRAMES)) == Done()
            assert asks(BACK_TO_NORMAL_METHOD, Done, OnFrames(request="r5", by=WHO, frames=FRAMES)) == Done()
            for method in (EDIT_QUEUE_METHOD, SKIP_METHOD, SHOW_NOW_METHOD, BACK_TO_NORMAL_METHOD):
                for raw in (b"null", b"{}", b"\xff", b'{"request":"r"}'):
                    assert decode_answer(Done, answers[method](raw)) == Refused(reason="unreadable"), method
    asyncio.run(check())


def test_a_show_now_is_asked_and_seen_with_who_asked_and_when_it_ends(tmp_path):
    pi = Pi(tmp_path, HomeImmich(photos(*range(1, 60))))
    answers = answers_of(pi.content)
    pi.content.take(encode_own_setup(setup()))
    until = pi.clock.wall + 600
    ask = ShowNow(request="tonight", by=WHO, frames=FRAMES, until=until,
                  scene=Scene(query=setup().query, seconds=30))
    assert decode_answer(Done, answers[SHOW_NOW_METHOD](encode_ask(ask))) == Done()
    view = next(queue for queue in decode_answer(QueuesView, answers[QUEUES_METHOD](b"null")).queues if queue.show_now)
    assert (view.show_now, view.seconds) == (ShownNow(request="tonight", by=WHO, until=until), 30)


@pytest.mark.parametrize("seconds", [0, 1e-9, SECONDS_MIN - .01, SECONDS_MAX + 1, float("nan"), float("inf")])
def test_a_time_no_player_could_keep_to_is_refused(seconds):
    for made in (lambda: NewItem(show=ref(1), stays=seconds), lambda: Adjust(item="a", stays=seconds)):
        with pytest.raises(ValidationError):
            made()


def test_the_longest_answer_fits():
    """Two Frames, each with a full everyday queue and a full Show now."""
    asker = Asker(kind="program", name="n" * 64)
    item = ItemView(id="i" * 32, show=ref(1), stays=12345.678901234, crop=PhotoCrop(offset=.123456789012345),
                    added_by=asker, ready="working", why="not-a-photo")
    queue = QueueView(id="now." + "q" * 32 + ".frame", frame_id="frame", on_top=True, on_screen=True, version=10**6, seconds=60,
                      tops_up_below=8, show_now=ShownNow(request="r" * 64, by=asker, until=1e9), up=item, items=(item,) * QUEUE_MAX)
    assert len(encode_answer(QueuesView(queues=(queue,) * 4))) <= ANSWER_BYTES
