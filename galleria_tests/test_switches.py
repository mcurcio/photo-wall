"""A display Home Assistant switches for a Node (decision 0065): the Node's ask, carried out once with the switch
Central names, and what the switch then did, said to the Node. The Node is a fake at the two seams of its door
(read_pi, say_switch); the door itself is test_doors.py's."""
from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from conftest import FakeDoor, FakePis, wire
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.galleria import contract
from custom_components.galleria.switches import FOLLOW_SECONDS

TV = "switch.fireplace_tv"
PORT = "HDMI-A-1"
OFF_ASK, ON_ASK = "0" * 8 + "-0000-4000-8000-" + "0" * 12, "1" * 8 + "-0000-4000-8000-" + "0" * 12


class Node:
    """The Node p1 and its one TV: it keeps the newest word on its switch, as the real one does."""

    def __init__(self, hass: HomeAssistant, pis: FakePis, door: FakeDoor) -> None:
        self.hass, self.pis, self.door = hass, pis, door
        self.ask: dict[str, Any] | None = None
        self.said: dict[str, Any] | None = None
        self.heard: list[dict[str, Any]] = []
        self.deaf = False
        self.now = 1000.0
        self.calls: list[tuple[str, str]] = []
        self.follows = True
        self.error: Exception | None = None
        self.maps(TV)
        for service in ("turn_on", "turn_off"):
            hass.services.async_register("switch", service, self._called)

    async def _called(self, call: ServiceCall) -> None:
        self.calls.append((call.service, call.data["entity_id"][0] if isinstance(call.data["entity_id"], list)
                           else call.data["entity_id"]))
        if self.error is not None:
            raise self.error
        if self.follows:
            self.hass.states.async_set(TV, "on" if call.service == "turn_on" else "off")

    def maps(self, entity_id: str | None) -> None:
        self.door.state[contract.DISPLAY_SWITCHES_KEY] = wire(contract.DISPLAY_SWITCHES_KEY, {"switches": [
            {"serial": "p2", "output_id": PORT, "entity_id": "switch.another"},
            *([] if entity_id is None else [{"serial": "p1", "output_id": PORT, "entity_id": entity_id}])]})

    def asks(self, ask_id: str, wanted: str) -> None:
        self.ask = {"id": ask_id, "wanted": wanted}

    async def told(self, serial: str, address: str, said: dict[str, Any]) -> bool:
        assert (serial, address) == ("p1", "10.0.0.1")
        contract.encode_switch_said(said)
        self.heard.append(said)
        if not self.deaf:
            self.said = said
        return not self.deaf

    async def read(self, entry: MockConfigEntry, *, settle: bool = True) -> None:
        """Central read, then the Node."""
        self.pis.set("p1", switches={"ports": [] if self.ask is None else [
            {"output_id": PORT, "ask": self.ask, "said": self.said}]})
        await entry.runtime_data.central.async_refresh()
        await entry.runtime_data.pis["p1"].async_refresh()
        if settle:
            await self.hass.async_block_till_done()
        self.now += 5


@pytest.fixture
def node(hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis, door: FakeDoor) -> Iterator[Node]:
    node = Node(hass, pis, door)
    with (patch("custom_components.galleria.coordinator.say_switch", node.told),
          patch("custom_components.galleria.coordinator.time.monotonic", lambda: node.now)):
        yield node


async def test_an_ask_is_sent_once_and_answered_by_what_the_switch_then_reads(hass: HomeAssistant, entry: MockConfigEntry,
                                                                            node: Node) -> None:
    hass.states.async_set(TV, "on")
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    assert node.calls == [("turn_off", TV)]
    await node.read(entry)
    assert node.said == {"output_id": PORT, "reads": "off", "waiting": None,
                         "answered": {"ask": OFF_ASK, "followed": True}}
    heard = len(node.heard)
    await node.read(entry)
    assert len(node.calls) == 1 and len(node.heard) == heard       # nothing new: nothing said
    hass.states.async_set(TV, "on")                                 # a person, by hand
    await node.read(entry)
    assert node.said["reads"] == "on" and node.said["answered"]["followed"] and len(node.calls) == 1
    node.asks(ON_ASK, "on")
    await node.read(entry)
    assert node.calls[1:] == [("turn_on", TV)]                      # sent though it already reads on


