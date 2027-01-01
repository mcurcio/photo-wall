"""A process's own watch of every Node answers as the worker's links drain it (decision 0042).

A real hub on Fleet's generated configuration, a real Node bus on the shipped configuration, and two
real Node sessions on both pipes (`display`, fleet; `content`, show). The worker's two NodeLinks
supervisors drain the Node, a test judge keeping what they took (support/heard_states.py); beside
them, `NodeWatches` keep the same Node in a `NodeStateMirror`. Every reader of
`central/infra/node_link_latest.py` gets the same values from either source: 1. after the first values and a change; 2. after a key is removed (a KV
operation, read as removed); 3. after the bus is killed and starts empty, when neither keeps a value
of the ended bus (decision 0038); 4. a retired Node's watch stops and its values go. Each value heard
reaches the mirror's `heard` callbacks.

Mutation probes: keep the old epoch's values in `NodeStateMirror._stated` -> 3 fails; drop the
KV_OPERATION_HEADER check -> 2 fails; skip `forget` in `NodeWatches._stop` -> 4 fails.
"""
from __future__ import annotations

import asyncio

from integration.bus_servers import (
    hub_server,
    leaf_connections,
    line_slices,
    local,
    node_server,
    until,
)
from support.devices import seed_device
from support.heard_states import HeardStates

from central.content_catalog.catalog import device_id_for_serial
from central.db import Database
from central.fleet.node_watches import NodeWatches
from central.infra.node_link_latest import latest_by_key_in, read_from
from central.infra.node_link_store import PgLinkStores
from central.infra.node_links import NodeLinks
from central.infra.node_state_mirror import NodeStateMirror
from contracts.node_link import Pipe, account_id
from nodeapi.buffers import Slice, event_buffer
from nodeapi.envelope import MethodCall
from nodeapi.node import NodeSession, Release

SERIAL = "serial-mirror"
DEVICE_ID = device_id_for_serial(SERIAL)
DISPLAY = Release("1.0.0", "sha256:display-release", {"display": 1})
CONTENT = Release("1.0.0", "sha256:content-release", {"content": 1})
KEYS = (("display", "state0"), ("display", "birth"), ("content", "state0"), ("content", "birth"))
SECONDS = 30


async def _echo(call: MethodCall) -> bytes:
    return b"said " + call.payload


class _Wakes:
    """`central.fleet.node_watches.Wakes` a test wakes by hand."""

    def __init__(self) -> None:
        self._count = 0
        self._changed = asyncio.Event()

    def count(self) -> int:
        return self._count

    async def after(self, seen: int) -> int:
        while self._count == seen:
            self._changed.clear()
            await self._changed.wait()
        return self._count

    def wake(self) -> None:
        self._count += 1
        self._changed.set()


class _Projection:
    """No desired documents: the links only record."""

    def source(self, serial, pipe):
        return self

    async def documents(self, stream):
        return {}

    async def changed(self):
        await asyncio.Event().wait()


def _answers(db: Database, mirror: NodeStateMirror) -> dict:
    """What every reader gets, per key: (device, sequence, removed, value), through `mirror`."""
    undo = read_from(mirror)
    try:
        with db.transaction() as conn:
            found = latest_by_key_in(conn, KEYS, of_players=False)
    finally:
        undo()
    return {key: [(value.device_id, value.seq, value.removed, value.data) for value in values]
            for key, values in found.items()}


