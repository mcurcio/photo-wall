"""Content's one task (decision 0063): it holds what Central asked for, keeps each Frame's queue full of
photos not shown yet, and states both. It looks again when a setup arrives and when a Frame's photo changes;
only an ask that failed, or found nothing, is tried again after a while, each time a longer one.

Everything here runs on one event loop. What it states it has first kept on disk, so a restart states the
same again."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable, Mapping
from typing import Final

from appliance.content.files import ContentFiles
from appliance.content.finding import PhotoLibrary, find
from appliance.content.queues import (
    Queues,
    choice_of,
    files_of,
    has,
    kept_for,
    not_wanted,
    presented,
    settled,
    stated,
    taken,
    wanted,
)
from central.photo_library.model import ConnectionSecret, KeyRejected, UnexpectedAnswer
from central.photo_library.own_show import OwnFrame, OwnShowSetup, decode_own_setup, setup_digest
from contracts.own_show import ContentState, ContentStatus, OwnShows
from contracts.time import Clock
from media.library_client import ChosenItemGone, LibraryUnavailable
from media.models import MediaError

log = logging.getLogger(__name__)

ASKS_A_LOOK: Final = 4
"""How many times one look asks Immich for one Frame before it waits: few photos may have its shape."""
AGAIN: Final[tuple[float, ...]] = (5, 15, 60, 300, 900)
"""Seconds before it tries again, after one failure, two, and so on."""


class Content:
    """`library`: opens Immich with a setup's connection. `state`: called with everything it states, after
    each change."""

    def __init__(self, files: ContentFiles, library: Callable[[ConnectionSecret], PhotoLibrary],
                 state: Callable[[OwnShows | None, ContentStatus], None], *, clock: Clock) -> None:
        self._files, self._open, self._state, self._clock = files, library, state, clock
        self._setup, self._digest = files.setup()
        self._queues = files.queues() if self._setup is not None else Queues()
        self._up: Mapping[str, str] = {}
        self._found: ContentState = "looking"
        self._failures = 0
        self._changed = asyncio.Event()

    @property
    def status(self) -> ContentStatus:
        photos = len(self._queues.held())
        if self._setup is None:
            return ContentStatus(setup=self._digest)
        full = all(frame.binding.output_id in self._queues.frames for frame in self._setup.frames)
        state = "holding" if full and self._found == "looking" else self._found
        return ContentStatus(setup=self._digest, state=state, photos=photos)

    def take(self, raw: bytes) -> ContentStatus:
        """A setup of Central's (ValueError for one this release cannot read: the one held stays)."""
        setup = decode_own_setup(raw)
        self._files.keep_setup(raw)
        self._setup, self._digest = setup, setup_digest(raw)
        self._found, self._failures = "looking", 0
        self._put(Queues() if setup is None else kept_for(self._queues, setup))
        self._changed.set()
        return self.status

    def photo(self, path: str) -> bytes | None:
        """The JPEG of the listed photo at `path`."""
        return next((self._files.photo(held.photo.variant.sha256) for held in self._queues.held()
                     if held.photo.variant.path == path), None)

    def presents(self, up: Mapping[str, str]) -> None:
        """What the Player says is up now of the own show: Output to asset id."""
        before, self._up = self._up, dict(up)
        after = presented(self._queues, before, self._up)
        if after != self._queues:
            self._put(after)
            self._changed.set()

    async def run(self) -> None:
        """For as long as the program runs."""
        self._put(self._queues)
        while True:
            self._changed.clear()
            setup = self._setup
            again = None if setup is None or await self._look(setup) else AGAIN[min(self._failures, len(AGAIN)) - 1]
            try:
                async with asyncio.timeout(again):
                    await self._changed.wait()
            except TimeoutError:
                pass

    async def _look(self, setup: OwnShowSetup) -> bool:
        """Fill every Frame's queue, each Frame's first photo before any Frame's second. False: something is
        still wanted, and nothing but time can bring it."""
        if not any(self._wanted(setup, frame) for frame in setup.frames):
            return True
        library = self._open(setup.library.secret())
        found: ContentState = "looking"
        try:
            suited = [frame for frame in setup.frames if await self._fill(library, setup, frame, first=True)]
            if len(suited) < len(setup.frames):
                found = "none-found"
            for frame in suited:
                await self._fill(library, setup, frame, first=False)
        except LibraryUnavailable as error:
            found = "refused" if _refused(error) else "unreachable"
        except MediaError as error:
            found = "refused" if error.status == "permission" else "unreachable"
        except ChosenItemGone:
            found = "none-found"
        finally:
            await library.close()
        if self._setup is not setup:
            return True                      # another setup came meanwhile, and is looked at next
        if found != self._found:
            log.info("content: %s", found)
            self._found = found
            self._put(self._queues)
        full = found == "looking" and not any(self._wanted(setup, frame) for frame in setup.frames)
        self._failures = 0 if full else self._failures + 1
        return full

    async def _fill(self, library: PhotoLibrary, setup: OwnShowSetup, frame: OwnFrame, *, first: bool) -> bool:
        """Whether the Frame has a photo picked for it as it is now; `first`: one is enough. Once it has one,
        an ask that brings nothing new ends the look: a small source is asked once, not again and again.
        Another setup that came meanwhile ends it too, whatever this one found."""
        output, choice = frame.binding.output_id, choice_of(setup, frame)
        asks = 0
        while self._wanted(setup, frame) and asks < ASKS_A_LOOK and not (first and has(self._queues, output, choice)):
            asks += 1
            have = not_wanted(self._queues, output, choice, up=self._up.values())
            brought = False
            async with contextlib.aclosing(find(library, setup, frame, now=self._clock.utc(), have=have)) as found:
                async for new, data in found:
                    if self._setup is not setup:
                        return True
                    brought = True
                    self._files.keep_photo(new, data)
                    self._put(taken(self._queues, output, new, up=self._up.get(output)))
                    have |= not_wanted(self._queues, output, choice, up=self._up.values())
                    if first or not self._wanted(setup, frame):
                        break
            if self._setup is not setup:
                return True
            if not brought and has(self._queues, output, choice):
                break
        suits = has(self._queues, output, choice)
        if not suits or (asks and not brought):
            self._put(settled(self._queues, output, choice))
        return suits

    def _wanted(self, setup: OwnShowSetup, frame: OwnFrame) -> int:
        output = frame.binding.output_id
        return wanted(self._queues, output, choice_of(setup, frame), up=self._up.get(output))

    def _put(self, queues: Queues) -> None:
        """Keep, then state, then let go of what is listed no more."""
        self._queues = queues
        self._files.keep_queues(queues)
        self._state(None if self._setup is None else stated(self._setup, queues), self.status)
        self._files.keep_only(files_of(queues))


def _refused(error: LibraryUnavailable) -> bool:
    return isinstance(error.problem, KeyRejected) or (
        isinstance(error.problem, UnexpectedAnswer) and error.problem.detail == "forbidden")