async def test_a_switch_that_never_reads_as_asked_did_not_follow_and_is_not_sent_again(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    node.follows = False
    hass.states.async_set(TV, "on")
    node.asks(OFF_ASK, "off")
    while node.now < 1000 + FOLLOW_SECONDS:
        await node.read(entry)
        assert node.said is None or node.said["answered"] is None
    await node.read(entry)
    assert node.said["answered"] == {"ask": OFF_ASK, "followed": False} and node.said["reads"] == "on"
    await node.read(entry)
    assert len(node.calls) == 1


async def test_a_call_home_assistant_refuses_did_not_follow_whatever_the_switch_reads(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    node.error = HomeAssistantError("no")
    hass.states.async_set(TV, "off")
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    assert node.said["answered"] == {"ask": OFF_ASK, "followed": False}


async def test_an_unavailable_switch_is_waited_for_and_then_sent_the_newest_ask_only(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    hass.states.async_set(TV, "unavailable")
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    assert (node.said["waiting"], node.said["reads"], node.calls) == ("switch-offline", None, [])
    node.asks(ON_ASK, "on")
    await node.read(entry)
    hass.states.async_set(TV, "off")
    await node.read(entry)
    await node.read(entry)
    assert node.calls == [("turn_on", TV)]
    assert node.said == {"output_id": PORT, "reads": "on", "waiting": None, "answered": {"ask": ON_ASK, "followed": True}}


async def test_no_switch_chosen_is_said_and_the_ask_waits_for_one(hass: HomeAssistant, entry: MockConfigEntry,
                                                                 node: Node) -> None:
    hass.states.async_set(TV, "on")
    node.maps(None)
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    assert node.said["waiting"] == "no-switch-chosen" and node.calls == []
    node.maps(TV)
    await node.read(entry)
    assert node.calls == [("turn_off", TV)]


async def test_a_central_that_names_no_switches_at_all_is_not_taken_for_none_chosen(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    del node.door.state[contract.DISPLAY_SWITCHES_KEY]
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    assert node.heard == [] and node.calls == []


async def test_what_the_node_did_not_take_is_said_again_and_the_switch_not_sent_again(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    hass.states.async_set(TV, "on")
    node.deaf = True
    node.asks(OFF_ASK, "off")
    for _ in range(3):
        await node.read(entry)
    node.deaf = False
    await node.read(entry)
    assert node.said["answered"] == {"ask": OFF_ASK, "followed": True} and len(node.calls) == 1


async def test_the_switch_works_while_central_is_away(hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    hass.states.async_set(TV, "on")
    await node.read(entry)
    node.door.down = True
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    await node.read(entry)
    assert node.calls == [("turn_off", TV)] and node.said["answered"]["followed"]


async def test_a_slow_switch_finishes_its_work_and_the_next_ask_waits_for_it(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    """A switch may be a script: send the remote's off, wait, then cut the plug.
    Mutation probe: cancel the call after a limit -> the plug is never cut."""
    done: list[str] = []
    release = asyncio.Event()

    async def slow(call: ServiceCall) -> None:
        await release.wait()
        done.append("off")
        hass.states.async_set(TV, "off")

    hass.services.async_register("switch", "turn_off", slow)
    hass.states.async_set(TV, "on")
    node.asks(OFF_ASK, "off")
    await node.read(entry, settle=False)
    node.asks(ON_ASK, "on")
    await node.read(entry, settle=False)
    assert (done, node.calls) == ([], [])             # not two at once
    release.set()
    await hass.async_block_till_done()
    await node.read(entry)
    await node.read(entry)
    assert done == ["off"] and node.calls == [("turn_on", TV)]
    assert node.said["answered"] == {"ask": ON_ASK, "followed": True}


async def test_a_switch_that_reads_unknown_until_it_is_used_is_used(
        hass: HomeAssistant, entry: MockConfigEntry, node: Node) -> None:
    hass.states.async_set(TV, "unknown")
    node.asks(OFF_ASK, "off")
    await node.read(entry)
    await node.read(entry)
    assert node.calls == [("turn_off", TV)] and node.said["answered"]["followed"]
