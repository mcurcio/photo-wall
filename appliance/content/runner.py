"""Content's unit (`photo-wall-content.service`, uid pw-content; decision 0063): the bus, Immich, the files and
the loopback photo server around `Content`. It declares the Node bus's `content` line, takes Central's setup
as its method `setup`, and follows what the Player presents. With the bus, Immich or Central away it goes on
with what it holds."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from collections.abc import Awaitable, Callable
from typing import Final

from appliance.content.content import Content
from appliance.content.files import ContentFiles
from appliance.content.finding import PhotoLibrary
from appliance.content.server import serve
from central.photo_library.model import ConnectionSecret
from contracts.node_link import NODE_BUS_URL, STORE_LINES
from contracts.node_state import FRAMES_KEY, PLAYER_LINE, decode_frame_reports
from contracts.own_show import (
    CONTENT_COMPONENT,
    CONTENT_LINE,
    CONTENT_SCHEMA_MAJOR,
    CONTENT_STATUS_BYTES,
    CONTENT_STATUS_KEY,
    OWN_MEDIA_PORT,
    OWN_SHOWS_BYTES,
    OWN_SHOWS_KEY,
    SETUP_METHOD,
    ContentStatus,
    OwnShows,
    encode_content_status,
    encode_own_shows,
)
from contracts.time import SystemClock
from media.immich import ImmichClient, LibraryLimits
from nodeapi.buffers import KeyTable, Slice, event_buffer, state_bucket
from nodeapi.envelope import MethodCall
from nodeapi.node import NodeSession, Release, StateReader

log = logging.getLogger(__name__)

CONTENT_VERSION: Final = "1.0.0"
SMALL: Final = LibraryLimits(max_answer_bytes=2 * 1024**2, max_fetch_bytes=8 * 1024**2)
"""What it takes from Immich at once: a few photos' details, and one preview copy."""


def _slice() -> Slice:
    """The record buffer (each setup's call) takes every byte of the line the state bucket leaves."""
    state = state_bucket(CONTENT_LINE, KeyTable({OWN_SHOWS_KEY: OWN_SHOWS_BYTES, CONTENT_STATUS_KEY: CONTENT_STATUS_BYTES}))
    return Slice(CONTENT_LINE, (event_buffer(CONTENT_LINE, "record", STORE_LINES[CONTENT_LINE].max_bytes - state.max_bytes), state))


CONTENT_SLICE: Final = _slice()


def content_session(take: Callable[[bytes], Awaitable[ContentStatus]], url: str = NODE_BUS_URL) -> NodeSession:
    """Content's session, not started."""
    async def setup(call: MethodCall) -> bytes:
        return encode_content_status(await take(call.payload))

    return NodeSession(CONTENT_COMPONENT, CONTENT_SLICE, Release(CONTENT_VERSION, CONTENT_SLICE.digest,
                       {CONTENT_LINE: CONTENT_SCHEMA_MAJOR}), url=url, methods={SETUP_METHOD: setup})


def presented_in(raw: bytes) -> dict[str, str]:
    """The Outputs whose picture is the own show's, each with the photo's asset id; ValueError for no report."""
    return {report.output_id: report.presenting.asset_id for report in decode_frame_reports(raw).frames
            if report.presenting is not None and report.presenting.own}


def _library(secret: ConnectionSecret) -> ImmichClient:
    return ImmichClient.for_connection(secret, limits=SMALL)


async def run(files: ContentFiles, *, url: str = NODE_BUS_URL, port: int = OWN_MEDIA_PORT,
              library: Callable[[ConnectionSecret], PhotoLibrary] = _library) -> None:
    """Until cancelled."""
    loop = asyncio.get_running_loop()

    async def take(raw: bytes) -> ContentStatus:
        """On the bus session's thread; Content is touched on this loop alone."""
        async def taken() -> ContentStatus:
            return content.take(raw)
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(taken(), loop))

    session = content_session(take, url)

    def state(shows: OwnShows | None, status: ContentStatus) -> None:
        session.state.put(OWN_SHOWS_KEY, encode_own_shows(shows))
        session.state.put(CONTENT_STATUS_KEY, encode_content_status(status))

    content = Content(files, library, state, clock=SystemClock())

    def presents(_key: str, raw: bytes) -> None:
        with contextlib.suppress(ValueError, RuntimeError):      # another release's report; the loop closed
            loop.call_soon_threadsafe(content.presents, presented_in(raw))

    player = StateReader(CONTENT_COMPONENT, PLAYER_LINE, frozenset({FRAMES_KEY}), url=url)
    player.state.on_change(presents)
    server = await serve(content.photo, port=port)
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
