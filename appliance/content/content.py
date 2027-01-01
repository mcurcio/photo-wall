"""Content, the Node's own programme of photos (decisions 0063 and 0067). It holds what Central set it up with,
keeps each queue full, makes ready what others put there, answers what is asked of the queues, and states to the
Player what each Frame shows next.

It looks again when something is asked of it and when a Frame's photo changes; only a look that failed, or found
nothing, is tried again after a while, each time a longer one. Everything here runs on one event loop. What it
states it has first kept on disk, so a restart states the same again."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import Callable, Mapping
from typing import Final, Literal, Protocol

from appliance.content.choosing.finding import (
    CannotShow,
    Chosen,
    PhotoLibrary,
    choice_of,
    choose_asked,
    find,
    shape_of,
)
from appliance.content.files import ContentFiles
from appliance.content.making.making import CannotMake, Copies, Maker, from_the_preview
from appliance.content.programme import Programme
from appliance.content.queue.edit import EditRefused, edited
from appliance.content.queue.model import (
    Item,
    NewId,
    Queue,
    has,
    only_picks,
    settled,
    shown_again,
    skipped,
    wants,
)
from appliance.content.shelf import CannotBe, Made, Shelf
from central.photo_library.model import (
    ConnectionSecret,
    KeyRejected,
    LibraryAsset,
    UnexpectedAnswer,
)
from central.photo_library.own_show import (
    OwnFrame,
    OwnShowSetup,
    Scene,
    ShowNow,
    decode_own_setup,
    setup_digest,
)
from central.photo_library.rendition import FrameNeed
from contracts.identifiers import Identifier
from contracts.models import Variant
from contracts.node_queue import (
    Done,
    Edited,
    EditQueue,
    ItemId,
    NodeQueues,
    OnFrames,
    Picks,
    QueueId,
    QueuesView,
    QueueView,
    Refused,
)
from contracts.own_show import ContentState, ContentStatus
from contracts.time import Clock
from media.library_client import ChosenItemGone, LibraryUnavailable
from media.models import MediaError

log = logging.getLogger(__name__)

ASKS_A_LOOK: Final = 4
"""How many times one look asks Immich for one queue before it waits: few photos may have its Frame's shape."""
AGAIN: Final[tuple[float, ...]] = (5, 15, 60, 300, 900)
"""Seconds before it tries again, after one failure, two, and so on."""


class Library(PhotoLibrary, Copies, Protocol):
    """Immich, as Content uses it."""


class _Overtaken(Exception):
    """What is being looked for is not wanted any more."""


