"""Content's unit (`photo-wall-content.service`, uid pw-content; decision 0063): the bus, Immich, the files and
the loopback photo server around `Content`. It declares the Node bus's `content` line, answers its methods
(Central's `setup`, and contracts/node_queue.py's, for whoever asks), and follows what the Player presents. With the bus, Immich or Central away it goes on
with what it holds."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Final

from appliance.content.content import Content, Library
from appliance.content.files import ContentFiles
from appliance.content.making.clips import ClipsOf, OwnFirst
from appliance.content.making.making import Workshops
from appliance.content.server import serve
from central.photo_library.media_service import MediaService
from central.photo_library.model import ConnectionSecret
from central.photo_library.own_show import ShowNow
from contracts.models import Model
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_queue import (
    ASK_BYTES,
    BACK_TO_NORMAL_METHOD,
    EDIT_QUEUE_METHOD,
    NODE_QUEUES_BYTES,
    NODE_QUEUES_KEY,
    QUEUES_METHOD,
    SHOW_NOW_METHOD,
    SKIP_METHOD,
    EditQueue,
    NodeQueues,
    OnFrames,
    Refused,
    encode_answer,
    encode_node_queues,
    item_of,
)
from contracts.node_state import FRAMES_KEY, PLAYER_LINE, decode_frame_reports
from contracts.own_show import (
    CONTENT_COMPONENT,
    CONTENT_LINE,
    CONTENT_SCHEMA_MAJOR,
    CONTENT_STATUS_BYTES,
    CONTENT_STATUS_KEY,
    MEDIA_WORK_SOCKET,
    OWN_MEDIA_PORT,
    SETUP_METHOD,
    ContentStatus,
    encode_content_status,
)
from contracts.time import SystemClock
from contracts.wire_model import decoded
from media.immich import ImmichClient, LibraryLimits
from media.work.as_recorded import AsRecorded
from media.work.client import AskedOf
from nodeapi.buffers import KeyTable, Slice, event_buffer, state_bucket
from nodeapi.envelope import MethodCall
from nodeapi.node import NodeSession, Release, StateReader

log = logging.getLogger(__name__)

CONTENT_VERSION: Final = "1.0.0"
SMALL: Final = LibraryLimits(max_answer_bytes=2 * 1024**2, max_fetch_bytes=8 * 1024**2)
"""What it takes from Immich at once: a few photos' details, and one preview copy."""


def _slice() -> Slice:
    """The record buffer (each setup's call) takes every byte of the line the state bucket leaves."""
    state = state_bucket(CONTENT_LINE, KeyTable({NODE_QUEUES_KEY: NODE_QUEUES_BYTES, CONTENT_STATUS_KEY: CONTENT_STATUS_BYTES}))
    return Slice(CONTENT_LINE, (event_buffer(CONTENT_LINE, "record", STORE_LINES[CONTENT_LINE].max_bytes - state.max_bytes), state))


CONTENT_SLICE: Final = _slice()


Answers = Mapping[str, Callable[[bytes], bytes]]
"""Each method's name, and what answers its payload."""


def answers_of(content: Content) -> Answers:
    """What may be asked of Content, each on its own event loop."""
    def asked[A: Model](kind: type[A], answer: Callable[[A], Model]) -> Callable[[bytes], bytes]:
        def method(raw: bytes) -> bytes:
            try:
                ask = decoded(kind, raw, ASK_BYTES, "ask")
            except ValueError:
                return encode_answer(Refused(reason="unreadable"))
            return encode_answer(answer(ask))
        return method

    return {SETUP_METHOD: lambda raw: encode_content_status(content.take(raw)),
            QUEUES_METHOD: lambda _: encode_answer(content.queues()),
            EDIT_QUEUE_METHOD: asked(EditQueue, content.edit), SKIP_METHOD: asked(OnFrames, content.skip),
            SHOW_NOW_METHOD: asked(ShowNow, content.show_now), BACK_TO_NORMAL_METHOD: asked(OnFrames, content.back_to_normal)}


def content_session(answers: Answers, loop: asyncio.AbstractEventLoop, url: str = NODE_BUS_URL) -> NodeSession:
    """Content's session, not started. A call arrives on the session's own thread and is answered on `loop`."""
    def method(answer: Callable[[bytes], bytes]) -> Callable[[MethodCall], Awaitable[bytes]]:
        async def on_loop(raw: bytes) -> bytes:
            return answer(raw)

        async def called(call: MethodCall) -> bytes:
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(on_loop(call.payload), loop))
        return called

    return NodeSession(CONTENT_COMPONENT, CONTENT_SLICE, Release(CONTENT_VERSION, CONTENT_SLICE.digest,
                       {CONTENT_LINE: CONTENT_SCHEMA_MAJOR}), url=url,
                       methods={name: method(answer) for name, answer in answers.items()})


def presented_in(raw: bytes) -> dict[str, str]:
    """The Outputs whose picture is of a queue, each with the item; ValueError for no report."""
    return {report.output_id: item for report in decode_frame_reports(raw).frames
            if report.presenting is not None and (item := item_of(report.presenting.assignment_id)) is not None}


def _library(secret: ConnectionSecret) -> ImmichClient:
    return ImmichClient.for_connection(secret, limits=SMALL)


def _service(service: MediaService) -> AskedOf:
    return AskedOf(service.url, service.key.get_secret_value())


def own_first(files: ContentFiles, library: Callable[[ConnectionSecret], Library]) -> ClipsOf:
    """Clips as this Pi has them: of its library as it is set up now."""
    def opened() -> Library | None:
        setup, _ = files.setup()
        return None if setup is None else library(setup.library.secret())

    own = AsRecorded(opened)
    return lambda service: OwnFirst(own, None if service is None else _service(service))


async def run(files: ContentFiles, *, url: str = NODE_BUS_URL, port: int = OWN_MEDIA_PORT,
              library: Callable[[ConnectionSecret], Library] = _library) -> None:
    """Until cancelled."""
    loop = asyncio.get_running_loop()

    def state(queues: NodeQueues | None, status: ContentStatus) -> None:
        session.state.put(NODE_QUEUES_KEY, encode_node_queues(queues))
        session.state.put(CONTENT_STATUS_KEY, encode_content_status(status))

    content = Content(files, library, state, clock=SystemClock(),
                      make=Workshops(AskedOf(Path(MEDIA_WORK_SOCKET)),
                                     _service), clips=own_first(files, library))
    session = content_session(answers_of(content), loop, url)

    def presents(_key: str, raw: bytes) -> None:
        with contextlib.suppress(ValueError, RuntimeError):      # another release's report; the loop closed
            loop.call_soon_threadsafe(content.presents, presented_in(raw))

    player = StateReader(CONTENT_COMPONENT, PLAYER_LINE, frozenset({FRAMES_KEY}), url=url)
    player.state.on_change(presents)
    server = await serve(content.file, port=port)
    session.start()
    player.start()
    try:
        async with server:
            await content.run()
    finally:
        player.stop(1)
        session.stop(1)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)        # it logs each address it asks

    async def program() -> None:
        task = asyncio.current_task()
        assert task is not None
        asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, task.cancel)
        with contextlib.suppress(asyncio.CancelledError):
            await run(ContentFiles())

    asyncio.run(program())


if __name__ == "__main__":
    main()
