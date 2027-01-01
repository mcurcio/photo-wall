"""The queue's own rules (decision 0067), with nothing else there: what an edit does, what it refuses, and what
happens by itself."""
from __future__ import annotations

import itertools
from uuid import UUID

import pytest
from pydantic import ValidationError

from appliance.content.queue.edit import EditRefused, edited
from appliance.content.queue.model import (
    SHOW_AGAIN_BELOW,
    SHOWN_KEPT,
    TOPS_UP_BELOW,
    Item,
    Queue,
    has,
    lent,
    picked,
    settled,
    shown_again,
    skipped,
    started,
    wants,
    without,
)
from contracts.models import PhotoCrop
from contracts.node_queue import (
    QUEUE_MAX,
    Add,
    Adjust,
    Asker,
    Clear,
    EditQueue,
    Move,
    NewItem,
    Place,
    Remove,
    Replace,
)

PERSON, PROGRAM = Asker(kind="person", name="matt"), Asker(kind="program", name="central")
FIRST, LAST = Place(at="first"), Place(at="last")


def photo(name: str) -> str:
    """A photo's id, by a short name."""
    return str(UUID(bytes=name.encode().ljust(16, b"\0")))


def named(photo_id: str) -> str:
    return UUID(photo_id).bytes.rstrip(b"\0").decode()


def queue(*names: str, choice: str | None = "c", **given) -> Queue:
    """Each item's id is its photo's name."""
    return Queue(id="everyday.f", waiting=tuple(Item(id=name, show=photo(name), choice=choice) for name in names), **given)


def ask(*changes, by: Asker = PERSON, request: str = "r1", **given) -> EditQueue:
    return EditQueue(request=request, by=by, queue="everyday.f", changes=changes, **given)


def after(held: Queue, edit: EditQueue, *, never=()) -> Queue:
    numbers = itertools.count(1)
    return edited(held, edit, never=never, new_id=lambda: f"n{next(numbers)}")[0]


def order(held: Queue) -> str:
    return " ".join(named(item.show) for item in held.waiting)


def new(*names: str) -> tuple[NewItem, ...]:
    return tuple(NewItem(show=photo(name)) for name in names)


# Edits ------------------------------------------------------------------------------------------------


def test_one_edit_does_the_whole_of_the_design_pages_example():
    """"Play the birthday video first, drop the dog, and add two from Saturday"."""
    held = queue("beach", "dog", "garden", "birthday")
    now, added = edited(held, ask(Move(items=("birthday",), to=FIRST), Remove(items=("dog",)), Add(items=new("sat1", "sat2"))),
                        never=(), new_id=iter(("x1", "x2")).__next__)
    assert order(now) == "birthday beach garden sat1 sat2"
    assert added == ("x1", "x2") and now.version == held.version + 1
    assert [item.added_by for item in now.waiting] == [None, None, None, PERSON, PERSON]


@pytest.mark.parametrize("change, then", [
    (Add(items=new("x", "y"), to=FIRST), "x y a b c d"),
    (Add(items=new("x", "y"), to=Place(at="after", item="b")), "a b x y c d"),
    (Add(items=new("x"), to=Place(at="before", item="b")), "a x b c d"),
    (Move(items=("d", "a"), to=Place(at="after", item="b")), "b d a c"),
    (Move(items=("a", "b"), to=LAST), "c d a b"),
    (Replace(item="b", by=NewItem(show=photo("x"))), "a x c d"),
    (Remove(items=("a", "c")), "b d"),
    (Clear(), ""),
])
def test_each_change(change, then):
    assert order(after(queue("a", "b", "c", "d"), ask(change))) == then


def test_adjusting_an_item_says_all_of_how_it_shows():
    held = after(queue("a", "b"), ask(Adjust(item="a", stays=30, crop=PhotoCrop(offset=.2))))
    assert (held.waiting[0].stays, held.waiting[0].crop) == (30, PhotoCrop(offset=.2))
    held = after(held, ask(Adjust(item="a", stays=20), request="r2"))
    assert (held.waiting[0].stays, held.waiting[0].crop) == (20, None)


def test_items_are_named_so_an_edit_means_the_same_after_some_have_started():
    held = started(queue("a", "b", "c"), "a")
    assert order(after(held, ask(Add(items=new("x"), to=Place(at="after", item="b"))))) == "b x c"