class Content:
    """`library`: opens Immich with a setup's connection. `state`: called with everything it states, after
    each change."""

    def __init__(self, files: ContentFiles, library: Callable[[ConnectionSecret], Library],
                 state: Callable[[NodeQueues | None, ContentStatus], None], *, clock: Clock,
                 make: Maker = from_the_preview, new_id: NewId = lambda: secrets.token_hex(6)) -> None:
        self._files, self._open, self._state, self._clock = files, library, state, clock
        self._make, self._new_id = make, new_id
        self._setup, self._digest = files.setup()
        self._shelf = Shelf()
        if self._setup is not None:                 # the two files may be of two moments
            shelf = files.shelf()
            self._shelf = shelf.with_programme(_for(shelf.programme, self._setup))
        self._up: Mapping[Identifier, ItemId] = {}
        self._away: Literal["unreachable", "refused"] | None = None
        self._barren: set[QueueId] = set()
        self._failures = 0
        self._changed = asyncio.Event()
        self._making: asyncio.Future[tuple[Variant, bytes]] | None = None
        self._wish = object()                       # another one with each setup, and each Show now begun or over

    @property
    def status(self) -> ContentStatus:
        ready = self._shelf.ready()
        if self._setup is None:
            return ContentStatus(setup=self._digest)
        everyday = self._shelf.programme.everyday.values()
        state: ContentState = "looking"
        if self._away is not None:
            state = self._away
        elif any(queue.id in self._barren for queue in everyday):
            state = "none-found"
        elif all(any(item.id in ready for item in queue.to_show()) for queue in everyday):
            state = "holding"
        return ContentStatus(setup=self._digest, state=state, photos=len(self._shelf.files()))

    # Asked by Central ---------------------------------------------------------------------------------------

    def take(self, raw: bytes) -> ContentStatus:
        """A setup of Central's (ValueError for one this release cannot read: the one held stays)."""
        setup, before = decode_own_setup(raw), self._setup
        self._files.keep_setup(raw)
        self._setup, self._digest = setup, setup_digest(raw)
        programme = Programme()
        if setup is not None:
            programme = self._shelf.programme
            if before is not None and _library_of(before) != _library_of(setup):
                programme = Programme(everyday={frame: only_picks(queue) for frame, queue in programme.everyday.items()})
            programme = _for(programme, setup)
        self._wish_again(programme)
        return self.status

    # Asked by anyone ----------------------------------------------------------------------------------------

    def queues(self) -> QueuesView:
        if self._setup is None:
            return QueuesView()
        everyday = self._setup.scene()
        return QueuesView(queues=tuple(self._view(frame, queue, everyday) for frame, queue in self._shelf.programme.asked_of()))

    def edit(self, ask: EditQueue) -> Edited | Refused:
        """Every change of the edit, or none. What it adds is made ready after the answer."""
        found = next((each for each in self._shelf.programme.asked_of() if each[1].id == ask.queue), None)
        if found is None or self._setup is None:
            return Refused(reason="unknown-queue")
        frame, queue = found
        everyday = self._setup.scene()
        try:
            now, added = edited(queue, ask, never=self._setup.never, new_id=self._new_id)
        except EditRefused as refused:
            return Refused(reason=refused.reason, change=refused.change, about=refused.about,
                           queue=self._view(frame, queue, everyday))
        if now != queue:
            self._put_programme(self._shelf.programme.changed(queue.id, lambda _: now))
            self._look_again()
        return Edited(added=added, queue=self._view(frame, now, everyday))

    def skip(self, ask: OnFrames) -> Done | Refused:
        """On each of the Frames, or none: what is up is over, and the next comes at once."""
        programme, ready = self._shelf.programme, self._shelf.ready()
        if ask.request in programme.requests:
            return Done()
        if (unknown := self._unknown(ask.frames)) is not None:
            return unknown
        for frame in ask.frames:
            queue = programme.on_top(frame, ready)
            if queue is None or not self._is_on_screen(queue):
                return Refused(reason="nothing-on-screen", about=frame)
            if not self._shelf.ahead(queue):
                return Refused(reason="nothing-next", about=frame)
            programme = programme.changed(queue.id, skipped)
        self._put_programme(programme.heard(ask.request))
        self._look_again()
        return Done()

    def show_now(self, ask: ShowNow) -> Done | Refused:
        """Another Scene over what the Frames show, in place of any other Show now there."""
        if ask.request in self._shelf.programme.requests:
            return Done()
        if self._setup is None or ask.scene.query.connection_ref != self._setup.library.connection_ref:
            return Refused(reason="no-source")
        if (unknown := self._unknown(ask.frames)) is not None:
            return unknown
        if ask.until is not None and ask.until <= self._clock.utc():
            return Refused(reason="already-over")
        self._wish_again(self._shelf.programme.showing_now(ask, self._new_id, self._shelf.ready()).heard(ask.request))
        return Done()

    def back_to_normal(self, ask: OnFrames) -> Done | Refused:
        """The Frames show their everyday queue again, from the picture that was up."""
        if ask.request in self._shelf.programme.requests:
            return Done()
        if (unknown := self._unknown(ask.frames)) is not None:
            return unknown
        self._wish_again(self._shelf.programme.back_to_normal(ask.frames).heard(ask.request))
        return Done()

    def _unknown(self, frames: tuple[Identifier, ...]) -> Refused | None:
        unknown = next((frame for frame in frames if frame not in self._shelf.programme.everyday), None)
        return None if unknown is None else Refused(reason="unknown-frame", about=unknown)

    def _view(self, frame: Identifier, queue: Queue, everyday: Scene) -> QueueView:
        return self._shelf.view(queue, frame, everyday, picks=self._picks(queue), on_screen=self._is_on_screen(queue))

    def _is_on_screen(self, queue: Queue) -> bool:
        """By the Player's own word: Central's plan may be over the queue."""
        return queue.up is not None and queue.up.id in self._up.values()

    def _picks(self, queue: Queue) -> Picks:
        return self._away or ("none-found" if queue.id in self._barren else "fine")

    # Asked by the Player ------------------------------------------------------------------------------------

    def photo(self, path: str) -> bytes | None:
        """The JPEG of the held photo at `path`."""
        return next((self._files.photo(made.variant.sha256) for made in self._shelf.made.values()
                     if isinstance(made, Made) and made.variant.path == path), None)

    def presents(self, up: Mapping[Identifier, ItemId]) -> None:
        """What the Player says is up now of the queues: Output to item. Only a change counts: one that was
        skipped stays up until the next can be drawn."""
        before, self._up = self._up, dict(up)
        programme = self._shelf.programme
        for output, item in self._up.items():
            if before.get(output) != item:
                programme = programme.up(item, self._shelf.hopeless())
        if programme != self._shelf.programme:
            self._put_programme(programme)
            if self._away is not None and self._setup is not None:
                self._go_round(self._setup)             # at once: an ask of a library that is away can take long
            self._look_again()

    # Looking ------------------------------------------------------------------------------------------------

    async def run(self) -> None:
        """For as long as the program runs."""
        self._put(self._shelf)
        while True:
            self._changed.clear()
            self._end_show_nows()
            setup = self._setup
            waits = [] if setup is None or await self._look(setup) else [AGAIN[min(self._failures, len(AGAIN)) - 1]]
            if (ends := self._shelf.programme.next_end()) is not None:
                waits.append(max(0., ends - self._clock.utc()))
            try:
                async with asyncio.timeout(min(waits, default=None)):
                    await self._changed.wait()
            except TimeoutError:
                pass

    def _end_show_nows(self) -> None:
        programme = self._shelf.programme.ended(self._clock.utc())
        if programme != self._shelf.programme:
            self._wish_again(programme)

    async def _look(self, setup: OwnShowSetup) -> bool:
        """Make ready what was asked for, then fill every queue: each Frame's first photo before any Frame's
        second, a Show now's before what it covers. False: something is still wanted, and nothing but time can
        bring it."""
        if self._is_full(setup):
            self._go_round(setup)
            return True
        looks, away, barren = _Looks(self, setup, self._open(setup.library.secret()), self._wish), None, set[QueueId]()
        try:
            queues = [(frame, queue.id) for frame, queue in self._shelf.programme.queues()]
            for first in (True, False):
                for frame, queue_id in queues:
                    if queue_id not in barren and not await looks.fill(frame, queue_id, first=first):
                        barren.add(queue_id)
        except _Overtaken:
            return True                                 # something else is wanted, and is looked for next
        except LibraryUnavailable as error:
            away = "refused" if _refused(error) else "unreachable"
        except MediaError as error:
            away = "refused" if error.status == "permission" else "unreachable"
        finally:
            await looks.library.close()
        if self._wish is not looks.wish:
            return True
        if (away, barren) != (self._away, self._barren):
            log.info("content: %s", away or ("none found" if barren else "found"))
            self._away, self._barren = away, barren if away is None else self._barren
            self._put(self._shelf)
        self._go_round(setup)
        full = away is None and not barren and self._is_full(setup)
        self._failures = 0 if full else self._failures + 1
        return full

    def _is_full(self, setup: OwnShowSetup) -> bool:
        return not any(wants(queue, self._choice(setup, frame, queue), hopeless=self._shelf.hopeless())
                       or self._shelf.next_to_make(queue, shape_of(setup, _frame(setup, frame)))
                       for frame, queue in self._shelf.programme.queues())

    def _go_round(self, setup: OwnShowSetup) -> None:
        """Where the library brought nothing new, what was shown waits again; while it is away, what has its file."""
        shelf = self._shelf
        for frame, queue in shelf.programme.queues():
            again, repeats = shown_again(queue, self._choice(setup, frame, queue), self._new_id,
                                         among=None if self._away is None else shelf.ready())
            if repeats:
                made = {new: shelf.made[old] for new, old in repeats.items() if old in shelf.made}
                shelf = shelf.with_made(made).with_programme(shelf.programme.changed(queue.id, lambda _, again=again: again))
        if shelf != self._shelf:
            self._put(shelf)

    def _choice(self, setup: OwnShowSetup, frame: Identifier, queue: Queue) -> str:
        return choice_of(setup, self._shelf.programme.scene(queue, setup.scene()), _frame(setup, frame))

    # Keeping ------------------------------------------------------------------------------------------------

    def _wish_again(self, programme: Programme) -> None:
        """Something else is wanted: what is being looked for is dropped, and this looked for at once."""
        self._wish, self._failures, self._away, self._barren = object(), 0, None, set()
        if self._making is not None:
            self._making.cancel()
        self._put_programme(programme)
        self._look_again()

    def _look_again(self) -> None:
        self._changed.set()

    def _put_programme(self, programme: Programme) -> None:
        self._put(self._shelf.with_programme(programme))

    def _put(self, shelf: Shelf) -> None:
        """Keep, then state, then let go of what is listed no more."""
        programme = shelf.programme.taken_over(shelf.ready(), self._barren)
        if programme is not shelf.programme:
            shelf = shelf.with_programme(programme)
        self._shelf = shelf
        self._files.keep_shelf(shelf)
        self._state(None if self._setup is None else shelf.stated(self._setup), self.status)
        self._files.keep_only(shelf.files())


