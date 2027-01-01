"""What others may do to a queue (decision 0067): one edit is a list of changes, made in order, all or none. Items
are named by id, never by place, so an edit means the same however many items started while it was on its way.

The newest request wins, whoever makes it, but for one thing: a program (Central keeping Nodes in step) cannot
move, change or take out what a person put there."""
from __future__ import annotations

from collections.abc import Collection, Iterable

from appliance.content.queue.model import REQUESTS_KEPT, Item, NewId, Queue, Taken
from contracts.node_queue import (
    QUEUE_MAX,
    Add,
    Adjust,
    Asker,
    Change,
    Clear,
    EditQueue,
    ItemId,
    Move,
    NewItem,
    Place,
    Reason,
    Remove,
    Replace,
)


class EditRefused(Exception):
    """`change`: which change, from 0; None for the edit as a whole."""

    def __init__(self, reason: Reason, *, change: int | None = None, about: str | None = None) -> None:
        super().__init__(reason)
        self.reason, self.change, self.about = reason, change, about


class _No(Exception):
    def __init__(self, reason: Reason, about: str | None = None) -> None:
        self.reason, self.about = reason, about


def edited(queue: Queue, edit: EditQueue, *, never: Collection[str], new_id: NewId) -> tuple[Queue, tuple[ItemId, ...]]:
    """The queue after `edit`, and the ids of the items it added. EditRefused, with the queue as it was; a repeat
    of a request already taken changes nothing, and answers what it added."""
    if (taken := next((each for each in queue.requests if each.request == edit.request), None)) is not None:
        return queue, taken.added
    if edit.only_if is not None and edit.only_if != queue.version:
        raise EditRefused("changed-since")
    desk = _Desk(list(queue.waiting), edit.by, never, new_id)
    for number, change in enumerate(edit.changes):
        try:
            desk.make(change)
        except _No as no:
            raise EditRefused(no.reason, change=number, about=no.about) from None
    if len(desk.items) > max(QUEUE_MAX, len(queue.waiting)):
        raise EditRefused("queue-full")
    return queue.model_copy(update={"waiting": tuple(desk.items), "version": queue.version + 1,
                                    "requests": (*queue.requests, Taken(request=edit.request, added=tuple(desk.added)))[-REQUESTS_KEPT:]}), tuple(desk.added)


class _Desk:
    """The waiting items while one edit is made."""

    def __init__(self, items: list[Item], by: Asker, never: Collection[str], new_id: NewId) -> None:
        self.items, self.added = items, list[ItemId]()
        self._by, self._never, self._new_id = by, never, new_id

    def make(self, change: Change) -> None:
        match change:
            case Add():
                new = [self._new(each) for each in change.items]
                self._put(new, change.to)
            case Move():
                moving = [self._mine(each) for each in dict.fromkeys(change.items)]
                if change.to.item in change.items:
                    raise _No("item-gone", change.to.item)       # beside itself: it is nowhere while it moves
                self._take_out(moving)
                self._put(moving, change.to)
            case Replace():
                self.items[self.items.index(self._mine(change.item))] = self._new(change.by)
            case Adjust():
                item = self._mine(change.item)
                self.items[self.items.index(item)] = item.model_copy(update={"stays": change.stays, "crop": change.crop})
            case Remove():
                self._take_out([self._mine(each) for each in dict.fromkeys(change.items)])
            case Clear():
                self.items = [item for item in self.items if self._is_out_of_reach(item)]

    def _new(self, asked: NewItem) -> Item:
        if asked.show in self._never:
            raise _No("never-show", asked.show)
        item = Item(id=self._new_id(), show=asked.show, added_by=self._by, stays=asked.stays, crop=asked.crop)
        self.added.append(item.id)
        return item

    def _mine(self, item_id: ItemId) -> Item:
        """The item, if whoever asks may change it."""
        item = self._found(item_id)
        if self._is_out_of_reach(item):
            raise _No("placed-by-a-person", item_id)
        return item

    def _found(self, item_id: ItemId) -> Item:
        found = next((item for item in self.items if item.id == item_id), None)
        if found is None:
            raise _No("item-gone", item_id)
        return found

    def _is_out_of_reach(self, item: Item) -> bool:
        return self._by.kind == "program" and item.added_by is not None and item.added_by.kind == "person"

    def _take_out(self, items: Iterable[Item]) -> None:
        gone = {item.id for item in items}
        self.items = [item for item in self.items if item.id not in gone]

    def _put(self, items: list[Item], place: Place) -> None:
        if place.item is None:
            at = 0 if place.at == "first" else len(self.items)
        else:
            at = self.items.index(self._found(place.item)) + (place.at == "after")
        self.items[at:at] = items


__all__ = ["EditRefused", "edited"]
