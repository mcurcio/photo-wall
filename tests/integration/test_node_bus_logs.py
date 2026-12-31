"""The log reader on the Node's bus (decision 0051): the shipped configuration takes its line, a batch lands
in its stream as it was sent, it asks nothing back, and the read-only door, which asks nobody who they are,
refuses to read it.

Mutation probe: drop the `deny` from node-bus.conf's reader -> the door answers the batch."""
from __future__ import annotations

import asyncio
import json

import nats.errors
import pytest
from integration.bus_servers import door, hub_server, local, node_server, until

from appliance.logs.runner import LOGS_SCHEMA_MAJOR, logs_session
from contracts.node_link import NODE_DOOR_API_PREFIX
from contracts.node_logs import (
    LOG_LINES_RECORD,
    LOG_LINES_SUBJECT,
    LOG_RECORDS_STREAM,
    LogBatch,
    LogLine,
    decode_log_batch,
    encode_log_batch,
)

BATCH = LogBatch("d" * 32, (LogLine(1.0, "kernel", 3, "said"),), left_out=2)


def test_a_batch_lands_in_its_stream_and_the_door_does_not_read_it(tmp_path):
    node = node_server(tmp_path, "serial-l", hub_server(tmp_path, ["serial-l"]))   # the hub never starts
    session = logs_session(node.client_url)

    async def run():
        program = await local(node)
        jetstream = program.jetstream()

        async def kept():
            try:
                return await jetstream.get_last_msg(LOG_RECORDS_STREAM, LOG_LINES_SUBJECT)
            except Exception:   # not declared or not written yet
                return None
        await until(kept, 10, "the batch in the stream")
        assert decode_log_batch((await kept()).data) == BATCH
        await program.close()

        refused = []

        async def error(exc):
            refused.append(str(exc).lower())
        reader = await door(node, error_cb=error)
        try:
            with pytest.raises((nats.errors.TimeoutError, nats.errors.NoRespondersError)):
                await reader.request(f"{NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.{LOG_RECORDS_STREAM}",
                                     json.dumps({"last_by_subj": LOG_LINES_SUBJECT}).encode(), timeout=1)
            assert any("permissions violation" in said for said in refused), refused
        finally:
            await reader.close()

    node.start()
    session.start()
    session.events.emit(LOG_LINES_RECORD, encode_log_batch(BATCH), schema_major=LOGS_SCHEMA_MAJOR)
    try:
        asyncio.run(run())
    finally:
        session.stop()
        node.stop()