@pytest.mark.parametrize("changes, reason, number, about", [
    ((Remove(items=("b",)), Remove(items=("gone",))), "item-gone", 1, "gone"),
    ((Add(items=new("x"), to=Place(at="after", item="gone")),), "item-gone", 0, "gone"),
    ((Move(items=("a",), to=Place(at="after", item="a")),), "item-gone", 0, "a"),
    ((Clear(), Add(items=new("x", "banned"))), "never-show", 1, photo("banned")),
    ((Replace(item="a", by=NewItem(show=photo("banned"))),), "never-show", 0, photo("banned")),
])
def test_an_edit_refused_says_which_change_and_what_for_and_leaves_all_as_it_was(changes, reason, number, about):
    """Mutation probe: edit the queue's own list."""
    held = queue("a", "b")
    with pytest.raises(EditRefused) as refused:
        after(held, ask(*changes), never={photo("banned")})
    assert (refused.value.reason, refused.value.change, refused.value.about) == (reason, number, about)
    assert order(held) == "a b"


def test_a_queue_has_an_end():
    held = queue(*(f"i{number}" for number in range(QUEUE_MAX)))
    with pytest.raises(EditRefused, match="queue-full"):
        after(held, ask(Add(items=new("x"))))
    assert len(after(held, ask(Remove(items=("i0",)), Add(items=new("x")))).waiting) == QUEUE_MAX


def test_a_request_repeated_counts_once():
    numbers = (f"n{number}" for number in itertools.count(1))
    held, added = edited(queue("a"), ask(Add(items=new("x"))), never=(), new_id=numbers.__next__)
    assert edited(held, ask(Add(items=new("x"))), never=(), new_id=numbers.__next__) == (held, added)


def test_only_if_refuses_once_the_queue_was_edited_or_topped_up_but_not_when_an_item_started():
    held = queue("a", "b")
    assert after(started(held, "a"), ask(Clear(), only_if=held.version))
    for newer in (after(held, ask(Clear(), request="r0")), picked(held, Item(id="p", show=photo("p"), choice="c"))):
        with pytest.raises(EditRefused, match="changed-since"):
            after(newer, ask(Clear(), only_if=held.version))


@pytest.mark.parametrize("change", [Remove(items=("n1",)), Move(items=("n1",), to=LAST), Adjust(item="n1", stays=9),
                                    Replace(item="n1", by=NewItem(show=photo("y")))])
def test_a_program_cannot_undo_what_a_person_put_there_and_a_person_can(change):
    held = after(queue("a", "b"), ask(Add(items=new("x"), to=FIRST)))
    with pytest.raises(EditRefused, match="placed-by-a-person"):
        after(held, ask(change, by=PROGRAM, request="r2"))
    assert after(held, ask(change, request="r2")) != held
    assert order(after(held, ask(Clear(), by=PROGRAM, request="r2"))) == "x"


def test_a_person_undoes_what_a_program_put_there():
    held = after(queue("a"), ask(Add(items=new("x")), by=PROGRAM))
    assert order(after(held, ask(Remove(items=("n1",)), request="r2"))) == "a"


@pytest.mark.parametrize("place", [{"at": "after"}, {"at": "first", "item": "a"}])
def test_a_place_that_makes_no_sense_is_no_place(place):
    with pytest.raises(ValidationError):
        Place(**place)


# By itself --------------------------------------------------------------------------------------------


def test_an_item_waits_is_up_and_was_shown():
    held = started(started(queue("a", "b", "c"), "a"), "b")
    assert (named(held.up.show), order(held), [named(item.show) for item in held.shown]) == ("b", "c", ["a"])
    assert held.version == 0
    held = skipped(held)
    assert (held.up, [named(item.show) for item in held.shown]) == (None, ["a", "b"])


def test_an_item_put_first_as_another_starts_still_plays_and_one_that_never_can_is_let_go():
    """Mutation probes: drop all that is in front; keep it for ever."""
    held = started(queue("new", "b", "c", "d"), "b")
    assert order(held) == "new c d"
    assert order(started(held, "new")) == "c d"
    assert order(started(held, "c")) == "d"
    assert order(started(queue("bad", "b", "c"), "b", hopeless={"bad"})) == "c"


