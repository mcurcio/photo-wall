"""The Node's queues with what was made of each item (decision 0067): which items can be shown, which are still to
be made, and what the Player and whoever asks are told of them. Pure."""
from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Final, Self

from appliance.content.programme import Programme
from appliance.content.queue.model import TOPS_UP_BELOW, Item, Queue
from central.photo_library.own_show import OwnShowSetup, Scene
from contracts.identifiers import Identifier
from contracts.models import Model, PhotoCrop, Variant
from contracts.node_queue import (
    AHEAD,
    FrameQueue,
    ItemId,
    ItemView,
    NodeQueues,
    Picks,
    QueueView,
    ReadyItem,
    ShownNow,
    Why,
)

SHOWN_FILES: Final = 4
"""How many of the last shown keep their file: what a Node goes round while the library is away."""




class Made(Model):
    """An item's file, and where the Node crops it; `shape`: what it was cropped by (choosing `shape_of`)."""
    variant: Variant
    crop: PhotoCrop
    shape: str


class CannotBe(Model):
    """Nothing can be made of the item."""
    why: Why


class Shelf(Model):
    programme: Programme = Programme()
    made: dict[ItemId, Made | CannotBe] = {}

    # What there is ----------------------------------------------------------------------------------------

    def ready(self) -> set[ItemId]:
        return {item for item, made in self.made.items() if isinstance(made, Made)}

    def hopeless(self) -> set[ItemId]:
        return {item for item, made in self.made.items() if isinstance(made, CannotBe)}

    def files(self) -> frozenset[str]:
        return frozenset(made.variant.sha256 for made in self.made.values() if isinstance(made, Made))

    def soon(self, queue: Queue) -> tuple[Item, ...]:
        """The next AHEAD that can be shown or may yet be: what is made ready."""
        hopeless = self.hopeless()
        return tuple(item for item in queue.waiting if item.id not in hopeless)[:AHEAD]

    def ahead(self, queue: Queue) -> tuple[Item, ...]:
        """The next AHEAD that are ready: what the Player is told. While the library is away they reach past those
        that cannot be made now."""
        ready = self.ready()
        return tuple(item for item in queue.waiting if item.id in ready)[:AHEAD]

    def next_to_make(self, queue: Queue, shape: str) -> Item | None:
        """The first with no file: one asked for, one that waited too far back to keep its file, or one whose file
        was lost. Also one asked for that was cropped for a Frame of another shape; a pick of the Node's is then
        replaced by another."""
        def is_made(item: Item) -> bool:
            made = self.made.get(item.id)
            return isinstance(made, Made) and (item.choice is not None or made.shape == shape)
        return next((item for item in self.soon(queue) if not is_made(item)), None)

    # How it changes ---------------------------------------------------------------------------------------

    def with_programme(self, programme: Programme) -> Self:
        """Another programme. A file is kept of what is up, the next AHEAD ready and the last few shown, and no more:
        Content's memory holds them all."""
        kept: set[ItemId] = set()
        for _, queue in programme.queues():
            kept |= {item.id for item in (*queue.shown[-SHOWN_FILES:], *(() if queue.up is None else (queue.up,)), *self.ahead(queue))}
            kept |= {item.id for item in queue.waiting} & self.hopeless()
        return self.model_copy(update={"programme": programme,
                                       "made": {item: made for item, made in self.made.items() if item in kept}})

    def with_made(self, made: Mapping[ItemId, Made | CannotBe]) -> Self:
        return self.model_copy(update={"made": {**self.made, **made}})

    def with_files(self, exists: Callable[[str], bool]) -> Self:
        """What is left once some files are not there: those are made again."""
        return self.model_copy(update={"made": {item: each for item, each in self.made.items()
                                                if isinstance(each, CannotBe) or exists(each.variant.sha256)}})

    # What is said of it -----------------------------------------------------------------------------------

    def stated(self, setup: OwnShowSetup) -> NodeQueues:
        """For the Player: of each Frame the queue on top, as far as it is ready."""
        queues = []
        for frame in setup.frames:
            queue = self.programme.on_top(frame.binding.frame_id, self.ready())
            if queue is not None and (stated := self._stated(queue, self.programme.scene(queue, setup.scene()), frame.binding.output_id)):
                queues.append(stated)
        return NodeQueues(player_id=setup.player_id, bindings=tuple(frame.binding for frame in setup.frames),
                          queues=tuple(queues))

    def _stated(self, queue: Queue, scene: Scene, output: Identifier) -> FrameQueue | None:
        def ready(items: Iterable[Item]) -> tuple[ReadyItem, ...]:
            return tuple(ReadyItem(id=item.id, variant=made.variant, crop=item.crop or made.crop,
                                   seconds=item.stays or scene.seconds)
                         for item in items if isinstance(made := self.made.get(item.id), Made))
        up, items = ready(() if queue.up is None else (queue.up,)), ready(self.ahead(queue))
        if not (up or items):
            return None
        return FrameQueue(output_id=output, up=up[0] if up else None, items=items,
                          lead=min(scene.lead, *(item.seconds for item in (*up, *items))))

    def view(self, queue: Queue, frame: Identifier, everyday: Scene, *, picks: Picks, on_screen: bool) -> QueueView:
        """For whoever asks."""
        ask = self.programme.show_now(queue.id)
        on_top = self.programme.on_top(frame, self.ready())
        return QueueView(id=queue.id, frame_id=frame, on_top=on_top is not None and on_top.id == queue.id, on_screen=on_screen,
                         version=queue.version, seconds=self.programme.scene(queue, everyday).seconds,
                         tops_up_below=TOPS_UP_BELOW, picks=picks,
                         show_now=None if ask is None else ShownNow(request=ask.request, by=ask.by, until=ask.until),
                         up=None if queue.up is None else self._viewed(queue.up, ()),
                         items=tuple(self._viewed(item, self.soon(queue)) for item in queue.waiting))

    def _viewed(self, item: Item, soon: Collection[Item]) -> ItemView:
        """An item's crop is said only where somebody asked for one: what an asker hands back stands for good, and the
        Node's own follows the Frame's shape."""
        made = self.made.get(item.id)
        return ItemView(
            id=item.id, show=item.show, stays=item.stays, added_by=item.added_by,
            crop=item.crop,
            ready="yes" if isinstance(made, Made) else "cannot" if made is not None else "working" if item in soon else "waiting",
            why=made.why if isinstance(made, CannotBe) else None)


__all__ = ["CannotBe", "Made", "Shelf"]
