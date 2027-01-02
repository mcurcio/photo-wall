"""Asks a Frame's Node about its queue, and says it in Central's words (decision 0067). Nothing is kept: every
answer is the Node's, read when it is asked for."""
from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable, Mapping
from typing import Final

from central.actor import Actor, parse
from central.node_queues.model import (
    AddPhotos,
    FrameQueueRead,
    FrameQueues,
    QueueChange,
    QueueEdit,
    QueueItem,
    QueueRefusal,
    QueueRefused,
    SetStay,
    ShowSource,
)
from central.node_queues.ports import NodeCalls, QueueFacts, QueueFrame
from central.own_shows.model import OWN_FADE_SECONDS
from central.photo_library.own_show import Scene, ShowNow
from contracts.models import Model
from contracts.node_queue import (
    BACK_TO_NORMAL_METHOD,
    EDIT_QUEUE_METHOD,
    QUEUES_METHOD,
    SHOW_NOW_METHOD,
    SKIP_METHOD,
    Add,
    Adjust,
    Asker,
    Change,
    Done,
    Edited,
    EditQueue,
    ItemView,
    NewItem,
    OnFrames,
    QueuesView,
    QueueView,
    Refused,
    decode_answer,
    encode_ask,
)
from contracts.own_show import CONTENT_COMPONENT

ASK_SECONDS: Final = 5.0


