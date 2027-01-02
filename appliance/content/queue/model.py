"""One queue, and what happens to it by itself: an item starts, is skipped, is banned, and the Node adds picks of
its own (decision 0067). What others ask of it is appliance/content/queue/edit.py.

An item is **waiting**, then **up**, then **shown**. The last shown are remembered, so the Node does not pick
them again soon, and has something to show when the library gives it nothing new. An item keeps its id for
life; shown again, a photo is a new item.
"""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterable
from typing import Final

from contracts.identifiers import Identifier
from contracts.models import Model, PhotoCrop
from contracts.node_queue import Asker, ItemId, QueueId, Seconds

TOPS_UP_BELOW: Final = 8
"""While fewer items wait, the Node adds its own picks."""
SHOW_AGAIN_BELOW: Final = 4
"""While fewer wait and the library has nothing new, what was shown longest ago is queued again."""
SHOWN_KEPT: Final = 48
REQUESTS_KEPT: Final = 32

NewId = Callable[[], ItemId]


class Item(Model):
    """`added_by`: who asked for it, None for the Node's own pick. `choice`: what the Node picked it by (a digest
    of the Scene and the Frame's shape); None for one asked for, which no change of those takes away."""
    id: ItemId
    show: Identifier
    added_by: Asker | None = None
    choice: str | None = None
    stays: Seconds | None = None
    crop: PhotoCrop | None = None


class Taken(Model):
    """An edit that was made, and the items it added."""
    request: Identifier
    added: tuple[ItemId, ...]


class Queue(Model):
    """`version` counts the edits and the Node's own additions; an item starting is not one. `requests`: the last
    edits taken. `passed`: waiting items that one started in front of."""
    id: QueueId
    version: int = 0
    up: Item | None = None
    waiting: tuple[Item, ...] = ()
    shown: tuple[Item, ...] = ()
    requests: tuple[Taken, ...] = ()
    passed: tuple[ItemId, ...] = ()

    def items(self) -> tuple[Item, ...]:
        """Every item it remembers, the longest shown first."""
        return (*self.shown, *self.to_show())

    def to_show(self) -> tuple[Item, ...]:
        """What is up, and what waits."""
        return self.waiting if self.up is None else (self.up, *self.waiting)


def started(queue: Queue, item: ItemId, *, hopeless: Collection[ItemId] = (), coming: Collection[ItemId] = ()) -> Queue:
    """The Frame shows `item` now; unchanged for one that is up already or unknown. What waited in front of it
    still waits, for it may have been put there a moment ago; but a pick of the Node's not a second time, unless
    it is one of `coming`, which cannot be shown yet, and none of `hopeless`."""
    if queue.up is not None and queue.up.id == item:
        return queue
    known = next((each for each in (*queue.waiting, *queue.shown) if each.id == item), None)
    if known is None:
        return queue
    place = next((place for place, each in enumerate(queue.waiting) if each.id == item), 0)
    front = [each for each in queue.waiting[:place]
             if each.id not in hopeless and (each.choice is None or each.id not in queue.passed or each.id in coming)]
    left = _shown(queue)
    return queue.model_copy(update={
        "up": known, "waiting": (*front, *(each for each in queue.waiting[place:] if each.id != item)),
        "shown": tuple(each for each in left.shown if each.id != item), "passed": tuple(each.id for each in front)})


def skipped(queue: Queue) -> Queue:
    """What is up is over."""
    return _shown(queue).model_copy(update={"up": None})


def without(queue: Queue, never: Collection[str]) -> Queue:
    """No photo of `never`, wherever it is."""
    def kept(items: Iterable[Item]) -> tuple[Item, ...]:
        return tuple(item for item in items if item.show not in never)
    waiting = kept(queue.waiting)
    return queue.model_copy(update={
        "up": None if queue.up is not None and queue.up.show in never else queue.up, "waiting": waiting,
        "shown": kept(queue.shown), "version": queue.version + (waiting != queue.waiting)})


