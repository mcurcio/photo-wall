"""What switches a display for the Pi, on the shipped node-bus.conf (decision 0065): at the Pi's door, by name,
it says what it did and can do nothing else; what the Pi asks is read as every reader of the door reads."""
from __future__ import annotations

import asyncio

import nats
import pytest
from integration.bus_servers import hub_server, node_server, until
from support.node_page import SERIAL

from appliance.display_host.bus import BusSwitchSink, SwitchMethod, display_session
from appliance.display_host.external_switch import ExternalSwitches, Outcome
from contracts.node_link import (
    NODE_DOOR_API_PREFIX,
    NODE_PAGE_METHODS,
    NODE_READER_USER,
    NODE_SWITCH_METHODS,
    NODE_SWITCH_USER,
)
from contracts.node_output import Power
from contracts.node_switch import (
    POWER_SWITCH_KEY,
    AnsweredAsk,
    SwitchSaid,
    decode_power_switches,
    encode_switch_said,
)
from nodeapi.buffers import state_prefix, state_stream
from nodeapi.envelope import SERVICE_ERROR_HEADER

OUTPUT = "HDMI-A-1"


@pytest.fixture
def bus(tmp_path):
    server = node_server(tmp_path, SERIAL, hub_server(tmp_path, [SERIAL]))      # its hub is never started
    server.start()
    yield server
    server.stop()


async def _at_the_door(bus, user: str, **options) -> nats.NATS:
    return await nats.connect(servers=[bus.door_url], user=user, password=user, allow_reconnect=False, **options)


def test_it_reads_the_ask_says_what_it_did_and_may_do_nothing_else(bus):
    """Mutation probe (P-switch-wide): allow the switch's user any other subject in node-bus.conf -> one is not
    refused."""
    switch, outcomes, refused = SwitchMethod(), [], []
    session = display_session("sha256:switch-test", url=bus.client_url, switch=switch)
    switches = ExternalSwitches(BusSwitchSink(session).put_switches)

    async def heard(error: Exception) -> None:
        refused.append(str(error).lower())

    async def run() -> None:
        session.start()
        assert await asyncio.to_thread(session.wait_attached, 15)
        reader, speaker = await _at_the_door(bus, NODE_READER_USER), await _at_the_door(bus, NODE_SWITCH_USER, error_cb=heard)

        async def stated():
            message = await reader.jetstream(prefix=NODE_DOOR_API_PREFIX).get_last_msg(
                state_stream("display"), state_prefix("display") + POWER_SWITCH_KEY)
            return decode_power_switches(message.data)
        assert (await stated()).ports == ()
        switches.ask(OUTPUT, Power.OFF, 0.0)

        async def asked():
            return (await stated()).ports or None
        [port] = await until(asked, 5, "the ask at the door")
        assert port.ask.wanted is Power.OFF
        said = SwitchSaid(output_id=OUTPUT, reads=Power.OFF, waiting=None,
                          answered=AnsweredAsk(ask=port.ask.id, followed=True))
        # Before the controllers run it is refused, so its sender says it again.
        early = await speaker.request(NODE_SWITCH_METHODS[0], encode_switch_said(said), timeout=5)
        assert SERVICE_ERROR_HEADER in (early.headers or {})
        switch.serve(lambda word: outcomes.append(switches.hear(word, 7.0)))
        reply = await speaker.request(NODE_SWITCH_METHODS[0], encode_switch_said(said), timeout=5)
        assert SERVICE_ERROR_HEADER not in (reply.headers or {})
        assert outcomes == [Outcome(OUTPUT, Power.OFF, True, Power.OFF, 7000)]

        for subject in (NODE_PAGE_METHODS[0], f"{state_prefix('display')}{POWER_SWITCH_KEY}", "display.record.power",
                        f"{NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.{state_stream('display')}", "$JS.API.STREAM.LIST"):
            await speaker.publish(subject, b"{}")
            await speaker.flush()

            async def said_no(subject=subject) -> bool:
                return any(subject.lower() in line and "permissions violation" in line for line in refused)
            await until(said_no, 5, f"{subject} refused, of {refused}")
        await reader.close()
        await speaker.close()
    try:
        asyncio.run(run())
    finally:
        session.stop()


def test_the_doors_reader_may_not_call_it(bus):
    refused = []

    async def heard(error: Exception) -> None:
        refused.append(str(error).lower())

    async def run() -> None:
        reader = await _at_the_door(bus, NODE_READER_USER, error_cb=heard)
        await reader.publish(NODE_SWITCH_METHODS[0], b"{}")
        await reader.flush()

        async def said_no() -> bool:
            return any("permissions violation" in line for line in refused)
        await until(said_no, 5, "the method refused to the reader")
        await reader.close()
    asyncio.run(run())
