"""The Pi's own page over a Node's real bus (decision 0055): read as the bus's `page`, whom the server
itself refuses every write, method and stream; an empty bus and one that is away.

Mutation probe: give the page any other publish permission in node-bus.conf."""
from __future__ import annotations

import asyncio
import html
import time

import nats
import pytest
from integration.bus_servers import hub_server, local, node_server, until
from support.node_page import SERIAL, well
from support.node_statements import frame_report, node_state, port_out, port_state

from appliance.page.central import CentralCheck
from appliance.page.runner import draw
from appliance.page.statements import HISTORY, LATEST, statements
from contracts.layers import NodeFault, PortConnection
from contracts.node_link import NODE_DOOR_API_PREFIX, NODE_PAGE_USER
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.stored import HISTORY_SPAN, BusAway, read_stored, state_address


@pytest.fixture
def bus(tmp_path):
    server = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))      # its hub is never started
    server.start()
    yield server
    server.stop()


def read(bus, timeout: float = 3):
    return statements(asyncio.run(read_stored(LATEST, HISTORY, url=bus.client_url, timeout=timeout)))


def test_what_the_layers_state_is_read_with_its_changes_in_order(bus):
    asyncio.run(well().says(port_out(), 90).says(port_state(), 30).frames(frame_report("kitchen")).put_on(bus))
    found = read(bus)
    assert found.node == node_state(SERIAL) and found.ports[0].port == port_state() and found.ports[0].frame is not None
    assert [kept.said.connection for kept in found.records.ports] == [
        PortConnection.CONNECTED, PortConnection.DISCONNECTED, PortConnection.CONNECTED]
    assert found.records.cut is None
    assert abs(found.records.node[0].at - time.time()) < 60


def test_a_key_its_layer_took_back_is_not_there(bus):
    async def take_back() -> None:
        await well().put_on(bus)
        client = await local(bus)
        bucket = state_stream("host").removeprefix("KV_")
        await (await client.jetstream().key_value(bucket)).delete("node")
        await client.close()
    asyncio.run(take_back())
    latest = asyncio.run(read_stored(LATEST, url=bus.client_url, timeout=3)).latest
    assert state_address("host", "node") not in latest and state_address("apps", "player") in latest


def test_a_history_reaches_its_span_back_and_no_further(bus):
    node = well()
    for index in range(HISTORY_SPAN + 20):
        node.says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,) if index % 2 else ()), 500 - index)
    asyncio.run(node.put_on(bus))
    found = read(bus).records
    assert len(found.node) == HISTORY_SPAN and found.cut == found.node[0].at


def test_an_empty_bus_says_nothing_and_one_that_is_away_is_said(bus):
    found = read(bus)
    assert (found.node, found.player, found.ports, found.records.node) == (None, None, (), ())
    bus.crash()
    with pytest.raises(BusAway):
        read(bus)
    page = asyncio.run(draw(CentralCheck(lambda: None, lambda _origin: True), url=bus.client_url)).decode()
    assert "message bus could not be read just now" in html.unescape(page)


def test_a_bus_that_hangs_costs_a_visitor_no_more_than_the_timeout(bus):
    bus.pause()
    try:
        started = time.monotonic()
        with pytest.raises(BusAway):
            read(bus, timeout=1)
        assert time.monotonic() - started < 3
    finally:
        bus.resume()


def test_the_server_refuses_the_page_every_write_and_stream_and_every_method_but_its_own(bus):
    asyncio.run(well().put_on(bus))
    before, refused = read(bus), []

    async def heard(error: Exception) -> None:
        refused.append(str(error).lower())

    async def said(subject: str) -> bool:
        return any(subject.lower() in line and "permissions violation" in line for line in refused)

    async def attempt() -> None:
        client = await nats.connect(servers=[bus.client_url], user=NODE_PAGE_USER, password=NODE_PAGE_USER,
                                    allow_reconnect=False, error_cb=heard)
        for subject in (f"{state_prefix('host')}node", "host.record.node", "host.method.reboot", "apps.method.restart",
                        f"$JS.API.STREAM.DELETE.{state_stream('host')}", f"$JS.API.STREAM.PURGE.{state_stream('host')}",
                        f"{NODE_DOOR_API_PREFIX}.STREAM.DELETE.{state_stream('host')}",
                        f"{NODE_DOOR_API_PREFIX}.STREAM.CREATE.mine",
                        f"{NODE_DOOR_API_PREFIX}.CONSUMER.CREATE.{state_stream('host')}"):
            await client.publish(subject, b"{}")
            await client.flush()
            await until(lambda subject=subject: said(subject), 5, f"{subject} refused, of {refused}")
        await client.close()
    asyncio.run(attempt())
    assert read(bus) == before
