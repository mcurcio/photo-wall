"""HostCore on the Node's bus (E3c S4; E3b design §7.3, §9.5; errata E-E3C-CUT-2, -3), and the Node's
read-only door on the home network (0017 C3, the Home Assistant system design).

The host component's session declares the host line and writes `birth` and `node` (the Node's own
statement, decision 0038) at every attach, so a bus killed with SIGKILL (it restarts empty:
the memory store) holds them again in a new epoch with
no help from Central. That the installed HostCore launcher imports its session from the package
directories its PATH names, with python3-nats, is tests/debs/test_node_package.py's (decision 0019).

The door: a client on the shipped configuration's WebSocket listener with no credentials reads
HostCore's `node` by one stored-message get and sees the bus's server name; the server refuses its
writes (a key put, a stream delete or purge) and the stored value stands; the local user is refused
there.
"""
from __future__ import annotations

import asyncio
import contextlib
import json

import nats.errors
import pytest
from integration.bus_servers import (
    FileLinkStore,
    Projection,
    central,
    door,
    door_get,
    hub_server,
    local,
    node_server,
    until,
)
from nats.js.errors import NotFoundError
from node_pid1_bus_probe import host_state

from appliance.host.bus import HOST_SLICE, HostLine, host_session
from appliance.host.last_word import write_last_word
from appliance.host.reboot import RebootAsks
from contracts.layers import CANT_TELL, NodeFault, NodeRebootOutcome, StartStepName
from contracts.node_host_facts import (
    BootReportV2,
    BootStageV2,
    HostFactsState,
    decode_host_facts_state,
)
from contracts.node_link import NODE_DOOR_API_PREFIX, Pipe, bus_server_name
from contracts.node_observation import HostMetricsState, decode_host_metrics_state, valid_metrics
from contracts.node_state import (
    HOST_FACTS_KEY,
    HOST_LINE,
    HOST_METRICS_KEY,
    HOST_NODE_KEY,
    HOST_NODE_RECORD,
    HOST_REBOOT_METHOD,
    NodeReboot,
    NodeState,
    StartStep,
    decode_node_reboot_answer,
    decode_node_state,
    encode_node_reboot,
)
from nodeapi.buffers import state_prefix
from nodeapi.hub import HubUnavailable, NodeLink

SERIAL = "serial-h"
RECORDS = "RECORD_host"
STATE = "KV_state_host"
NODE_SUBJECT = state_prefix(HOST_LINE) + HOST_NODE_KEY
BASE_TAG = "base-test"
NODE = NodeState(serial=SERIAL, version=BASE_TAG, boot="6f1c2a5e-0d3b-4f0e-9a51-2b7c8d9e0f10")


def _refuse(ask: NodeReboot) -> NodeRebootOutcome:
    """A host no test asks to reboot."""
    raise AssertionError(ask)


async def _held(node) -> dict | None:
    """The probe's {"birth", "node", "epoch"} (the node-pid1 leg reads the same) once the keys are
    there, else None."""
    try:
        client = await local(node)
    except (OSError, nats.errors.Error, asyncio.TimeoutError):   # the bus is still coming back
        return None
    try:
        return await host_state(client)
    except NotFoundError:
        return None
    finally:
        await client.close()


def test_the_host_component_writes_birth_and_refills_it_after_a_bus_crash(tmp_path):
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))   # its hub is never started
    node.start()
    session = host_session(NODE, url=node.client_url, reboot=_refuse, accepted=lambda: None)
    session.start()
    try:
        async def first():
            return await until(lambda: _held(node), 10, "the host's birth and node statement")

        before = asyncio.run(first())
        assert before["birth"]["component"] == "host" and before["birth"]["pipe"] == "fleet"
        assert before["birth"]["release_digest"] == BASE_TAG
        assert before["birth"]["slice_digest"] == HOST_SLICE.digest
        assert decode_node_state(json.dumps(before["node"]).encode()) == NODE

        node.crash()
        node.start()

        async def refilled():
            async def check():
                held = await _held(node)
                return held if held is not None and held["epoch"] != before["epoch"] else None
            held = await until(check, 10, "the host's birth and node statement in a new epoch")
            client = await local(node)
            try:
                await client.jetstream().stream_info(RECORDS)
            finally:
                await client.close()
            return held

        after = asyncio.run(refilled())
        assert {**after, "epoch": None} == {**before, "epoch": None}
    finally:
        session.stop()
        node.stop()