def test_a_process_reads_what_a_node_states_as_the_worker_drains_it(database, tmp_path):
    with database.transaction() as conn:
        seed_device(conn, DEVICE_ID, SERIAL)
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    slices = line_slices()
    display = NodeSession("display", slices["display"], DISPLAY, url=node.client_url)
    # As appliance/content/runner.py: a component that is asked keeps records, each call one of them.
    events, *kept = slices["content"].buffers
    asked = Slice("content", (event_buffer("content", "record", events.max_bytes), *kept))
    content = NodeSession("content", asked, CONTENT, url=node.client_url,
                          methods={"echo": _echo})
    hub.start()
    node.start()
    heard: list[tuple[str, str, int]] = []
    drained = HeardStates()
    mirror = NodeStateMirror(heard=(lambda device_id, stream, reads: heard.append((device_id, stream, len(reads))),))

    async def linked() -> None:
        async def check():
            return account_id(SERIAL) in leaf_connections(hub)
        await until(check, 15, "the Node's leaf links")

    async def agree(what: str, expect=None) -> dict:
        async def check():
            recorded = await asyncio.to_thread(_answers, database, drained.mirror)
            mirrored = await asyncio.to_thread(_answers, database, mirror)
            if recorded != mirrored or (expect is not None and not expect(recorded)):
                return None
            return recorded
        return await until(check, SECONDS, what)

    async def run() -> None:
        await linked()
        node_client = await local(node)
        stores = PgLinkStores(database, drained.judges())
        links = [NodeLinks(pipe, hub.client_url, stores, _Projection()) for pipe in (Pipe.FLEET, Pipe.SHOW)]
        stop = asyncio.Event()
        running = [asyncio.create_task(supervisor.run(stop)) for supervisor in links]
        wakes = _Wakes()
        watches = NodeWatches(database, hub.client_url, mirror)
        watching = asyncio.create_task(watches.run(wakes))
        try:
            display.start()
            content.start()
            for supervisor in links:
                await supervisor.track([SERIAL])

            # 1. The first values, then a change.
            display.state.put("state0", b"on")
            content.state.put("state0", b"seen")
            await agree("both sources hold the first values",
                        lambda found: [value[3] for value in found["display", "state0"]] == [b"on"]
                        and [value[3] for value in found["content", "state0"]] == [b"seen"])
            assert watches.watched == {SERIAL}
            display.state.put("state0", b"off")
            await agree("both sources hold the change",
                        lambda found: [value[3] for value in found["display", "state0"]] == [b"off"])
            assert any(stream == "KV_state_display" and device_id == DEVICE_ID for device_id, stream, _ in heard)

            # Asked over the watch's own connection, by the process that runs it; no answer is None.
            assert await watches.call(DEVICE_ID, "content", "echo", b"hello", timeout=5) == b"said hello"
            assert await watches.call(DEVICE_ID, "content", "unknown", b"", timeout=5) is None
            assert await watches.call("device-unknown", "content", "echo", b"", timeout=5) is None

            # 2. A removed key reads as removed from both.
            bucket = await node_client.jetstream().key_value("state_content")
            await bucket.delete("state0")
            await agree("both sources read the key removed",
                        lambda found: [value[2] for value in found["content", "state0"]] == [True])

            # 3. The bus is killed and starts empty: nothing of the ended bus is kept by either.
            ended = {key: values for key, values in (await agree("before the kill")).items()}
            await node_client.close()
            node.crash()
            node.start()
            await linked()
            node_client = await local(node)
            # Each component's birth comes back on its own, so both are waited for.
            births = (("display", "birth"), ("content", "birth"))
            await agree(
                "both sources hold only the new bus's values",
                lambda found: all(found[key] and not set(found[key]) & set(ended[key]) for key in births))

            # 4. A retired Node's watch stops and its values go.
            with database.transaction() as conn:
                conn.execute("UPDATE devices SET retired_at = 2.0 WHERE device_id = %s", (DEVICE_ID,))
            wakes.wake()

            async def stopped():
                return not watches.watched and mirror.newest(DEVICE_ID, "KV_state_display",
                                                             "$KV.state_display.birth") is None
            await until(stopped, SECONDS, "the retired Node's watch stops and its values go")
            assert not watching.done()
            assert await watches.call(DEVICE_ID, "content", "echo", b"", timeout=5) is None
        finally:
            for session in (display, content):
                await asyncio.to_thread(session.stop)
            watching.cancel()
            await asyncio.gather(watching, return_exceptions=True)
            stop.set()
            await asyncio.wait_for(asyncio.gather(*running), SECONDS)
            await node_client.close()

    try:
        asyncio.run(run())
    finally:
        node.stop()
        hub.stop()
