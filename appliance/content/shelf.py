"""The Node's queues with what was made of each item (decision 0067): which items can be shown, which are still to
be made, and what the Player and whoever asks are told of them. Pure."""
from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Final, Self

from appliance.content.programme import Programme
from appliance.content.queue.model import TOPS_UP_BELOW, Item, Queue
from central.photo_library.model import LibraryAsset
from central.photo_library.own_show import OwnShowSetup, Scene
from contracts.identifiers import Identifier
from contracts.models import Model, PhotoCrop, Variant
from contracts.node_queue import (
    AHEAD,
    SECONDS_MIN,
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
CLIPS_TOLD: Final = 2
"""The Player is told of no more clips ahead than this: it holds what it is told of in memory, and a clip can be as
large as a dozen photos. Whatever lies past them it is told of, so a clip it cannot fetch never holds up a photo."""


class Made(Model):
    """An item's file, and where the Node crops it; `shape`: what it was cropped by (choosing `shape_of`). `video`:
    the file is a clip, which whoever made it keeps, made from this."""
    variant: Variant
    crop: PhotoCrop
    shape: str
    video: LibraryAsset | None = None


class Coming(Model):
    """An item whose clip is still to be made, which takes minutes: everything else goes on without it."""
    video: LibraryAsset
    crop: PhotoCrop
    shape: str

    def made(self, clip: Variant) -> Made:
        return Made(variant=clip, crop=self.crop, shape=self.shape, video=self.video)


class CannotBe(Model):
    """Nothing can be made of the item."""
    why: Why


class Shelf(Model):
    programme: Programme = Programme()
    made: dict[ItemId, Made | Coming | CannotBe] = {}

    # What there is ----------------------------------------------------------------------------------------

    def ready(self) -> set[ItemId]:
        return {item for item, made in self.made.items() if isinstance(made, Made)}

    def hopeless(self) -> set[ItemId]:
        return {item for item, made in self.made.items() if isinstance(made, CannotBe)}

    def coming(self) -> set[ItemId]:
        return {item for item, made in self.made.items() if isinstance(made, Coming)}

    def files(self) -> frozenset[str]:
        """The pictures kept here."""
        return frozenset(made.variant.sha256 for made in self.made.values() if isinstance(made, Made) and made.video is None)

    def held(self) -> int:
        """How many photos and videos there are to show."""
        return len({made.variant.sha256 for made in self.made.values() if isinstance(made, Made)})

    def next_coming(self, queue: Queue, choice: str, resting: Callable[[LibraryAsset, bool], bool]) -> LibraryAsset | None:
        """The first video whose clip is wanted, and not in `resting`; not one that was picked for another choice, nor
        one with AHEAD clips made in front of it: a media service keeps only so many."""
        ready = 0
        for item in queue.waiting:
            made = self.made.get(item.id)
            if isinstance(made, Coming) and item.choice in (None, choice) and not resting(
                    made.video, item.choice is not None):
                return made.video
            ready += isinstance(made, Made) and made.video is not None
            if ready >= AHEAD:
                break
        return None

    def clips_waiting(self) -> dict[ItemId, Made | Coming]:
        """The items that wait for their turn with a clip, or for one."""
        waiting = {item.id for _, queue in self.programme.queues() for item in queue.waiting}
        return {item: made for item, made in self.made.items()
                if item in waiting and isinstance(made, Made | Coming) and made.video is not None}

    def clips_spare(self, queue: Queue) -> set[ItemId]:
        """The clips that are ready behind the first CLIPS_TOLD."""
        return {item.id for item in queue.waiting
                if isinstance(made := self.made.get(item.id), Made) and made.video is not None} - {
                    item.id for item in self._first_clips(queue)}

    def _first_clips(self, queue: Queue) -> list[Item]:
        return [item for item in queue.waiting
                if isinstance(made := self.made.get(item.id), Made) and made.video is not None][:CLIPS_TOLD]

    def no_help(self, queue: Queue) -> set[ItemId]:
        """What waits and cannot be counted on to follow: nothing is made of it, or not yet, or the Player is not told."""
        return self.hopeless() | self.coming() | self.clips_spare(queue)

    def soon(self, queue: Queue) -> tuple[Item, ...]:
        """The next AHEAD that can be shown or may yet be: what is made ready. Videos that wait for their clips, and
        clips past the first few, take no photo's place."""
        others = self.no_help(queue)
        return tuple(item for item in queue.waiting if item.id not in others)[:AHEAD]

    def ahead(self, queue: Queue) -> tuple[Item, ...]:
        """The next AHEAD that are ready: what the Player is told. While the library is away they reach past those
        that cannot be made now."""
        ready = self.ready() - self.clips_spare(queue)
        return tuple(item for item in queue.waiting if item.id in ready)[:AHEAD]

    def next_to_make(self, queue: Queue, shape: str) -> Item | None:
        """The first with no file: one asked for, one that waited too far back to keep its file, or one whose file
        was lost. Also one asked for that was cropped for a Frame of another shape; a pick of the Node's is then
        replaced by another."""
        def is_made(item: Item) -> bool:
            made = self.made.get(item.id)
            return isinstance(made, Made | Coming) and (item.choice is not None or made.shape == shape)
        asked_for = {item.id for item in self.soon(queue)} | self.clips_waiting().keys()
        return next((item for item in queue.waiting if item.id in asked_for and not is_made(item)), None)

    # How it changes ---------------------------------------------------------------------------------------

    def with_programme(self, programme: Programme) -> Self:
        """Another programme. A file is kept of what is up, the next AHEAD ready and the last few shown, and no more:
        Content's memory holds them all."""
        kept: set[ItemId] = set()
        for _, queue in programme.queues():
            kept |= {item.id for item in (*queue.shown[-SHOWN_FILES:], *(() if queue.up is None else (queue.up,)), *self.ahead(queue))}
            kept |= {item.id for item in queue.waiting} & self.no_help(queue)
        return self.model_copy(update={"programme": programme,
                                       "made": {item: made for item, made in self.made.items() if item in kept}})

    def with_made(self, made: Mapping[ItemId, Made | Coming | CannotBe]) -> Self:
        return self.model_copy(update={"made": {**self.made, **made}})

    def with_clip(self, video: LibraryAsset, clip: Variant) -> Self:
        """Every item that waited for the video's clip has it."""
        return self.with_made({item: made.made(clip) for item, made in self.made.items()
                               if isinstance(made, Coming) and made.video == video})

    def without_clip(self, clip: Variant) -> Self:
        """Whoever made it keeps it no more: the items that still wait for their turn wait for it to be made again."""
        return self._clips_asked_again(lambda made: made.variant.key == clip.key)

    def without_clips(self) -> Self:
        """As `without_clip`, of every clip."""
        return self._clips_asked_again(lambda _: True)

    def _clips_asked_again(self, lost: Callable[[Made], bool]) -> Self:
        return self.with_made({item: Coming(video=made.video, crop=made.crop, shape=made.shape)
                               for item, made in self.clips_waiting().items() if isinstance(made, Made)
                               and made.video is not None and lost(made)})

    def tried_again(self) -> Self:
        """Nothing is hopeless any more: what stood in the way may be gone."""
        return self.model_copy(update={"made": {item: made for item, made in self.made.items() if not isinstance(made, CannotBe)}})

    def with_files(self, exists: Callable[[str], bool]) -> Self:
        """What is left once some files are not there: those are made again."""
        return self.model_copy(update={"made": {item: each for item, each in self.made.items()
                                                if not isinstance(each, Made) or each.video is not None
                                                or exists(each.variant.sha256)}})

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
                                   seconds=item.stays or (scene.seconds if (plays := made.variant.duration) is None
                                                          else whole_turn(plays)))
                         for item in items if isinstance(made := self.made.get(item.id), Made))
        up, items = ready(() if queue.up is None else (queue.up,)), ready(self.ahead(queue))
        if not (up or items):
            return None
        return FrameQueue(output_id=output, up=up[0] if up else None, items=items,
                          lead=min(scene.lead, *(item.longest_lead for item in (*up, *items))))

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
            ready="yes" if isinstance(made, Made) else "cannot" if isinstance(made, CannotBe)
                  else "working" if made is not None or item in soon else "waiting",
            why=made.why if isinstance(made, CannotBe) else None,
            plays=made.video.duration if isinstance(made, Made | Coming) and made.video is not None else None)


def whole_turn(plays: float) -> float:
    """How long a video stays with no time of its own: once through, or as often as the shortest turn needs."""
    return plays * max(1, math.ceil(SECONDS_MIN / plays))


__all__ = ["CannotBe", "Coming", "Made", "Shelf"]
