"""Content on the Node's bus (decision 0063): Central's setup reaches it as a method call and is answered,
what it states can be read, and the library's key is on no stream and out of reach of the door, which asks
nobody who they are.

Mutation probe: export `content.method.setup` from node-bus.conf's API account and import it into DOOR ->
the door is answered."""
from __future__ import annotations

import asyncio

import nats.errors
import pytest
from integration.bus_servers import door, hub_server, local, node_server, until

from appliance.content.runner import CONTENT_SLICE, content_session
from contracts.own_show import (
    CONTENT_COMPONENT,
    CONTENT_STATUS_KEY,
    SETUP_METHOD,
    ContentStatus,
    decode_content_status,
    encode_content_status,
)

KEY = b"the-library-key"
SETUP = f"{CONTENT_COMPONENT}.method.{SETUP_METHOD}"
STATUS = ContentStatus(setup="a" * 64, state="holding", photos=3)


def test_a_setup_is_answered_and_its_key_is_on_no_stream(tmp_path):
    node = node_server(tmp_path, "serial-c", hub_server(tmp_path, ["serial-c"]))   # the hub never starts
    taken = []

    async def take(raw: bytes) -> ContentStatus:
        taken.append(raw)
        session.state.put(CONTENT_STATUS_KEY, encode_content_status(STATUS))
        return STATUS

    session = content_session(take, node.client_url)

    async def run():
        program = await local(node)

        async def answered():
            try:
                return await program.request(SETUP, KEY, timeout=1)
            except (nats.errors.NoRespondersError, nats.errors.TimeoutError):
                return None
        answer = await until(answered, 10, "Content's answer")
        assert decode_content_status(answer.data) == STATUS and taken[-1] == KEY

        jetstream = program.jetstream()
        streams = [buffer.name for buffer in CONTENT_SLICE.buffers]

        async def stated():
            infos = [await jetstream.stream_info(stream) for stream in streams]
            return sum(info.state.messages for info in infos)
        await until(stated, 10, "what Content states, in its streams")
        for stream in streams:
            info = await jetstream.stream_info(stream)
            for number in range(info.state.first_seq, info.state.last_seq + 1):
                message = await jetstream.get_msg(stream, number)
                assert KEY not in (message.data or b""), (stream, message.subject)
        await program.close()

        refused = []

        async def error(exc):
            refused.append(str(exc).lower())
        reader, asked = await door(node, error_cb=error), len(taken)
        try:
            with pytest.raises((nats.errors.TimeoutError, nats.errors.NoRespondersError)):
                await reader.request(SETUP, b"null", timeout=1)
            assert any("permissions violation" in said for said in refused), refused
            assert len(taken) == asked
        finally:
            await reader.close()

    node.start()
    session.start()
    try:
        asyncio.run(run())
    finally:
        session.stop()
        node.stop()
