"""What each Frame of the Node shows: its everyday queue, or a Show now's over it (decision 0067). Pure.

A Show now takes a Frame once it has something ready for it, so a Frame never goes dark while the library is
asked. The queue beneath rests: nothing of it is lost, and it takes up again with the picture it was showing."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from typing import Self

from appliance.content.queue.model import (
    REQUESTS_KEPT,
    Item,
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


class Programme(Model):
    """By Frame: `everyday`, and `over`, the queues of the Show now `now`. `requests`: the last asked of Frames."""
    everyday: dict[Identifier, Queue] = {}
    now: ShowNow | None = None
    over: dict[Identifier, Queue] = {}
    requests: tuple[Identifier, ...] = ()

    def queues(self) -> Iterator[tuple[Identifier, Queue]]:
        """Every queue with its Frame, a Show now's first."""
        yield from self.over.items()
        yield from self.everyday.items()

    def queue(self, queue_id: QueueId) -> tuple[Identifier, Queue] | None:
        return next((each for each in self.queues() if each[1].id == queue_id), None)

    def on_top(self, frame: Identifier, ready: Collection[ItemId]) -> Queue | None:
        """The queue the Frame shows; `ready`: the items that can be shown."""
        over = self.over.get(frame)
        if over is not None and any(item.id in ready for item in over.to_show()):
            return over
        return self.everyday.get(frame)

    def changed(self, queue_id: QueueId, change: Callable[[Queue], Queue]) -> Self:
        """One queue as `change` makes it; the rest as they are."""
        def made(queues: Mapping[Identifier, Queue]) -> dict[Identifier, Queue]:
            return {frame: change(queue) if queue.id == queue_id else queue for frame, queue in queues.items()}
        return self.model_copy(update={"everyday": made(self.everyday), "over": made(self.over)})

    def for_frames(self, frames: Collection[Identifier], never: Collection[str]) -> Self:
        """An everyday queue for each of the Node's Frames, no queue for any other, and no photo of `never`."""
        return self.model_copy(update={
            "everyday": {frame: without(self.everyday.get(frame, Queue(id=f"everyday.{frame}")), never) for frame in frames},
            "over": {frame: without(queue, never) for frame, queue in self.over.items() if frame in frames}})

    def showing_now(self, ask: ShowNow) -> Self:
        """`ask` in place of any other Show now."""
        return self.model_copy(update={"now": ask, "over": {frame: Queue(id=f"now.{frame}") for frame in ask.frames}})

    def back_to_normal(self, frames: Collection[Identifier]) -> Self:
        over = {frame: queue for frame, queue in self.over.items() if frame not in frames}
        return self.model_copy(update={"over": over, "now": self.now if over else None})

    def scene(self, queue: Queue, everyday: Scene) -> Scene:
        return self.now.scene if self.now is not None and self._beside(queue) is self.over else everyday

    def heard(self, request: Identifier) -> Self:
        return self.model_copy(update={"requests": (*self.requests, request)[-REQUESTS_KEPT:]})

    def not_to_pick(self, queue: Queue, choice: str) -> set[str]:
        """The photos a pick for `queue` leaves out: what it holds for this choice or was asked for (one it holds
        for another may be found again, and is then judged anew), and what the other Frames hold. One with nothing
        of its choice is lent a pick that waits for another Frame with more than one thing to show."""
        lent = not has(queue, choice)
        held = {item.show for item in queue.items() if item.choice in (None, choice)}
        for other in self._beside(queue).values():
            if other.id != queue.id:
                may_go = other.waiting if lent and len(other.to_show()) > 1 else ()
                held |= {item.show for item in other.to_show() if item not in may_go or item.choice is None}
        return held

    def picked(self, queue_id: QueueId, item: Item) -> Self:
        """`item` picked for the queue, and for no other Frame."""
        found = self.queue(queue_id)
        if found is None:
            return self
        programme = self.changed(queue_id, lambda queue: picked(queue, item))
        for other in self._beside(found[1]).values():
            if other.id != queue_id:
                programme = programme.changed(other.id, lambda queue: lent(queue, item.show))
        return programme

    def _beside(self, queue: Queue) -> Mapping[Identifier, Queue]:
        """The queues shown at the same time as this one: a Show now and what it covers never are."""
        return self.over if any(each.id == queue.id for each in self.over.values()) else self.everyday

    def up(self, item: ItemId, hopeless: Collection[ItemId]) -> Self:
        """A Frame shows `item` now."""
        for _, queue in self.queues():
            if any(each.id == item for each in queue.items()):
                return self.changed(queue.id, lambda held: started(held, item, hopeless=hopeless))
        return self


__all__ = ["Programme"]
