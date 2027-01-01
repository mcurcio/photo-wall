"""Content on the Node's bus (decisions 0063 and 0067): a call of each of its methods reaches it and is answered,
what it states can be read, and what a call holds (the library's key, Immich ids) is on no stream and out of reach
of the door, which asks nobody who they are.

Mutation probe: export `content.method.setup` from node-bus.conf's API account and import it into DOOR ->
the door is answered."""
from __future__ import annotations

import asyncio

import nats.errors
import pytest
from integration.bus_servers import door, hub_server, local, node_server, until

from appliance.content.runner import CONTENT_SLICE, content_session
from contracts.node_queue import (
    BACK_TO_NORMAL_METHOD,
    EDIT_QUEUE_METHOD,
    QUEUES_METHOD,
    SHOW_NOW_METHOD,
    SKIP_METHOD,
)
from contracts.own_show import (
    CONTENT_COMPONENT,
    CONTENT_STATUS_KEY,
    SETUP_METHOD,
    ContentStatus,
    decode_content_status,
    encode_content_status,
)

KEY = b"the-library-key"
METHODS = (SETUP_METHOD, QUEUES_METHOD, EDIT_QUEUE_METHOD, SKIP_METHOD, SHOW_NOW_METHOD, BACK_TO_NORMAL_METHOD)
STATUS = ContentStatus(setup="a" * 64, state="holding", photos=3)


@pytest.mark.parametrize("name", METHODS)
def test_a_call_is_answered_and_what_it_holds_is_on_no_stream(tmp_path, name):
    subject = f"{CONTENT_COMPONENT}.method.{name}"
    node = node_server(tmp_path, "serial-c", hub_server(tmp_path, ["serial-c"]))   # the hub never starts
    taken = []

    def answer(raw: bytes) -> bytes:
        taken.append(raw)
        sessions[0].state.put(CONTENT_STATUS_KEY, encode_content_status(STATUS))
        return encode_content_status(STATUS)

    sessions = []

    async def run():
        session = content_session({method: answer if method == name else None for method in METHODS}, asyncio.get_running_loop(), node.client_url)
        sessions.append(session)
        session.start()
        program = await local(node)

        async def answered():
            try:
                return await program.request(subject, KEY, timeout=1)
            except (nats.errors.NoRespondersError, nats.errors.TimeoutError):
                return None
        reply = await until(answered, 10, "Content's answer")
        assert decode_content_status(reply.data) == STATUS and taken[-1] == KEY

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
                await reader.request(subject, b"null", timeout=1)
            assert any("permissions violation" in said for said in refused), refused
            assert len(taken) == asked
        finally:
            await reader.close()

    node.start()
    try:
        asyncio.run(run())
    finally:
        sessions[0].stop()
        node.stop()
