"""Where clips are made and kept (decision 0070): a room of their own, so a conversion of minutes holds up no photo.
Each is made once by the wall's own recipe (media/prepare.py), however many ask, and kept on disk until newer ones need
the space; what was made before a restart is still there after it."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import shutil
import tempfile
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from central.photo_library.rendition import copy_ladder
from media.library_client import LibraryUnavailable
from media.models import MediaError
from media.prepare import Preparer
from media.work.bench import Originals
from media.work.clip import CLIP_BYTES, Clip, ClipWanted
from media.work.model import NotDone, Reason, reason_of

log = logging.getLogger(__name__)

PART_BYTES: Final = 256 * 1024
_MAKING: Final = "making-"
REFUSED_KEPT: Final = 10_000

Make = Callable[[ClipWanted, Path], Awaitable[Clip]]
"""Makes the clip at the path, which is not there yet. NotDone."""


@dataclass
class _Work:
    task: asyncio.Task[Clip]
    askers: int = 0


class ClipRoom:
    """`Clips`. `recipe` names what the clips are made like: of another, none is taken for one of this. `keeps`: the
    most bytes of clips on disk."""

    def __init__(self, make: Make, recipe: str, folder: Path, *, keeps: int, at_once: int = 1) -> None:
        self._make, self._recipe, self._folder, self._keeps = make, recipe, folder, keeps
        self._room = asyncio.Semaphore(at_once)
        self._works: dict[str, _Work] = {}
        self._refused: dict[str, None] = {}                    # what no clip can be made of: each costs a whole download
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        for left in folder.glob(f"{_MAKING}*"):
            shutil.rmtree(left, ignore_errors=True)
        self._kept: dict[str, Clip] = {}                       # by name, the longest unused first
        for path in sorted(folder.glob("*.json"), key=lambda path: path.stat().st_mtime):
            try:
                clip = Clip.model_validate_json(path.read_bytes())
                if path.with_suffix(".mp4").stat().st_size != clip.size:
                    raise ValueError
                self._kept[path.stem] = clip
            except (OSError, ValueError):
                self._forget(path.stem)

    async def clip(self, wanted: ClipWanted) -> Clip:
        name = hashlib.sha256(f"{self._recipe}\n{wanted.video.asset_id}".encode()).hexdigest()
        if (kept := self._kept.get(name)) is not None:
            self._used(name)
            return kept
        if name in self._refused:
            raise NotDone("unreadable")
        work = self._works.get(name)
        if work is None:
            work = self._works[name] = _Work(asyncio.create_task(self._made(name, wanted)))
        work.askers += 1
        try:
            return await asyncio.shield(work.task)
        finally:
            work.askers -= 1
            if not work.askers:
                if self._works.get(name) is work:
                    del self._works[name]
                work.task.cancel()
                with contextlib.suppress(asyncio.CancelledError, NotDone):
                    await work.task

    async def file(self, sha256: str) -> AsyncGenerator[bytes, None]:
        name = next((name for name, clip in self._kept.items() if clip.sha256 == sha256), None)
        try:
            if name is None:
                raise FileNotFoundError
            file = self._path(name).open("rb")
        except FileNotFoundError:
            if name is not None:
                self._forget(name)                             # someone emptied the folder: it is made again when asked for
            raise NotDone("gone") from None
        with file:                                             # it can still be read once its name is gone
            self._used(name)
            while part := await asyncio.to_thread(file.read, PART_BYTES):
                yield part

    async def _made(self, name: str, wanted: ClipWanted) -> Clip:
        async with self._room:
            began, folder = time.monotonic(), Path(tempfile.mkdtemp(prefix=_MAKING, dir=self._folder))
            try:
                clip = await self._make(wanted, folder / "clip.mp4")
                record = folder / "clip.json"
                record.write_text(clip.model_dump_json())
                os.replace(folder / "clip.mp4", self._path(name))
                os.replace(record, self._path(name).with_suffix(".json"))
            except NotDone as no:
                if no.reason == "unreadable":
                    self._refused = dict.fromkeys([*self._refused, name][-REFUSED_KEPT:])
                raise
            except OSError as error:
                log.warning("media work: no clip could be kept (%s)", type(error).__name__)
                raise NotDone("lost") from None
            finally:
                shutil.rmtree(folder, ignore_errors=True)
            self._kept[name] = clip
            self._make_space(name)
            log.info("media work: a clip of %.0f s, %d x %d, in %.0f s", clip.duration, clip.width, clip.height,
                     time.monotonic() - began)
            return clip

    def _make_space(self, but: str) -> None:
        for name in [name for name in self._kept if name != but]:
            if sum(clip.size for clip in self._kept.values()) <= self._keeps:
                return
            self._forget(name)

    def _used(self, name: str) -> None:
        if name in self._kept:
            self._kept[name] = self._kept.pop(name)
            with contextlib.suppress(OSError):
                os.utime(self._path(name).with_suffix(".json"))

    def _forget(self, name: str) -> None:
        self._kept.pop(name, None)
        for suffix in (".json", ".mp4"):
            self._path(name).with_suffix(suffix).unlink(missing_ok=True)

    def _path(self, name: str) -> Path:
        return self._folder / f"{name}.mp4"


def _reason(error: MediaError) -> Reason:
    """`unreadable` is the last word on a video, so it is said of the file alone: a full disk, or a conversion that ran
    out of time, may go better later."""
    reason = reason_of(error)
    passing = error.status == "unavailable" and error.code != "asset_unavailable"
    return "lost" if reason == "unreadable" and passing else reason


def prepared(library: Callable[[], Originals], preparer: Preparer) -> Make:
    """`Make`: from the video as it was recorded, by the recipe Central's own copies are made with."""
    async def make(wanted: ClipWanted, to: Path) -> Clip:
        opened = library()
        try:
            fetched = await opened.fetch_rendition(wanted.video, plan=copy_ladder(wanted.video, None), needs=(),
                                                   destination=to.with_name("original"))
            ready = (await preparer.prepare_rendition(wanted.video, fetched, to)).ready
        except MediaError as error:
            log.info("media work: no clip: %s", error.code)
            raise NotDone(_reason(error)) from None
        except LibraryUnavailable:
            raise NotDone("library-away") from None
        finally:
            with contextlib.suppress(Exception):
                await opened.close()
        if ready.size > CLIP_BYTES or ready.duration is None:
            raise NotDone("unreadable")
        return Clip(sha256=ready.sha256, size=ready.size, width=ready.width, height=ready.height, duration=ready.duration)
    return make


__all__ = ["ClipRoom", "Make", "prepared"]
