"""What each Frame of the Node shows: its everyday queue, or a Show now's over it (decision 0067). Pure.

A Show now takes a Frame once it has something ready for it, so a Frame never goes dark, nor back to its everyday
queue from another Show now, while the library is asked. The queue beneath rests: nothing of it is lost, and it
takes up again with the picture it was showing."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from typing import Self

from appliance.content.queue.model import (
    REQUESTS_KEPT,
    Item,
    NewId,
    Queue,
    has,
    lent,
    picked,
    started,
    without,
)
from central.photo_library.own_show import Scene, ShowNow
from contracts.identifiers import Identifier
from contracts.models import Model
from contracts.node_queue import ItemId, QueueId


class Over(Model):
    """A Show now on one Frame, and its queue there."""
    ask: ShowNow
    queue: Queue


class Programme(Model):
    """By Frame: `everyday`, and `over`, its Show nows, the newest first; an older one stays only until the newest
    can take the Frame. `requests`: the last asked of Frames."""
    everyday: dict[Identifier, Queue] = {}
    over: dict[Identifier, tuple[Over, ...]] = {}
    requests: tuple[Identifier, ...] = ()

    # What there is ----------------------------------------------------------------------------------------

    def queues(self) -> Iterator[tuple[Identifier, Queue]]:
        """Every queue with its Frame, each Frame's newest Show now first."""
        for frame, overs in self.over.items():
            for over in overs:
                yield frame, over.queue
        yield from self.everyday.items()

    def asked_of(self) -> Iterator[tuple[Identifier, Queue]]:
        """The queues that may be asked about: not one whose place another Show now is taking."""
        for frame, overs in self.over.items():
            yield frame, overs[0].queue
        yield from self.everyday.items()

    def queue(self, queue_id: QueueId) -> tuple[Identifier, Queue] | None:
        return next((each for each in self.queues() if each[1].id == queue_id), None)

    def show_now(self, queue_id: QueueId) -> ShowNow | None:
        """The Show now the queue is of."""
        return next((over.ask for overs in self.over.values() for over in overs if over.queue.id == queue_id), None)

    def scene(self, queue: Queue, everyday: Scene) -> Scene:
        ask = self.show_now(queue.id)
        return everyday if ask is None else ask.scene

    def on_top(self, frame: Identifier, ready: Collection[ItemId]) -> Queue | None:
        """The queue the Frame shows; `ready`: the items that can be shown."""
        return next((over.queue for over in self.over.get(frame, ())
                     if _can_show(over.queue, ready)), self.everyday.get(frame))

    def next_end(self) -> float | None:
        """When the next Show now ends by itself."""
        return min((over.ask.until for overs in self.over.values() for over in overs if over.ask.until is not None), default=None)

    # How it changes ---------------------------------------------------------------------------------------

    def changed(self, queue_id: QueueId, change: Callable[[Queue], Queue]) -> Self:
        """One queue as `change` makes it; the rest as they are."""
        def made(queue: Queue) -> Queue:
            return change(queue) if queue.id == queue_id else queue
        return self.model_copy(update={
            "everyday": {frame: made(queue) for frame, queue in self.everyday.items()},
            "over": {frame: tuple(over.model_copy(update={"queue": made(over.queue)}) for over in overs)
                     for frame, overs in self.over.items()}})

    def for_frames(self, frames: Collection[Identifier], never: Collection[str]) -> Self:
        """An everyday queue for each of the Node's Frames, no queue for any other, and no photo of `never`."""
        programme = self.model_copy(update={
            "everyday": {frame: self.everyday.get(frame, Queue(id=f"everyday.{frame}")) for frame in frames},
            "over": {frame: overs for frame, overs in self.over.items() if frame in frames}})
        for _, queue in self.queues():
            programme = programme.changed(queue.id, lambda held: without(held, never))
        return programme

    def showing_now(self, ask: ShowNow, new_id: NewId, ready: Collection[ItemId]) -> Self:
        """`ask` on its Frames, in place of any other Show now there, as soon as it can."""
        which = new_id()
        return self.model_copy(update={"over": {**self.over, **{
            frame: (Over(ask=ask, queue=Queue(id=f"now.{which}.{frame}")), *(
                [over for over in self.over.get(frame, ()) if _can_show(over.queue, ready)][:1]))
            for frame in ask.frames}}})

    def taken_over(self, ready: Collection[ItemId], barren: Collection[QueueId]) -> Self:
        """Without a Show now whose place the newest has taken: it can be shown, or nothing of it suits."""
        over = {frame: overs[:1] if overs[0].queue.id in barren or _can_show(overs[0].queue, ready)
                else overs for frame, overs in self.over.items()}
        return self if over == self.over else self.model_copy(update={"over": over})

    def back_to_normal(self, frames: Collection[Identifier]) -> Self:
        return self.model_copy(update={"over": {frame: overs for frame, overs in self.over.items() if frame not in frames}})

    def ended(self, now: float) -> Self:
        """Without the Show nows that were to end by `now`. One that ends takes along what it was replacing."""
        over = {}
        for frame, overs in self.over.items():
            if overs[0].ask.until is None or overs[0].ask.until > now:
                over[frame] = tuple(each for each in overs if each.ask.until is None or each.ask.until > now)
        return self if over == self.over else self.model_copy(update={"over": over})

    def heard(self, request: Identifier) -> Self:
        return self.model_copy(update={"requests": (*self.requests, request)[-REQUESTS_KEPT:]})

    def up(self, item: ItemId, hopeless: Collection[ItemId], coming: Collection[ItemId] = ()) -> Self:
        """A Frame shows `item` now."""
        for _, queue in self.queues():
            if any(each.id == item for each in queue.items()):
                return self.changed(queue.id, lambda held: started(held, item, hopeless=hopeless, coming=coming))
        return self

    # Picks, shared among the Frames -----------------------------------------------------------------------

    def not_to_pick(self, queue: Queue, choice: str) -> set[str]:
        """The photos a pick for `queue` leaves out: what it holds for this choice or was asked for (one it holds
        for another may be found again, and is then judged anew), and what the other Frames hold. One with nothing
        of its choice is lent a pick that waits for another Frame with more than one thing to show."""
        lends = not has(queue, choice)
        held = {item.show for item in queue.items() if item.choice in (None, choice)}
        for other in self._beside(queue.id):
            may_go = other.waiting if lends and len(other.to_show()) > 1 else ()
            held |= {item.show for item in other.to_show() if item not in may_go or item.choice is None}
        return held

    def not_picked(self, show: str) -> Self:
        """No pick of it waits any more: it cannot be shown after all."""
        programme = self
        for _, queue in self.queues():
            programme = programme.changed(queue.id, lambda held: lent(held, show))
        return programme

    def picked(self, queue_id: QueueId, item: Item) -> Self:
        """`item` picked for the queue, and for no other Frame."""
        programme = self.changed(queue_id, lambda queue: picked(queue, item))
        for other in self._beside(queue_id):
            programme = programme.changed(other.id, lambda queue: lent(queue, item.show))
        return programme

    def _beside(self, queue_id: QueueId) -> list[Queue]:
        """The other Frames' queues of the same kind: a Show now takes photos whatever the queue it covers holds."""
        if self.show_now(queue_id) is None:
            return [queue for queue in self.everyday.values() if queue.id != queue_id]
        own = next(frame for frame, queue in self.queues() if queue.id == queue_id)
        return [overs[0].queue for frame, overs in self.over.items() if frame != own]


def _can_show(queue: Queue, ready: Collection[ItemId]) -> bool:
    return any(item.id in ready for item in queue.to_show())


__all__ = ["Over", "Programme"]