class _Looks:
    """One look in the library: it asks, and puts what comes in Content's queues, for as long as Content wishes for
    the same (`_Overtaken` once it does not)."""

    def __init__(self, content: Content, setup: OwnShowSetup, library: Library, wish: object) -> None:
        self._content, self._setup, self.library, self.wish = content, setup, library, wish

    async def fill(self, frame_id: Identifier, queue_id: QueueId, *, first: bool) -> bool:
        """Whether the queue has something of its choice, or asked for, to show; `first`: one is enough. Once it
        has, an ask that brings nothing new ends the look: a small source is asked once, not again and again."""
        content, setup, frame = self._content, self._setup, _frame(self._setup, frame_id)
        await self._make_next()
        scene = content._shelf.programme.scene(self._queue(queue_id), setup.scene())
        choice, asks, brought = choice_of(setup, scene, frame), 0, True

        def enough() -> bool:
            queue = self._queue(queue_id)
            return not wants(queue, choice, hopeless=content._shelf.hopeless()) or (first and has(queue, choice))

        while asks < ASKS_A_LOOK and not enough():
            asks, brought = asks + 1, False
            have = content._shelf.programme.not_to_pick(self._queue(queue_id), choice)
            try:
                async with contextlib.aclosing(find(self.library, setup, scene, frame,
                                                    now=content._clock.utc(), have=have)) as found:
                    async for each in found:
                        try:
                            variant, data = await self._made(each.asset, frame)
                        except CannotMake:
                            continue
                        self._check()
                        brought = True
                        item = Item(id=content._new_id(), show=each.show, choice=choice)
                        self._keep(item.id, each, variant, data, frame, content._shelf.programme.picked(queue_id, item))
                        await self._make_next()
                        have |= content._shelf.programme.not_to_pick(self._queue(queue_id), choice)
                        if enough():
                            break
            except ChosenItemGone:
                pass                                    # the library lost what the source names: nothing is found
            self._check()
            if not brought and has(self._queue(queue_id), choice):
                break
        suits = has(self._queue(queue_id), choice)
        if (asks and not suits) or not brought:
            content._put_programme(content._shelf.programme.changed(queue_id, lambda queue: settled(queue, choice)))
        return suits or not asks

    async def _make_next(self) -> None:
        """Everything that comes soon and is not made, of every queue: someone waits for it."""
        content = self._content
        self._check()
        while (wanted := self._next_to_make()) is not None:
            item, frame = wanted
            try:
                chosen = await choose_asked(self.library, self._setup, frame, item.show)
                variant, data = await self._made(chosen.asset, frame)
            except (CannotShow, CannotMake) as cannot:
                self._check()
                content._put(content._shelf.with_made({item.id: CannotBe(why=cannot.why)})
                             .with_programme(content._shelf.programme))
                continue
            self._check()
            self._keep(item.id, chosen, variant, data, frame, content._shelf.programme)

    async def _made(self, asset: LibraryAsset, frame: OwnFrame) -> tuple[Variant, bytes]:
        """Given up at once when something else is wished for."""
        content, looking = self._content, asyncio.current_task()
        content._making = making = asyncio.ensure_future(content._make(self.library, asset, _need(frame), self._setup.media))
        try:
            return await making
        except asyncio.CancelledError:
            if looking is not None and looking.cancelling():
                raise
            raise _Overtaken from None
        finally:
            content._making = None

    def _next_to_make(self) -> tuple[Item, OwnFrame] | None:
        shelf = self._content._shelf
        for frame_id, queue in shelf.programme.queues():
            frame = _frame(self._setup, frame_id)
            if (item := shelf.next_to_make(queue, shape_of(self._setup, frame))) is not None:
                return item, frame
        return None

    def _keep(self, item: ItemId, chosen: Chosen, variant: Variant, data: bytes, frame: OwnFrame, programme: Programme) -> None:
        content = self._content
        content._files.keep_photo(variant.sha256, data)
        made = Made(variant=variant, crop=chosen.crop, shape=shape_of(self._setup, frame))
        content._put(content._shelf.with_made({item: made}).with_programme(programme))

    def _queue(self, queue_id: QueueId) -> Queue:
        found = self._content._shelf.programme.queue(queue_id)
        if found is None:
            raise _Overtaken
        return found[1]

    def _check(self) -> None:
        if self._content._wish is not self.wish:
            raise _Overtaken


def _frame(setup: OwnShowSetup, frame_id: Identifier) -> OwnFrame:
    return next(frame for frame in setup.frames if frame.binding.frame_id == frame_id)


def _need(frame: OwnFrame) -> FrameNeed:
    width, height = frame.target.output_px
    return FrameNeed(aspect=frame.target.aspect, width=width, height=height)


def _for(programme: Programme, setup: OwnShowSetup) -> Programme:
    return programme.for_frames([frame.binding.frame_id for frame in setup.frames], setup.never)


def _library_of(setup: OwnShowSetup) -> tuple[str, str | None]:
    return setup.library.connection_ref, setup.library.bound_user


def _refused(error: LibraryUnavailable) -> bool:
    return isinstance(error.problem, KeyRejected) or (
        isinstance(error.problem, UnexpectedAnswer) and error.problem.detail == "forbidden")
