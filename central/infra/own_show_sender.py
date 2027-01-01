"""Central's side of the Nodes' own shows (decision 0063): the worker sends each Node its setup whenever its
Content states another. It looks at every wake: what a Content states, a choice, a source, the Never show list,
the photo fit or a library's key changed (central/infra/own_show_wakes.py), a Frame's Position or the house
settings did (output_wakes.py), the equipment did, or a Node was reached again. LOOK_SECONDS after the last look
it looks again, for a Node that did not answer.

The setup holds the library's key: it goes in the call's payload and is never logged. Content keeps its setup
over a restart of Central, so nothing is sent while the two agree."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Sequence
from typing import Final

import psycopg

from central.db import Database
from central.infra.commit_wakes import CommitWakes
from central.infra.own_show_store import content_stated_in, setups_in
from central.own_shows.policy import to_send
from central.own_shows.ports import ContentCalls
from central.photo_library.media_service import MediaService
from central.photo_library.own_show import encode_own_setup, setup_digest
from contracts.own_show import CONTENT_COMPONENT, CONTENT_LINE, SETUP_METHOD, decode_content_status
from nodeapi.buffers import state_stream
from nodeapi.pull import Read

log = logging.getLogger(__name__)

LOOK_SECONDS: Final = 60.0
CALL_SECONDS: Final = 5.0
_STREAM: Final = state_stream(CONTENT_LINE)


class OwnShowSender:
    """`media`: the media service the Nodes may use (decision 0068). `run` with the wakes; `heard` is the Node mirror's callback (central/infra/node_state_mirror.py)."""

    def __init__(self, db: Database, calls: ContentCalls, wakes: CommitWakes, media: MediaService | None = None) -> None:
        self._db, self._calls, self._wakes, self._media = db, calls, wakes, media
        # The setup a Node's Content answered, taken or not, and when the statement it was sent for was heard:
        # its answer comes before its next statement does, and only a newer one can call for the same setup
        # again. One that refuses it is not sent the library's key at every wake.
        self._answered: dict[str, tuple[float, str]] = {}
        # Nodes that took no setup naming the media service: of a release before it, as after going back. Each is
        # asked again once it has started anew, which is how it comes to another release. With each, when the
        # statement it refused one after was heard.
        self._without_service: dict[str, float] = {}

    def heard(self, _device_id: str, stream: str, _reads: Sequence[Read]) -> None:
        if stream == _STREAM:
            self._wakes.wake()

    async def run(self) -> None:
        """Until cancelled. A look the database did not answer is logged and looked at again."""
        while True:
            seen = self._wakes.count()
            try:
                await self.look()
            except (psycopg.Error, ValueError) as error:    # the pool's own errors are among them; a row no model takes
                log.warning("own shows not read (%s)", type(error).__name__)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wakes.after(seen), LOOK_SECONDS)

    async def look(self) -> None:
        """Send each Node that lacks it its setup, all at once."""
        due = await asyncio.to_thread(self._due)
        await asyncio.gather(*(self._send(device_id, heard_at, setup) for device_id, (heard_at, setup) in due.items()))

    def _due(self) -> dict[str, tuple[float, bytes]]:
        with self._db.read_snapshot() as conn:
            stated, setups = content_stated_in(conn), setups_in(conn, self._media)
        wanted = {}
        for device_id, (heard_at, status) in stated.items():
            if status.setup is None and self._without_service.get(device_id) != heard_at:
                self._without_service.pop(device_id, None)
        for device_id, setup in setups.items():
            if device_id in self._without_service:
                setup = setup.model_copy(update={"media": None})
            try:
                wanted[device_id] = encode_own_setup(setup)
            except ValueError:
                log.warning("own show of %s: too much to send (its Never show list has %d photos)", device_id,
                            len(setup.never))
                stated.pop(device_id, None)          # it goes on with what it has
        due = to_send(wanted, {device_id: status for device_id, (_, status) in stated.items()})
        return {device_id: (stated[device_id][0], setup) for device_id, setup in due.items()
                if self._answered.get(device_id) != (stated[device_id][0], setup_digest(setup))}

    async def _send(self, device_id: str, heard_at: float, setup: bytes) -> None:
        answer = await self._calls.call(device_id, CONTENT_COMPONENT, SETUP_METHOD, setup, timeout=CALL_SECONDS)
        if answer is None:
            return                                   # not reached: the next look tries again
        digest = setup_digest(setup)
        self._answered[device_id] = (heard_at, digest)
        try:
            held = decode_content_status(answer).setup
        except ValueError:                           # an error's empty reply, or another release's
            held = None
        if held == digest:
            log.info("own show of %s: sent", device_id)
        else:
            log.warning("own show of %s: its Node did not take it", device_id)
            if self._media is not None and device_id not in self._without_service:
                self._without_service[device_id] = heard_at
                self._wakes.wake()                   # again at once, without the word it may not know


__all__ = ["CALL_SECONDS", "LOOK_SECONDS", "OwnShowSender"]