class FrameQueueService:
    def __init__(self, calls: NodeCalls, facts: QueueFacts, *, now: Callable[[], float]) -> None:
        self._calls, self._facts, self._now = calls, facts, now

    async def read(self, frame_id: str) -> FrameQueues:
        frame = await self._frame(frame_id)
        if frame.device_id is None or frame.library is None:
            return FrameQueues(frame_id=frame_id, state="none")
        try:
            answer = await self._ask(frame.device_id, QUEUES_METHOD, None, QueuesView)
        except QueueRefused:
            return FrameQueues(frame_id=frame_id, library=frame.library, state="not-reached")
        mine = sorted((queue for queue in answer.queues if queue.frame_id == frame_id), key=lambda each: each.show_now is not None)
        return FrameQueues(frame_id=frame_id, library=frame.library, state="answered", queues=await self._said(frame.library, mine))

    async def edit(self, frame_id: str, edit: QueueEdit, *, by: Actor) -> FrameQueueRead:
        device_id, library = await self._playing(frame_id)
        if _frame_of(edit.queue) != frame_id:
            raise QueueRefused(QueueRefusal.UNKNOWN_QUEUE)
        photos = {asset_id for change in edit.changes if isinstance(change, AddPhotos) for asset_id in change.asset_ids}
        known = await asyncio.to_thread(self._facts.library_ids, library, photos) if photos else {}
        ask = EditQueue(request=edit.request, by=_asker(by), queue=edit.queue, only_if=edit.only_if,
                        changes=tuple(_change(change, number, known) for number, change in enumerate(edit.changes)))
        answer = await self._ask(device_id, EDIT_QUEUE_METHOD, ask, Edited)
        return (await self._said(library, (answer.queue,)))[0]

    async def skip(self, frame_id: str, request: str, *, by: Actor) -> None:
        await self._on(frame_id, SKIP_METHOD, request, by)

    async def back_to_normal(self, frame_id: str, request: str, *, by: Actor) -> None:
        await self._on(frame_id, BACK_TO_NORMAL_METHOD, request, by)

    async def show(self, frame_id: str, show: ShowSource, *, by: Actor) -> None:
        """One sent again ends when the first would have: the Node takes a request once."""
        device_id, library = await self._playing(frame_id)
        query = await asyncio.to_thread(self._facts.source, show.source_ref)
        if query is None:
            raise QueueRefused(QueueRefusal.UNKNOWN_SOURCE)
        if query.connection_ref != library:
            raise QueueRefused(QueueRefusal.OTHER_LIBRARY)
        await self._ask(device_id, SHOW_NOW_METHOD, ShowNow(
            request=show.request, by=_asker(by), frames=(frame_id,),
            until=None if show.lasts is None else self._now() + show.lasts,
            scene=Scene(query=query, seconds=show.seconds, lead=OWN_FADE_SECONDS)), Done)

    async def _on(self, frame_id: str, method: str, request: str, by: Actor) -> None:
        device_id, _ = await self._playing(frame_id)
        await self._ask(device_id, method, OnFrames(request=request, by=_asker(by), frames=(frame_id,)), Done)

    async def _frame(self, frame_id: str) -> QueueFrame:
        frame = await asyncio.to_thread(self._facts.frame, frame_id)
        if frame is None:
            raise QueueRefused(QueueRefusal.UNKNOWN_FRAME)
        return frame

    async def _playing(self, frame_id: str) -> tuple[str, str]:
        frame = await self._frame(frame_id)
        if frame.device_id is None or frame.library is None:
            raise QueueRefused(QueueRefusal.NO_QUEUE)
        return frame.device_id, frame.library

    async def _ask[A: Model](self, device_id: str, method: str, ask: Model | None, kind: type[A]) -> A:
        """QueueRefused: why the Node would not, or that it did not answer (an older version answers nothing)."""
        try:
            payload = b"null" if ask is None else encode_ask(ask)
        except ValueError:
            raise QueueRefused(QueueRefusal.INVALID) from None
        raw = await self._calls.call(device_id, CONTENT_COMPONENT, method, payload, timeout=ASK_SECONDS)
        try:
            answer = None if raw is None else decode_answer(kind, raw)
        except ValueError:
            answer = None
        if answer is None:
            raise QueueRefused(QueueRefusal.NOT_REACHED)
        if isinstance(answer, Refused):
            raise QueueRefused(QueueRefusal(answer.reason), answer.change)
        return answer

    async def _said(self, library: str, queues: Iterable[QueueView]) -> tuple[FrameQueueRead, ...]:
        queues = tuple(queues)
        items = [item for queue in queues for item in (*((queue.up,) if queue.up else ()), *queue.items)]
        shown, askers = {item.show for item in items}, {item.added_by.name for item in items if item.added_by is not None}
        photos = await asyncio.to_thread(self._facts.photos, library, shown) if shown else {}
        names = await asyncio.to_thread(self._facts.names, askers) if askers else {}

        def said(item: ItemView) -> QueueItem:
            return QueueItem(id=item.id, photo=photos.get(item.show), stays=item.stays, crop=item.crop,
                             added=None if item.added_by is None else item.added_by.kind,
                             added_by=None if item.added_by is None else names.get(item.added_by.name),
                             ready=item.ready, why=item.why, plays=item.plays)
        return tuple(FrameQueueRead(
            id=queue.id, kind="everyday" if queue.show_now is None else "show-now", on_top=queue.on_top,
            on_screen=queue.on_screen, version=queue.version, seconds=queue.seconds, tops_up_below=queue.tops_up_below,
            picks=queue.picks, until=None if queue.show_now is None else queue.show_now.until,
            up=None if queue.up is None else said(queue.up), items=tuple(map(said, queue.items))) for queue in queues)


def _frame_of(queue: str) -> str:
    """Whose queue it is, by its id (contracts/node_queue.py QueueId)."""
    kind, _, rest = queue.partition(".")
    return rest if kind == "everyday" else rest.partition(".")[2]


def _asker(by: Actor) -> Asker:
    """Who asks, by Central's own word for them, never a name: the console's are people, all else are programs."""
    known = parse(by)
    return Asker(kind="person" if by == "console" or (known is not None and known.kind == "person") else "program", name=by)


def _change(change: QueueChange, number: int, known: Mapping[str, str]) -> Change:
    if isinstance(change, AddPhotos):
        if not set(change.asset_ids) <= set(known):
            raise QueueRefused(QueueRefusal.UNKNOWN_PHOTO, number)
        return Add(items=tuple(NewItem(show=known[each], stays=change.stays) for each in change.asset_ids), to=change.to)
    if isinstance(change, SetStay):
        return Adjust(item=change.item, stays=change.stays, crop=change.crop)
    return change


__all__ = ["ASK_SECONDS", "FrameQueueService"]
