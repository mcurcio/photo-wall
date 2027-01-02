"""Clips of the videos a Player plays as they were recorded (decision 0071): nothing is converted, so a Pi makes them by
itself. It reads the few tables that say what a video is, and writes them anew for its pictures alone; the pictures
stay in the library, and pass through each time the clip is fetched. So it holds a clip's tables, never a clip, and a
video that has to be converted costs a small part of its file to find out."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
from collections.abc import AsyncGenerator, Callable
from typing import Final, NamedTuple, Protocol

from central.photo_library.model import LibraryAsset
from contracts.playback_profile import PI_5
from media.library_client import LibraryUnavailable
from media.limits import LENGTHS_AGREE
from media.models import MediaError
from media.video_check import mismatches
from media.work.clip import Clip, ClipWanted
from media.work.model import NotDone, last_word
from media.work.mp4 import TABLES_BYTES, NotPlain, Recorded, box_at, recorded

log = logging.getLogger(__name__)

LOOKS: Final = 32
"""After so many boxes before its tables a file is left alone; each can cost a request."""
LOOK_BYTES: Final = 32 * 1024
KEPT: Final = 32
"""How many clips' tables it holds, each at most about 300 kB: more than wait at once."""
TOLD: Final = 10_000
READ_SECONDS: Final = 300
"""The longest one video's pictures may take: others wait behind it."""


class OriginalParts(Protocol):
    """The library (media/immich.py `ImmichClient`)."""

    async def unchanged(self, asset: LibraryAsset) -> None: ...
    async def original_part(self, asset: LibraryAsset, start: int, count: int) -> tuple[bytes, int]: ...
    def original_bytes(self, asset: LibraryAsset, start: int, stop: int) -> AsyncGenerator[bytes, None]: ...
    async def close(self) -> None: ...


class _Made(NamedTuple):
    video: LibraryAsset
    recorded: Recorded
    clip: Clip


class AsRecorded:
    """`Clips`; NotDone("unreadable") for a video that has to be converted. `library`: opens it; None when there is
    none."""

    def __init__(self, library: Callable[[], OriginalParts | None]) -> None:
        self._library = library
        self._made: dict[str, _Made] = {}                      # by asset, the longest unused first
        self._not: dict[str, None] = {}                        # the assets that have to be converted

    async def clip(self, wanted: ClipWanted) -> Clip:
        asset = wanted.video.asset_id
        if asset in self._not:
            raise NotDone("unreadable")
        if (made := self._made.pop(asset, None)) is None:
            try:
                made = await self._read(wanted.video)
            except NotPlain as no:
                log.info("media work: a video to be converted: %s", no)
                self._not = dict.fromkeys([*self._not, asset][-TOLD:])
                raise NotDone("unreadable") from None
        self._made[asset] = made
        for oldest in list(self._made)[:-KEPT]:
            del self._made[oldest]
        return made.clip

    async def file(self, sha256: str) -> AsyncGenerator[bytes, None]:
        made = next((made for made in self._made.values() if made.clip.sha256 == sha256), None)
        if made is None:
            raise NotDone("gone")
        try:
            async with self._opened() as library, contextlib.aclosing(_bytes(library, made.video, made.recorded)) as parts:
                async for part in parts:
                    yield part
        except NotDone as no:
            if no.reason not in ("gone", "unreadable"):
                raise
            self._made.pop(made.video.asset_id, None)          # the library has it no more: whoever asks again is told so
            raise NotDone("gone") from None

    async def _read(self, video: LibraryAsset) -> _Made:
        """NotPlain for one that has to be converted; NotDone."""
        if video.edited:
            raise NotPlain("edited")
        async with self._opened() as library:
            try:
                await library.unchanged(video)
            except MediaError as error:
                raise NotDone("gone" if (reason := last_word(error)) == "unreadable" else reason) from None
            found = recorded(*await _tables(library, video))
            because = mismatches(found.facts, PI_5, size_bytes=found.size, keyframe_gap=found.keyframe_gap)
            if because or video.duration is None or abs(found.facts.duration - video.duration) > LENGTHS_AGREE or (
                    found.marks[-1] - found.marks[0] > 2 * PI_5.max_bytes):
                raise NotPlain(", ".join(because) or "not as the library has it")
            digest = hashlib.sha256()
            async with asyncio.timeout(READ_SECONDS), contextlib.aclosing(_bytes(library, video, found)) as parts:
                async for part in parts:
                    digest.update(part)
        log.info("media work: a clip of %.0f s as it was recorded", found.facts.duration)
        try:
            clip = Clip(sha256=digest.hexdigest(), size=found.size, width=found.facts.width, height=found.facts.height,
                        duration=found.facts.duration)
        except ValueError:
            raise NotPlain("no clip") from None
        return _Made(video, found, clip)

    @contextlib.asynccontextmanager
    async def _opened(self) -> AsyncGenerator[OriginalParts, None]:
        library = self._library()
        if library is None:
            raise NotDone("library-away")
        try:
            yield library
        except MediaError as error:
            raise NotDone(last_word(error)) from None
        except (LibraryUnavailable, TimeoutError):
            raise NotDone("library-away") from None
        finally:
            with contextlib.suppress(Exception):
                await library.close()


async def _tables(library: OriginalParts, video: LibraryAsset) -> tuple[bytes, int]:
    """What the file's `moov` box holds, and the file's size. A phone writes it last, after the pictures."""
    at = start = 0
    near, whole = await library.original_part(video, 0, LOOK_BYTES)
    for _ in range(LOOKS):
        if at >= whole:
            break
        if not at + 16 <= start + len(near) and start + len(near) < whole:
            start = at
            near, _ = await library.original_part(video, at, LOOK_BYTES)
        box = box_at(near[at - start:at - start + 16], at, whole)
        if box.kind == b"moov":
            if box.end - box.start > TABLES_BYTES:
                break
            held = near[box.start - start:box.end - start]
            if len(held) < box.end - box.start:
                more, _ = await library.original_part(video, box.start + len(held), box.end - box.start - len(held))
                held += more
            return held, whole
        at = box.end
    raise NotPlain("no tables")


async def _bytes(library: OriginalParts, video: LibraryAsset, found: Recorded) -> AsyncGenerator[bytes, None]:
    """The clip: what the library sends between the first picture and the last, less the sound in between. Nothing is
    said before the library has answered."""
    at, parts, said = found.marks[0], found.parts(), False
    start, stop = next(parts)
    async with contextlib.aclosing(library.original_bytes(video, at, found.marks[-1])) as chunks:
        async for chunk in chunks:
            if not said:
                yield found.header
                said = True
            end = at + len(chunk)
            while True:
                if (piece := chunk[max(0, start - at):max(0, stop - at)]):
                    yield piece
                if stop > end or (following := next(parts, None)) is None:
                    break
                start, stop = following
            at = end


__all__ = ["AsRecorded", "OriginalParts"]