def test_the_door_reads_the_pis_values_and_refuses_every_write(tmp_path):
    """Mutation probes: widen reader's publish allow to ">" -> the writes are not refused; drop
    `allowed_connection_types` from `local` -> local over the door is admitted."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))   # its hub is never started
    node.start()
    session = host_session(NODE, url=node.client_url, reboot=_refuse, accepted=lambda: None)
    session.start()

    async def run():
        await until(lambda: _held(node), 10, "the host's birth and node statement")
        refused: list[Exception] = []

        async def on_error(error: Exception) -> None:
            refused.append(error)

        reader = await door(node, error_cb=on_error)
        try:
            # It reached the Pi it meant: the door's INFO names the bus.
            assert reader._server_info["server_name"] == bus_server_name(SERIAL)
            said = await door_get(reader, STATE, NODE_SUBJECT)
            assert said is not None and decode_node_state(said) == NODE

            writes = ((NODE_SUBJECT, b'{"serial":"forged"}'), (f"$JS.API.STREAM.DELETE.{STATE}", b""),
                      (f"$JS.API.STREAM.PURGE.{STATE}", b""))
            for subject, payload in writes:
                await reader.publish(subject, payload)
            await reader.flush()

            async def all_refused():
                return len(refused) >= len(writes)
            await until(all_refused, 5, "the server refusing every write through the door")
            assert all("permissions violation" in str(error).lower() for error in refused), refused
            assert sorted(next(subject for subject, _ in writes if subject.lower() in str(error)) for error in refused) == \
                sorted(subject for subject, _ in writes)
            assert decode_node_state(await door_get(reader, STATE, NODE_SUBJECT)) == NODE

            # A confused deputy: the one allowed request, its reply named as a stored key or a local
            # program's subject. The reply lands in the reader's own account, never in API.
            program = await local(node)
            heard = []

            async def hear(message):
                heard.append(message.subject)
            await program.subscribe("probe.heard", cb=hear)
            await program.flush()
            ask = json.dumps({"last_by_subj": NODE_SUBJECT}).encode()
            for reply in (NODE_SUBJECT, "probe.heard"):
                await reader.publish(f"{NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.{STATE}", ask, reply=reply)
            await reader.flush()
            # One more round trip on the same connection: the server has answered both by now.
            assert decode_node_state(await door_get(reader, STATE, NODE_SUBJECT)) == NODE
            await program.flush()
            assert heard == []
            await program.close()
        finally:
            await reader.close()
        held = await _held(node)
        assert held is not None and decode_node_state(json.dumps(held["node"]).encode()) == NODE

        # The local user is admitted only on the loopback client port.
        with pytest.raises((nats.errors.Error, OSError)):
            await door(node, user="local", password="local")

    try:
        asyncio.run(run())
    finally:
        session.stop()
        node.stop()


def test_the_host_answers_reboot_from_central_and_hands_an_accepted_one_over_once(tmp_path):
    """Central's fleet-pipe NodeLink calls the Node's `reboot` across the leaf: an ask is answered what
    RebootAsks says of it, an accepted one alone is handed to HostCore's loop, after its answer, and one
    that does not decode (an old Central's) is answered as an error. Mutation probe: hand every ask over
    -> the same ask delivered twice reboots twice."""
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    asks, taken = RebootAsks(boot=NODE.boot), []
    session = host_session(NODE, url=node.client_url, reboot=asks.ask, accepted=lambda: taken.append(asks.take()))
    ask = NodeReboot(request_id="r-1", boot=NODE.boot, reason="install:v2.1.0")

    async def run():
        client = await central(hub, SERIAL)
        try:
            store = FileLinkStore(tmp_path / "link.jsonl")
            link = NodeLink(client, Pipe.FLEET, store, Projection())

            async def answer(asked: NodeReboot) -> NodeRebootOutcome:
                reply = await link.call(HOST_LINE, HOST_REBOOT_METHOD, encode_node_reboot(asked), timeout=1)
                return decode_node_reboot_answer(reply).outcome

            async def reached():
                with contextlib.suppress(HubUnavailable):
                    return await answer(ask.model_copy(update={"boot": "0" * 8 + NODE.boot[8:]}))
            assert await until(reached, 20, "the host answers reboot across the leaf") is NodeRebootOutcome.ALREADY_DONE
            assert await answer(ask) is NodeRebootOutcome.ACCEPTED
            assert await answer(ask) is NodeRebootOutcome.ALREADY_DONE

            await link.call(HOST_LINE, HOST_REBOOT_METHOD, b'{"reason":"an old Central"}', timeout=1)
            assert {"component": "host", "method": "reboot", "outcome": "error 500"} in store.actions("call")
            await asyncio.sleep(0.2)
            assert taken == [ask]
        finally:
            await client.close()

    hub.start()
    node.start()
    session.start()
    try:
        asyncio.run(run())
    finally:
        session.stop()
        node.stop()
        hub.stop()


def test_the_node_is_recorded_on_each_change_and_left_reading_cant_tell(tmp_path):
    """Acceptance 4: every change is one record beside the key, and the unit's stop step rewrites the key
    alone, `wrong` as Can't tell, the host line's other keys as they were."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))
    node.start()
    session = host_session(NODE, url=node.client_url, reboot=_refuse, accepted=lambda: None)
    session.start()
    line = HostLine.on(session)
    start = StartStep(step=StartStepName.DONE, failed=None)
    states = [NODE.model_copy(update={"start": start, "wrong": wrong}) for wrong in ((), (NodeFault.TOO_HOT,))]
    for state in (*states, states[-1]):
        line.node(state)

    async def recorded() -> list[NodeState]:
        client = await local(node)
        try:
            records = await client.jetstream().subscribe(f"{HOST_LINE}.{HOST_NODE_RECORD}", ordered_consumer=True)
            found = []
            with contextlib.suppress(nats.errors.TimeoutError):
                while True:
                    found.append(decode_node_state((await records.next_msg(timeout=1)).data))
            return found
        finally:
            await client.close()

    async def held() -> NodeState | None:
        keys = await _held(node)
        return None if keys is None else decode_node_state(json.dumps(keys["node"]).encode())

    async def newest():
        return await held() == states[-1]
    try:
        asyncio.run(until(newest, 10, "the Node's newest statement"))
        assert asyncio.run(recorded()) == states
        session.stop()
        assert write_last_word(url=node.client_url)
        assert asyncio.run(held()) == states[-1].model_copy(update={"wrong": CANT_TELL})
        assert asyncio.run(recorded()) == states
    finally:
        session.stop()
        node.stop()


def test_the_host_states_its_facts_and_metrics_on_its_line(tmp_path):
    """S4a part 2: HostLine puts the host's facts and every metric HostCore may post through the
    session's state table (their keys and byte caps), and a reader of the host line gets them."""
    node = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))
    node.start()
    session = host_session(NODE, url=node.client_url, reboot=_refuse, accepted=lambda: None)
    session.start()
    facts = HostFactsState(kernel_release="6.6.51+rpt-rpi-v8", interface="eth0", link_state="up",
                           address="192.168.1.40", base_tag=BASE_TAG, reset_cause="watchdog",
                           wall_clock="synchronised",
                           boot=BootReportV2((BootStageV2("handoff", "done", None, None, None),), (), 0))
    # A full observation's worth of rows: every family at its budget.
    rows = [(f"memory_peak:slice{i}", 1e9 + i, "bytes", "cgroup") for i in range(8)]
    rows += [(f"oom_kill:slice{i}", i, "count", "cgroup") for i in range(6)]
    rows += [(f"cpu_seconds:slice{i}", 1e6 + i / 1e6, "seconds", "cgroup") for i in range(9)]
    rows += [(f"gpu_seconds:queue{i}", 1e6 + i / 1e9, "seconds", "v3d") for i in range(8)]
    metrics = HostMetricsState(valid_metrics([("soc_temperature", 61.5, "celsius"), *rows]))
    line = HostLine.on(session)
    line.facts(facts)
    line.metrics(metrics)
    try:
        async def stated():
            client = await local(node)
            try:
                bucket = await client.jetstream().key_value("state_host")
                return (decode_host_facts_state((await bucket.get(HOST_FACTS_KEY)).value),
                        decode_host_metrics_state((await bucket.get(HOST_METRICS_KEY)).value))
            except (NotFoundError, nats.errors.Error):
                return None
            finally:
                await client.close()
        assert asyncio.run(until(stated, 10, "the host's facts and metrics on its line")) == (facts, metrics)
    finally:
        session.stop()
        node.stop()