# The Node's own picks -----------------------------------------------------------------------------------


def wants(queue: Queue, choice: str, *, but: Collection[ItemId] = ()) -> int:
    """How many picks it can take now: those made for another choice count as none, and so does one of `but`, which
    can never be shown, or not yet."""
    return max(0, TOPS_UP_BELOW - sum(item.choice in (None, choice) and item.id not in but for item in queue.waiting))


def has(queue: Queue, choice: str, *, but: Collection[ItemId] = ()) -> bool:
    return any(item.choice == choice and item.id not in but for item in queue.items())


def picked(queue: Queue, item: Item) -> Queue:
    """`item`, a pick of the Node's, at the end; or in place of the same photo picked for another choice, or else
    of the first such, so a new source takes an old one's place one for one."""
    waiting = list(queue.waiting)
    stale = [place for place, each in enumerate(waiting) if each.choice not in (None, item.choice)]
    same = next((place for place in stale if waiting[place].show == item.show), None)
    if stale:
        waiting[stale[0] if same is None else same] = item
    else:
        waiting.append(item)
    return _waiting(queue, waiting)


def settled(queue: Queue, choice: str) -> Queue:
    """The library has given all it has for `choice`: what was picked for another goes."""
    queue = queue.model_copy(update={"shown": tuple(item for item in queue.shown if item.choice in (None, choice))})
    return _waiting(queue, [item for item in queue.waiting if item.choice in (None, choice)])


def shown_again(queue: Queue, choice: str, new_id: NewId, *, among: Collection[ItemId] | None = None,
                but: Collection[ItemId] = ()) -> tuple[Queue, dict[ItemId, ItemId]]:
    """The library has nothing new: the Node's own picks shown longest ago wait again, as new items. Those picked
    for `choice`; or, with `among`, those in it whatever they were picked for, and only what is in it counts as
    waiting; one of `but` never does. Also each new id with the one it repeats."""
    repeats: dict[ItemId, ItemId] = {}
    waiting, shown = list(queue.waiting), list(queue.shown)
    for item in queue.shown:
        if sum(each.id not in but and (among is None or each.id in among or each.id in repeats) for each in waiting) >= SHOW_AGAIN_BELOW:
            break
        if item.choice is None or (item.choice != choice if among is None else item.id not in among) or item.show in {each.show for each in waiting}:
            continue
        again = item.model_copy(update={"id": new_id()})
        repeats[again.id] = item.id
        waiting.append(again)
        shown.remove(item)
    return (_waiting(queue.model_copy(update={"shown": tuple(shown)}), waiting) if repeats else queue), repeats


def lent(queue: Queue, show: str) -> Queue:
    """A pick of the Node's that another Frame needs more waits here no longer."""
    return _waiting(queue, [item for item in queue.waiting if item.show != show or item.choice is None])


def only_picks(queue: Queue) -> Queue:
    """Nothing that was asked for: its library is another now."""
    left = queue.model_copy(update={"up": None if queue.up is not None and queue.up.choice is None else queue.up,
                                    "shown": tuple(item for item in queue.shown if item.choice is not None)})
    return _waiting(left, [item for item in queue.waiting if item.choice is not None])


def _waiting(queue: Queue, waiting: Iterable[Item]) -> Queue:
    """`waiting` from now on, a new version if that changes anything."""
    now = tuple(waiting)
    return queue if now == queue.waiting else queue.model_copy(update={"waiting": now, "version": queue.version + 1})


def _shown(queue: Queue) -> Queue:
    if queue.up is None:
        return queue
    return queue.model_copy(update={"shown": (*queue.shown, queue.up)[-SHOWN_KEPT:]})


__all__ = ["SHOWN_KEPT", "SHOW_AGAIN_BELOW", "TOPS_UP_BELOW", "Item", "NewId", "Queue", "Taken", "has", "lent", "only_picks",
           "picked",
           "settled", "shown_again", "skipped", "started", "wants", "without"]