def test_what_someone_asked_for_waits_for_its_turn_however_many_start_in_front():
    """Mutation probe: let go of any item passed over twice."""
    held = after(queue(*"abcd"), ask(Add(items=new("x"), to=FIRST)))
    for name in "abcd":
        held = started(held, name)
    assert order(held) == "x"


@pytest.mark.parametrize("spelling", [photo("banned").upper(), photo("banned").replace("-", "")])
def test_a_photo_never_to_be_shown_is_refused_however_it_is_spelled(spelling):
    with pytest.raises(EditRefused, match="never-show"):
        after(queue("a"), ask(Add(items=(NewItem(show=spelling),))), never={photo("banned")})


def test_the_player_going_round_by_itself_is_followed():
    """It repeats what it has while nothing new is stated."""
    held = started(started(queue("a", "b"), "a"), "b")
    held = started(held, "a")
    assert (named(held.up.show), [named(item.show) for item in held.shown]) == ("a", ["b"])
    assert started(held, "unheard-of") == held


def test_it_wants_picks_only_while_few_wait_and_counts_what_was_asked_for():
    held = queue("a", "b")
    assert wants(held, "c") == TOPS_UP_BELOW - 2
    full = after(held, ask(Add(items=new(*(f"x{number}" for number in range(TOPS_UP_BELOW))))))
    assert wants(full, "c") == 0


def test_a_new_choice_takes_the_old_ones_places_and_what_was_asked_for_stays():
    held = after(queue("a", "b", "d"), ask(Add(items=new("x"), to=Place(at="after", item="a"))))
    assert wants(held, "other") == TOPS_UP_BELOW - 1
    held = picked(held, Item(id="p1", show=photo("b"), choice="other"))          # the same photo, judged again
    held = picked(held, Item(id="p2", show=photo("q"), choice="other"))
    assert [item.id for item in held.waiting] == ["p2", "n1", "p1", "d"]
    assert has(held, "other") and [item.id for item in settled(held, "other").waiting] == ["p2", "n1", "p1"]


def test_with_nothing_new_what_was_shown_longest_ago_waits_again_as_a_new_item():
    held, ids = queue(*"abcdef"), (f"again{number}" for number in itertools.count())
    for name in "abcd":
        held = started(held, name)
    now, repeats = shown_again(held, "c", ids.__next__)
    assert order(now) == "e f a b" and len(now.waiting) == SHOW_AGAIN_BELOW
    assert repeats == {"again0": "a", "again1": "b"}
    assert shown_again(now, "c", ids.__next__) == (now, {})


def test_what_someone_asked_for_once_is_not_shown_again_by_itself():
    held = started(started(after(queue("a"), ask(Add(items=new("x"), to=FIRST))), "n1"), "a")
    assert [named(item.show) for item in held.shown] == ["x"]
    assert shown_again(held, "c", lambda: "y") == (held, {})


def test_while_the_library_is_away_only_what_has_a_file_is_shown_again_whatever_it_was_picked_for():
    held, ids = queue(*"abcdef"), (f"again{number}" for number in itertools.count())
    for name in "abcdef":
        held = started(held, name)
    assert order(shown_again(held, "other", ids.__next__, among={"c", "e"})[0]) == "c e"
    assert shown_again(held, "other", ids.__next__) == (held, {})
    held = after(held, ask(Add(items=new("v", "w", "x", "y", "z"))))
    assert order(shown_again(held, "c", ids.__next__, among={"c", "e"})[0]) == "v w x y z c e", "what has no file is not counted"


def test_it_remembers_only_the_last_few():
    held = queue(*(f"i{number}" for number in range(90)))
    for number in range(90):
        held = started(held, f"i{number}")
    assert len(held.shown) == SHOWN_KEPT and named(held.shown[-1].show) == "i88"


def test_a_banned_photo_leaves_wherever_it_is():
    held = started(started(queue("a", "b", "c"), "a"), "b")
    for name in "abc":
        assert name not in {named(item.show) for item in without(held, {photo(name)}).items()}
    assert without(held, {photo("b")}).up is None and without(held, {photo("z")}) == held


def test_a_pick_lent_to_another_frame_waits_here_no_longer_but_one_asked_for_does():
    held = after(queue("a"), ask(Add(items=new("x"))))
    assert order(lent(lent(held, photo("a")), photo("x"))) == "x"
