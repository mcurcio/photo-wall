"""Galleria in Home Assistant, at its transport seams (conftest.py): the devices Central's state names,
what it publishes, Install, and the Frames read from the Pi Central names."""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import (
    ANSWERED,
    EPOCH,
    LATEST,
    ORIGIN,
    FakeDoor,
    FakePis,
    birth,
    display_state,
    node_state,
    player_state,
    port_state,
    wire,
)
from homeassistant import config_entries
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import async_get_integration
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.galleria import contract
from custom_components.galleria.const import CONF_ORIGIN, DOMAIN
from custom_components.galleria.door import CentralDoor, DoorUnavailable
from custom_components.galleria.pi import PortReading


async def settle(hass: HomeAssistant) -> None:
    """Every tracked task done, and the publisher's queue (a background task) drained."""
    await hass.async_block_till_done()
    for _ in range(5):
        await asyncio.sleep(0)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str:
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)
    assert found is not None, unique_id
    return found


def state_of(hass: HomeAssistant, platform: str, unique_id: str) -> Any:
    return hass.states.get(entity_id(hass, platform, unique_id))


async def read_all(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    runtime = entry.runtime_data
    await runtime.central.async_refresh()
    for reader in runtime.pis.values():
        await reader.async_refresh()
    await settle(hass)


# ---- I1: the devices ----

async def test_an_entry_creates_central_the_installation_a_device_per_node_and_a_frame_per_frame(
        hass: HomeAssistant, entry: MockConfigEntry) -> None:
    devices = dr.async_get(hass)
    central = devices.async_get_device(identifiers={(DOMAIN, f"central:{ORIGIN}")})
    installation = devices.async_get_device(identifiers={(DOMAIN, f"installation:{ORIGIN}")})
    assert central is not None and installation is not None
    for identifier in ("player:p1", "player:p2", "frame:frame-1", "frame:frame-2", "frame:frame-3"):
        device = devices.async_get_device(identifiers={(DOMAIN, identifier)})
        assert device is not None, identifier
        assert device.via_device_id == installation.id
    node = devices.async_get_device(identifiers={(DOMAIN, "player:p1")})
    assert (node.name, node.model, node.serial_number) == ("Hall Pi", "Raspberry Pi 5", "p1")
    assert state_of(hass, "sensor", f"galleria_{ORIGIN}_central_version").state == "0.35.0"
    assert state_of(hass, "binary_sensor", f"galleria_{ORIGIN}_hub_connected").state == STATE_ON
    overheads = state_of(hass, "sensor", f"galleria_{ORIGIN}_room_light_overheads")
    assert (overheads.state, overheads.attributes["level"], overheads.attributes["kelvin"]) == ("on", 0.5, 2700)
    assert state_of(hass, "sensor", f"galleria_{ORIGIN}_room_light_lamp").state == "not_reported"
    # a light meter only on the Pi whose host writes one
    assert float(state_of(hass, "sensor", "galleria_player_p1_light_meter").state) == 120.0
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "galleria_player_p2_light_meter") is None


async def test_a_pi_central_lists_later_gets_its_devices(hass: HomeAssistant, entry: MockConfigEntry,
                                                         door: FakeDoor, pis: FakePis) -> None:
    door.state[contract.INSTALLATION_KEY] = wire(contract.INSTALLATION_KEY, {
        "frames": [{"id": "frame-9", "name": "New", "driven_by": {"serial": "p9", "output_id": "HDMI-A-2",
                                                                   "generation": 1}}],
        "players": [{"serial": "p9", "name": "New Pi", "address": "10.0.0.9"}]})
    pis.readings["p9"] = pis.readings["p1"]
    await read_all(hass, entry)
    devices = dr.async_get(hass)
    assert devices.async_get_device(identifiers={(DOMAIN, "player:p9")}) is not None
    assert devices.async_get_device(identifiers={(DOMAIN, "frame:frame-9")}) is not None
    assert ("p9", "10.0.0.9") in pis.calls


async def test_a_rename_in_central_renames_the_devices_and_keeps_every_entity_id(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    """A Node and a Frame given the same name both take it (decision 0064); their models tell them apart."""
    registry, devices = er.async_get(hass), dr.async_get(hass)
    before = {each.unique_id: each.entity_id for each in er.async_entries_for_config_entry(registry, entry.entry_id)}
    listing = json.loads(door.state[contract.INSTALLATION_KEY])
    listing["frames"][0]["name"] = listing["players"][0]["name"] = "Mantel"
    door.state[contract.INSTALLATION_KEY] = wire(contract.INSTALLATION_KEY, listing)
    await read_all(hass, entry)
    node, frame = (devices.async_get_device(identifiers={(DOMAIN, identifier)}) for identifier in ("player:p1", "frame:frame-1"))
    assert [(each.name, each.model) for each in (node, frame)] == [("Mantel", "Raspberry Pi 5"), ("Mantel", "Frame")]
    assert {each.unique_id: each.entity_id for each in er.async_entries_for_config_entry(registry, entry.entry_id)} == before
    assert state_of(hass, "sensor", NODE_P1).name == "Mantel Node"


# ---- I2: what Galleria publishes ----

async def test_a_light_turned_on_is_published_under_its_entity_id(hass: HomeAssistant, entry: MockConfigEntry,
                                                                   door: FakeDoor) -> None:
    hass.states.async_set("light.test", STATE_ON, {"brightness": 128, "color_mode": "color_temp",
                                                   "color_temp_kelvin": 2700, "rgb_color": (255, 180, 100),
                                                   "friendly_name": "Test"})
    hass.states.async_set("sensor.lux", "12.5", {"device_class": "illuminance", "friendly_name": "Lux"})
    hass.states.async_set("sensor.temperature", "21", {"device_class": "temperature"})
    hass.states.async_set("switch.fan", STATE_ON, {"friendly_name": "Fan"})   # a smart plug: an on/off light
    await settle(hass)
    assert ("light.test", {"kind": "light", "name": "Test", "on": True, "brightness": 128,
                           "colour": {"kind": "kelvin", "kelvin": 2700.0}}) in door.published
    assert ("sensor.lux", {"kind": "illuminance", "name": "Lux", "lux": 12.5}) in door.published
    assert ("switch.fan", {"kind": "light", "name": "Fan", "on": True, "brightness": None,
                           "colour": None}) in door.published
    assert "sensor.temperature" not in {entity for entity, _ in door.published}

    door.published.clear()
    hass.states.async_set("light.test", STATE_OFF, {"friendly_name": "Test"})
    hass.states.async_set("sensor.lux", STATE_UNAVAILABLE, {"device_class": "illuminance", "friendly_name": "Lux"})
    hass.states.async_set("switch.fan", STATE_OFF, {"friendly_name": "Fan"})
    await settle(hass)
    assert door.published == [
        ("light.test", {"kind": "light", "name": "Test", "on": False, "brightness": None, "colour": None}),
        ("sensor.lux", {"kind": "unavailable", "entity_kind": "illuminance", "name": "Lux"}),
        ("switch.fan", {"kind": "light", "name": "Fan", "on": False, "brightness": None, "colour": None})]


async def test_the_sun_s_sky_colour_temperature_is_published_as_a_colour_temperature(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    """Home Assistant's real shape: a template sensor in K with no device class and a measurement
    state class. Its kelvin goes as stated (never bounded or rounded); a temperature in K is not one."""
    sky = {"unit_of_measurement": "K", "state_class": "measurement", "friendly_name": "Sun Sky color temperature"}
    hass.states.async_set("sensor.sun_sky_color_temperature", "4321.5", sky)
    hass.states.async_set("sensor.hot", "45000", {"unit_of_measurement": "K", "friendly_name": "Hot"})
    hass.states.async_set("sensor.kiln", "1500", {"unit_of_measurement": "K", "device_class": "temperature"})
    await settle(hass)
    assert ("sensor.sun_sky_color_temperature", {"kind": "colour-temperature", "name": "Sun Sky color temperature",
                                                 "kelvin": 4321.5}) in door.published
    assert ("sensor.hot", {"kind": "colour-temperature", "name": "Hot", "kelvin": 45000.0}) in door.published
    assert "sensor.kiln" not in {entity for entity, _ in door.published}
    door.published.clear()
    hass.states.async_set("sensor.sun_sky_color_temperature", "not a number", sky)
    hass.states.async_set("sensor.hot", "-3", {"unit_of_measurement": "K", "friendly_name": "Hot"})
    await settle(hass)
    hass.states.async_set("sensor.sun_sky_color_temperature", STATE_UNAVAILABLE, sky)
    await settle(hass)
    assert door.published == [
        ("sensor.sun_sky_color_temperature", {"kind": "colour-temperature", "name": "Sun Sky color temperature",
                                              "kelvin": None}),
        ("sensor.hot", {"kind": "colour-temperature", "name": "Hot", "kelvin": None}),
        ("sensor.sun_sky_color_temperature", {"kind": "unavailable", "entity_kind": "colour-temperature",
                                              "name": "Sun Sky color temperature"})]


LIFX = {"supported_color_modes": ["color_temp", "hs"], "min_color_temp_kelvin": 1500,
        "max_color_temp_kelvin": 9000, "friendly_name": "Window lamp"}


async def test_a_bulb_states_its_colour_by_its_colour_mode(hass: HomeAssistant, entry: MockConfigEntry,
                                                           door: FakeDoor) -> None:
    """A LIFX bulb fills every colour attribute; Galleria states only its mode's: kelvin in color_temp
    (the rgb Home Assistant works out is left), rgb in hs, none when off."""
    hass.states.async_set("light.fam_window", STATE_ON, {
        **LIFX, "color_mode": "color_temp", "brightness": 255, "color_temp_kelvin": 3500,
        "hs_color": (27.0, 47.0), "rgb_color": (255, 196, 135), "xy_color": (0.43, 0.38)})
    await settle(hass)
    hass.states.async_set("light.fam_window", STATE_ON, {
        **LIFX, "color_mode": "hs", "brightness": 255, "color_temp_kelvin": None,
        "hs_color": (240.0, 100.0), "rgb_color": (0, 0, 255), "xy_color": (0.136, 0.04)})
    await settle(hass)
    hass.states.async_set("light.fam_window", STATE_OFF, {
        **LIFX, "color_mode": None, "brightness": None, "color_temp_kelvin": None, "hs_color": None,
        "rgb_color": None, "xy_color": None})
    await settle(hass)
    assert [state for entity, state in door.published if entity == "light.fam_window"] == [
        {"kind": "light", "name": "Window lamp", "on": True, "brightness": 255,
         "colour": {"kind": "kelvin", "kelvin": 3500.0}},
        {"kind": "light", "name": "Window lamp", "on": True, "brightness": 255, "colour": {"kind": "rgb", "rgb": [0, 0, 255]}},
        {"kind": "light", "name": "Window lamp", "on": False, "brightness": None, "colour": None}]


async def test_a_bulb_not_in_a_colour_mode_or_off_states_no_colour(hass: HomeAssistant, entry: MockConfigEntry,
                                                                   door: FakeDoor) -> None:
    """Only color_temp states a kelvin and only a colour mode an rgb, whatever else Home Assistant
    fills: brightness and onoff modes state none, and so does an off bulb that still names a mode.
    A colour mode's rgb goes as Home Assistant states it, all zeros too: Central judges its range."""
    filled = {"color_temp_kelvin": 3500, "hs_color": (27.0, 47.0), "rgb_color": (255, 196, 135),
              "xy_color": (0.43, 0.38)}
    for brightness, mode in ((100, "brightness"), (120, "onoff")):
        hass.states.async_set("light.fam_window", STATE_ON, {**LIFX, "color_mode": mode, "brightness": brightness,
                                                            **filled})
        await settle(hass)
    hass.states.async_set("light.fam_window", STATE_OFF, {**LIFX, "color_mode": "color_temp", "brightness": None,
                                                         **filled})
    await settle(hass)
    hass.states.async_set("light.fam_window", STATE_ON, {**LIFX, "color_mode": "rgb", "brightness": 50,
                                                        **filled, "rgb_color": (0, 0, 0)})
    await settle(hass)
    assert [state for entity, state in door.published if entity == "light.fam_window"] == [
        {"kind": "light", "name": "Window lamp", "on": True, "brightness": 100, "colour": None},
        {"kind": "light", "name": "Window lamp", "on": True, "brightness": 120, "colour": None},
        {"kind": "light", "name": "Window lamp", "on": False, "brightness": None, "colour": None},
        {"kind": "light", "name": "Window lamp", "on": True, "brightness": 50, "colour": {"kind": "rgb", "rgb": [0, 0, 0]}}]


async def test_a_birth_the_hub_did_not_take_publishes_nothing_until_the_next_read(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    """Galleria's birth goes first; when the hub does not take it, no state goes into that epoch and
    none is kept as published, so the next read publishes the birth and every state again."""
    hass.states.async_set("light.test", STATE_ON, {"brightness": 10, "friendly_name": "Test"})
    await settle(hass)
    door.published.clear()
    door.births.clear()
    door.state[contract.STATES_EPOCH_KEY] = wire(contract.STATES_EPOCH_KEY, {"epoch": "f" * 32})
    door.births_refused = 1
    await read_all(hass, entry)
    assert (door.published, door.births) == ([], [])
    assert entry.runtime_data.publisher.published_epoch is None
    await read_all(hass, entry)
    assert len(door.births) == 1 and [entity for entity, _ in door.published] == ["light.test"]
    assert entry.runtime_data.publisher.published_epoch == "f" * 32


async def test_galleria_s_birth_goes_with_every_publish_of_all_states(hass: HomeAssistant, entry: MockConfigEntry,
                                                                      door: FakeDoor) -> None:
    """On start and with every publish of all states: its manifest's version and every kind it publishes."""
    manifest = (await async_get_integration(hass, DOMAIN)).version
    expected = {"component": "galleria", "version": str(manifest),
                "contract": contract.GALLERIA_CONTRACT,
                "kinds": ["light", "illuminance", "colour-temperature"], "connection": {"server": "NHUB", "client": 7}}
    assert door.births == [expected]
    door.state[contract.STATES_EPOCH_KEY] = wire(contract.STATES_EPOCH_KEY, {"epoch": "e" * 32})
    await read_all(hass, entry)
    assert door.births == [expected, expected]


async def test_a_reconnect_puts_the_birth_of_the_new_connection_then_every_state(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    """Each reconnect is a new hub connection: Galleria names it in a new birth first, then restates
    every state (Central marked Home Assistant's lights "link closed" when the old one closed; each
    clears as its state is restated), in the same states epoch."""
    hass.states.async_set("light.test", STATE_ON, {"brightness": 10, "friendly_name": "Test"})
    await settle(hass)
    door.published.clear()
    door.births.clear()
    door.connection = {"server": "NHUB", "client": 8}
    await door.reconnected()
    await settle(hass)
    assert [birth["connection"] for birth in door.births] == [{"server": "NHUB", "client": 8}]
    assert [entity for entity, _ in door.published] == ["light.test"]


async def test_no_birth_goes_while_no_connection_is_open(hass: HomeAssistant, entry: MockConfigEntry,
                                                         door: FakeDoor) -> None:
    """A birth names its connection: while none is open, nothing goes and every state goes later."""
    door.births.clear()
    door.connection = None
    door.state[contract.STATES_EPOCH_KEY] = wire(contract.STATES_EPOCH_KEY, {"epoch": "e" * 32})
    await read_all(hass, entry)
    assert door.births == [] and entry.runtime_data.publisher.published_epoch is None


async def test_galleria_s_own_entities_are_never_published(hass: HomeAssistant, entry: MockConfigEntry,
                                                            door: FakeDoor, pis: FakePis) -> None:
    pis.set("p1", light_meter={"reading": {"kind": "measured", "lux": 300.0}},
            frames=(contract_report := {"frame_id": "frame-1", "generation": 3, "output_id": "HDMI-A-1",
                                        "showing": True, "light_lux": 99.0},))
    await read_all(hass, entry)
    assert float(state_of(hass, "sensor", "galleria_player_p1_light_meter").state) == 300.0
    assert float(state_of(hass, "sensor", "galleria_frame_frame-1_light").state) == contract_report["light_lux"]
    door.state[contract.STATES_EPOCH_KEY] = wire(contract.STATES_EPOCH_KEY, {"epoch": "1" * 32})
    await read_all(hass, entry)   # publish_all too
    registry = er.async_get(hass)
    own = {entity.entity_id for entity in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert own, "Galleria made entities"
    assert not own & {entity for entity, _ in door.published}


async def test_a_new_states_epoch_publishes_every_state_again(hass: HomeAssistant, entry: MockConfigEntry,
                                                              door: FakeDoor) -> None:
    hass.states.async_set("light.test", STATE_ON, {"brightness": 10, "friendly_name": "Test"})
    hass.states.async_set("sensor.lux", "3", {"device_class": "illuminance", "friendly_name": "Lux"})
    await settle(hass)
    door.published.clear()
    await read_all(hass, entry)
    assert door.published == [], "the same epoch publishes nothing again"
    door.state[contract.STATES_EPOCH_KEY] = wire(contract.STATES_EPOCH_KEY, {"epoch": "f" * 32})
    await read_all(hass, entry)
    assert {entity for entity, _ in door.published} == {"light.test", "sensor.lux"}
    assert entry.runtime_data.publisher.published_epoch == "f" * 32


async def test_a_publish_the_hub_did_not_take_publishes_every_state_at_the_next_read(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    hass.states.async_set("light.test", STATE_ON, {"brightness": 10, "friendly_name": "Test"})
    await settle(hass)
    door.down = True
    hass.states.async_set("light.test", STATE_ON, {"brightness": 200, "friendly_name": "Test"})
    await settle(hass)
    assert entry.runtime_data.publisher.published_epoch is None
    door.down = False
    door.published.clear()
    await read_all(hass, entry)
    assert ("light.test", {"kind": "light", "name": "Test", "on": True, "brightness": 200,
                           "colour": None}) in door.published
    assert entry.runtime_data.publisher.published_epoch == EPOCH


# ---- I3: Install ----

async def test_install_asks_central_for_the_latest_release_on_that_pi_only(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    update = state_of(hass, "update", "galleria_player_p1_update")
    assert (update.attributes["installed_version"], update.attributes["latest_version"]) == ("v0.34.0", LATEST)
    await hass.services.async_call("update", "install", {"entity_id": update.entity_id}, blocking=True)
    assert door.installs == [("p1", LATEST)]


async def test_a_refused_install_names_the_refusal(hass: HomeAssistant, entry: MockConfigEntry,
                                                   door: FakeDoor) -> None:
    door.answer = {"kind": "refused", "refusal": "unknown_version"}
    update = entity_id(hass, "update", "galleria_player_p2_update")
    with pytest.raises(HomeAssistantError, match="unknown_version"):
        await hass.services.async_call("update", "install", {"entity_id": update}, blocking=True)
    assert door.installs == [("p2", LATEST)]


async def test_an_install_in_progress_reads_from_central(hass: HomeAssistant, entry: MockConfigEntry,
                                                        door: FakeDoor) -> None:
    door.state[contract.VERSIONS_KEY] = wire(contract.VERSIONS_KEY, {"pis": {
        "p1": {"version": LATEST, "chosen": True, "install": "restarting"}}})
    await read_all(hass, entry)
    assert state_of(hass, "update", "galleria_player_p1_update").attributes["in_progress"] is True
    assert state_of(hass, "update", "galleria_player_p2_update").attributes["in_progress"] is False


# ---- I4: a Frame's state, from the Pi Central names, at the binding's generation ----

async def test_a_frame_reads_only_the_report_carrying_its_binding_s_generation(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-1_showing").state == STATE_ON
    assert float(state_of(hass, "sensor", "galleria_frame_frame-1_light").state) == 41.0
    # frame-2: Pi p2 reports generation 2, Central's binding is generation 1: its Player runs, so nobody can
    # tell whether the Frame shows, and the Node is read, so the sensor is there
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-2_showing").state == STATE_UNKNOWN
    assert state_of(hass, "sensor", "galleria_frame_frame-2_light").state == STATE_UNAVAILABLE
    # frame-3: no Pi drives it
    assert state_of(hass, "sensor", "galleria_frame_frame-3_light").state == STATE_UNAVAILABLE

    pis.set("p2", frames=({"frame_id": "frame-2", "generation": 1, "output_id": "HDMI-A-1", "showing": False,
                           "light_lux": 80.0},))
    await read_all(hass, entry)
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-2_showing").state == STATE_OFF
    assert float(state_of(hass, "sensor", "galleria_frame_frame-2_light").state) == 80.0


@pytest.mark.parametrize(("player", "port", "reads"), [
    ("running", "connected", STATE_ON), ("running", "cant_tell", STATE_ON), ("running", "disconnected", STATE_OFF),
    *((word, "connected", STATE_OFF) for word in ("starting_up", "not_responding", "stopped")),
    ("cant_tell", "connected", STATE_UNKNOWN), ("cant_tell", "disconnected", STATE_OFF)])
async def test_showing_follows_what_the_node_states_of_its_player_and_port(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis, player: str, port: str, reads: str) -> None:
    """The Player's last report says showing throughout: it counts only while the Player runs on a port
    with a screen. Home says the same (contracts/layers.py `frame_showing`)."""
    pis.set("p1", player=player_state(player), ports={"HDMI-A-1": PortReading(port_state(connection=port), display_state())})
    await read_all(hass, entry)
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-1_showing").state == reads


async def test_showing_is_off_under_night_off(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    """The Player keeps reporting the picture it would show; the port states it is off on purpose."""
    showing = "galleria_frame_frame-1_showing"
    for why, reads in (("off_on_purpose", STATE_OFF), ("no_player", STATE_ON), (None, STATE_ON)):
        pis.set("p1", ports={"HDMI-A-1": PortReading(port_state(why_nothing=why), display_state())})
        await read_all(hass, entry)
        assert state_of(hass, "binary_sensor", showing).state == reads, why


@pytest.mark.parametrize(("changes", "reads"), [
    ({"player": "not_yet_written"}, STATE_UNKNOWN), ({"player": "unreadable"}, STATE_UNKNOWN),
    ({"ports": {"HDMI-A-1": PortReading("unreadable", "unreadable")}}, STATE_ON), ({"ports": {}}, STATE_ON)])
async def test_showing_with_a_statement_that_is_missing_or_cannot_be_read(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis, changes: dict[str, Any], reads: str) -> None:
    """No word for the Player: nobody can tell. No word for the port: the Player's report stands."""
    pis.set("p1", **changes)
    await read_all(hass, entry)
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-1_showing").state == reads


@pytest.mark.parametrize("frames", [(), "not_yet_written", "unreadable"])
@pytest.mark.parametrize(("player", "reads"), [
    ("starting_up", STATE_OFF), ("stopped", STATE_OFF), ("not_responding", STATE_OFF), ("running", STATE_UNKNOWN)])
async def test_showing_without_a_report_follows_what_the_node_states(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis, frames: Any, player: str, reads: str) -> None:
    """A Node that is booting, or whose Player stopped before it wrote its line, has no Frame report: the
    Frame is not showing all the same while its Player starts up, stopped or does not answer, as Home says
    (contracts/layers.py `frame_showing`). Fix round: it read unavailable."""
    pis.set("p1", player=player_state(player), frames=frames)
    await read_all(hass, entry)
    assert state_of(hass, "binary_sensor", "galleria_frame_frame-1_showing").state == reads
    assert state_of(hass, "sensor", "galleria_frame_frame-1_light").state == STATE_UNAVAILABLE


# ---- I5: a Pi that cannot be read ----

async def test_every_entity_of_an_unreachable_pi_reads_unavailable(hass: HomeAssistant, entry: MockConfigEntry,
                                                                   pis: FakePis) -> None:
    pis.readings["p1"] = "pi_unreachable"
    await read_all(hass, entry)
    # The Player's state is the one entity that stays: Home Assistant cannot reach the Node, so it
    # cannot tell (the layers' reading rule, contracts/layers.py `layer_word`), and says so.
    assert state_of(hass, "sensor", "galleria_player_p1_state").state == "cant_tell"
    assert state_of(hass, "sensor", "galleria_player_p1_state").attributes["notes"] == []
    for unique_id in LAYERS_OF_P1:
        assert state_of(hass, "sensor", unique_id).state == "cant_tell", unique_id
    for platform, unique_id in (("update", "galleria_player_p1_update"),
                                ("sensor", "galleria_player_p1_light_meter"),
                                ("sensor", "galleria_frame_frame-1_light"),
                                ("binary_sensor", "galleria_frame_frame-1_showing")):
        assert state_of(hass, platform, unique_id).state == STATE_UNAVAILABLE, unique_id
    assert state_of(hass, "update", "galleria_player_p2_update").state != STATE_UNAVAILABLE


# ---- I6: each layer of a Node, in its own word ----

NODE_P1 = "galleria_node_p1_state"
LAYERS_OF_P1 = (NODE_P1, "galleria_player_p1_state", "galleria_node_p1_HDMI-A-1_port", "galleria_node_p1_HDMI-A-1_display",
                "galleria_node_p1_HDMI-A-2_port", "galleria_node_p1_HDMI-A-2_display")


async def test_a_node_is_one_device_with_a_sensor_per_layer(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, "player:p1")})
    registry = er.async_get(hass)
    sensors = {registry.async_get(entity_id(hass, "sensor", unique_id)).device_id for unique_id in LAYERS_OF_P1}
    assert sensors == {device.id}
    assert [(state_of(hass, "sensor", unique_id).name, state_of(hass, "sensor", unique_id).state)
            for unique_id in LAYERS_OF_P1] == [
        ("Hall Pi Node", "healthy"), ("Hall Pi Player", "running"),
        ("Hall Pi HDMI 1", "connected"), ("Hall Pi Display on HDMI 1", "on"),
        ("Hall Pi HDMI 2", "disconnected"), ("Hall Pi Display on HDMI 2", "cant_tell")]


@pytest.mark.parametrize(("stated", "word", "faults", "starting"), [
    (node_state(), "healthy", [], None),
    *((node_state(wrong=(fault,)), fault, [fault], None) for fault in contract.NODE_FAULTS if fault != "start_failed"),
    (node_state(wrong=("too_hot", "low_power", "part_stopped")), "too_hot", ["too_hot", "low_power", "part_stopped"], None),
    (node_state(step="prepare_player"), "healthy", [], "prepare_player"),
    (node_state(wrong=("start_failed",), step="storage", failed=True), "start_failed", ["start_failed"], None),
    (node_state(wrong="cant_tell"), "cant_tell", [], None),
])
async def test_the_node_sensor_is_the_first_of_the_node_s_faults(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis, stated: dict, word: str, faults: list[str],
        starting: str | None) -> None:
    pis.set("p1", node=stated)
    await read_all(hass, entry)
    sensor = state_of(hass, "sensor", NODE_P1)
    assert (sensor.state, sensor.attributes["faults"], sensor.attributes["starting"], sensor.attributes["version"]) == (
        word, faults, starting, "v0.34.0")
    assert sensor.attributes["options"] == ["healthy", *contract.NODE_FAULTS, "cant_tell"]


async def test_a_port_and_its_display_say_their_own_word_and_details(hass: HomeAssistant, entry: MockConfigEntry,
                                                                     pis: FakePis) -> None:
    pis.set("p1", ports={"HDMI-A-1": PortReading(port_state(picture="nothing", why_nothing="off_on_purpose"),
                                                 display_state(word="another_input"))})
    await read_all(hass, entry)
    port = state_of(hass, "sensor", "galleria_node_p1_HDMI-A-1_port")
    assert (port.state, port.attributes["picture_size"], port.attributes["picture"], port.attributes["why_nothing"]) == (
        "connected", [2560, 1440], "nothing", "off_on_purpose")
    display = state_of(hass, "sensor", "galleria_node_p1_HDMI-A-1_display")
    assert (display.state, display.attributes["last_answered"], display.attributes["name"],
            display.attributes["last_power_change"]) == ("another_input", ANSWERED, "MNN", "confirmed")
    # a port no longer stated keeps its sensors, which cannot tell
    for unique_id in ("galleria_node_p1_HDMI-A-2_port", "galleria_node_p1_HDMI-A-2_display"):
        assert state_of(hass, "sensor", unique_id).state == "cant_tell"
    assert state_of(hass, "sensor", "galleria_node_p1_HDMI-A-2_port").attributes["picture"] == "cant_tell"


async def test_ports_appear_when_the_node_first_states_them_each_node_s_its_own(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    registry = er.async_get(hass)
    port_2 = "galleria_node_p2_HDMI-A-1_port"
    assert registry.async_get_entity_id("sensor", DOMAIN, port_2) is None, "p2 states no port"
    assert state_of(hass, "sensor", "galleria_node_p2_state").state == "healthy"
    pis.set("p2", ports={"HDMI-A-1": PortReading(port_state(connection="disconnected"), "not_yet_written")})
    await read_all(hass, entry)
    assert state_of(hass, "sensor", port_2).state == "disconnected"
    assert state_of(hass, "sensor", "galleria_node_p1_HDMI-A-1_port").state == "connected"
    assert registry.async_get_entity_id("sensor", DOMAIN, "galleria_node_p2_HDMI-A-1_display") is None
    assert registry.async_get_entity_id("sensor", DOMAIN, "galleria_node_p2_HDMI-A-2_port") is None


async def test_a_port_s_sensors_cannot_tell_after_a_restart_with_the_node_out_of_reach(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    pis.readings["p1"] = "pi_unreachable"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)
    for unique_id in LAYERS_OF_P1:
        assert state_of(hass, "sensor", unique_id).state == "cant_tell", unique_id


async def test_with_central_away_a_node_s_states_go_on_changing(hass: HomeAssistant, entry: MockConfigEntry,
                                                               door: FakeDoor, pis: FakePis) -> None:
    door.down = True
    door.connected = False
    await read_all(hass, entry)
    assert state_of(hass, "sensor", NODE_P1).state == "healthy"
    pis.set("p1", node=node_state(wrong=("low_power",)), player=player_state("not_responding"),
            ports={"HDMI-A-1": PortReading(port_state(connection="disconnected"), display_state(word="off")),
                   "HDMI-A-2": PortReading(port_state("HDMI-A-2"), display_state("HDMI-A-2"))})
    await read_all(hass, entry)
    assert [state_of(hass, "sensor", unique_id).state for unique_id in LAYERS_OF_P1] == [
        "low_power", "not_responding", "disconnected", "off", "connected", "on"]


async def test_an_upgrade_keeps_the_player_s_entity_and_its_device(hass: HomeAssistant, seams: None) -> None:
    """The registries as the Galleria before this one left them: the device named by Central's listing,
    model Player, with the Player's sensor on it."""
    old = MockConfigEntry(domain=DOMAIN, unique_id=ORIGIN, data={CONF_ORIGIN: ORIGIN}, title="Galleria")
    old.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=old.entry_id, identifiers={(DOMAIN, "player:p1")},
                                         name="Hall Pi", manufacturer="Photo Wall", model="Player", serial_number="p1")
    devices.async_update_device(device.id, area_id="hall")
    player = registry.async_get_or_create("sensor", DOMAIN, "galleria_player_p1_state", config_entry=old,
                                          device_id=device.id, suggested_object_id="hall_pi_player")
    assert await hass.config_entries.async_setup(old.entry_id)
    await settle(hass)
    assert entity_id(hass, "sensor", "galleria_player_p1_state") == player.entity_id == "sensor.hall_pi_player"
    assert hass.states.get(player.entity_id).state == "running"
    after = devices.async_get_device(identifiers={(DOMAIN, "player:p1")})
    assert (after.id, after.name, after.model, after.area_id) == (device.id, "Hall Pi", "Raspberry Pi 5", "hall")
    assert [found.id for found in devices.devices.values() if found.serial_number == "p1"] == [device.id]


async def test_a_node_s_device_takes_the_kind_it_states_once_it_is_read(hass: HomeAssistant, pis: FakePis,
                                                                       seams: None) -> None:
    """Also for a Node with no sensor still to add: p2 states no port."""
    read = pis.readings.pop("p2")
    new = MockConfigEntry(domain=DOMAIN, unique_id=ORIGIN, data={CONF_ORIGIN: ORIGIN}, title="Galleria")
    new.add_to_hass(hass)
    assert await hass.config_entries.async_setup(new.entry_id)
    await settle(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_device(identifiers={(DOMAIN, "player:p2")})
    assert (device.name, device.model) == ("Stairs Pi", "Node")
    pis.readings["p2"] = read
    await read_all(hass, new)
    assert devices.async_get_device(identifiers={(DOMAIN, "player:p2")}).model == "Raspberry Pi 5"


@pytest.mark.parametrize("word", contract.PLAYER_WORDS)
async def test_the_player_sensor_is_the_word_its_node_states(hass: HomeAssistant, entry: MockConfigEntry,
                                                             pis: FakePis, word: str) -> None:
    pis.set("p1", player=player_state(word, ("cannot_draw",) if word == "running" else ()))
    await read_all(hass, entry)
    sensor = state_of(hass, "sensor", "galleria_player_p1_state")
    assert sensor.state == word
    assert sensor.attributes["notes"] == (["cannot_draw"] if word == "running" else [])
    assert sensor.attributes["options"] == list(contract.PLAYER_WORDS)


async def test_a_stopped_player_says_why(hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    assert state_of(hass, "sensor", "galleria_player_p1_state").attributes["why_stopped"] is None
    pis.set("p1", player=player_state("stopped", why_stopped="not_prepared"))
    await read_all(hass, entry)
    assert state_of(hass, "sensor", "galleria_player_p1_state").attributes["why_stopped"] == "not_prepared"


@pytest.mark.parametrize("read", ["not_yet_written", "unreadable"])
async def test_a_layer_not_written_or_not_read_cannot_be_told(hass: HomeAssistant, entry: MockConfigEntry,
                                                             pis: FakePis, read: str) -> None:
    pis.set("p1", player=read, ports={"HDMI-A-1": PortReading(read, read)})
    await read_all(hass, entry)
    assert [state_of(hass, "sensor", unique_id).state for unique_id in LAYERS_OF_P1] == ["healthy"] + 5 * ["cant_tell"]
    # the Node's other entities behave as they do: the Node itself is read
    assert state_of(hass, "update", "galleria_player_p1_update").attributes["installed_version"] == "v0.34.0"
    assert state_of(hass, "sensor", "galleria_player_p1_light_meter").state != STATE_UNAVAILABLE


async def test_a_pi_central_lists_no_address_for_cannot_be_told(hass: HomeAssistant, entry: MockConfigEntry,
                                                               door: FakeDoor) -> None:
    listing = json.loads(door.state[contract.INSTALLATION_KEY])
    listing["players"][0]["address"] = None
    door.state[contract.INSTALLATION_KEY] = wire(contract.INSTALLATION_KEY, listing)
    await read_all(hass, entry)
    assert state_of(hass, "sensor", "galleria_player_p1_state").state == "cant_tell"
    assert state_of(hass, "update", "galleria_player_p1_update").state == STATE_UNAVAILABLE


async def test_a_player_stated_running_is_not_kept_when_its_node_stops_answering(
        hass: HomeAssistant, entry: MockConfigEntry, pis: FakePis) -> None:
    assert state_of(hass, "sensor", "galleria_player_p1_state").state == "running"
    pis.readings["p1"] = "pi_unreachable"
    await read_all(hass, entry)
    assert state_of(hass, "sensor", "galleria_player_p1_state").state == "cant_tell"


async def test_the_installed_version_is_the_version_the_node_states(hass: HomeAssistant, entry: MockConfigEntry,
                                                                    pis: FakePis) -> None:
    pis.set("p1", node=node_state("v0.35.0"))
    await read_all(hass, entry)
    assert state_of(hass, "update", "galleria_player_p1_update").attributes["installed_version"] == "v0.35.0"
    pis.set("p1", node="not_yet_written")   # a Node on a release before this one writes no `node`
    await read_all(hass, entry)
    assert state_of(hass, "update", "galleria_player_p1_update").state == STATE_UNAVAILABLE
    assert state_of(hass, "sensor", NODE_P1).state == "cant_tell"


def english() -> dict[str, Any]:
    return json.loads((Path(__file__).resolve().parents[1] / "custom_components" / "galleria" / "translations"
                       / "en.json").read_text())


async def test_every_state_has_a_translation(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    sensors = english()["entity"]["sensor"]
    assert {key: (sensors[key]["name"], sensors[key]["state"]) for key in (
        "node_state", "player_state", "port_connection", "display_state")} == {
        "node_state": ("Node", {
            "healthy": "Healthy", "too_hot": "Too hot", "low_power": "Low power", "storage_low": "Storage low",
            "clock_not_set": "Clock not set", "start_failed": "Could not start fully",
            "part_stopped": "Part of its software stopped", "cant_tell": "Can't tell"}),
        "player_state": ("Player", {
            "starting_up": "Starting up", "running": "Running", "not_responding": "Not responding",
            "stopped": "Stopped", "cant_tell": "Can't tell"}),
        "port_connection": ("HDMI {number}", {
            "connected": "Connected", "disconnected": "Disconnected", "cant_tell": "Can't tell"}),
        "display_state": ("Display on HDMI {number}", {
            "on": "On", "off": "Off", "another_input": "On another input", "not_responding": "Not responding",
            "cant_tell": "Can't tell"})}
    registry = er.async_get(hass)
    for unique_id in LAYERS_OF_P1:   # and every word each sensor may say is one of them
        key = registry.async_get(entity_id(hass, "sensor", unique_id)).translation_key
        assert state_of(hass, "sensor", unique_id).attributes["options"] == list(sensors[key]["state"])


async def test_the_hardware_is_called_node_in_every_string() -> None:
    texts = json.dumps(english())
    assert "Pi " not in texts and "Pi\"" not in texts
    assert english()["issues"]["unreadable_player"] == {
        "title": "A Node this Galleria cannot read",
        "description": "{name} writes its Player's line in a version this Galleria does not read. "
                       "Update Galleria in HACS, or install a matching release on that Node."}


async def test_a_player_of_another_schema_major_raises_a_repair_issue(hass: HomeAssistant, entry: MockConfigEntry,
                                                                     pis: FakePis) -> None:
    pis.set("p1", player_birth="unreadable", frames="unreadable")
    await read_all(hass, entry)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "unreadable_player_p1")
    assert issue is not None and issue.translation_placeholders == {"name": "Hall Pi"}
    assert state_of(hass, "sensor", "galleria_frame_frame-1_light").state == STATE_UNAVAILABLE
    pis.set("p1", player_birth=birth(), frames=())
    await read_all(hass, entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "unreadable_player_p1") is None


async def test_central_away_leaves_its_facts_unavailable_and_frames_read_from_the_pi_it_last_named(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    light = state_of(hass, "sensor", "galleria_frame_frame-1_light").state
    assert light != STATE_UNAVAILABLE
    door.down = True
    door.connected = False
    await read_all(hass, entry)
    assert state_of(hass, "sensor", f"galleria_{ORIGIN}_central_version").state == STATE_UNAVAILABLE
    assert state_of(hass, "binary_sensor", f"galleria_{ORIGIN}_hub_connected").state == STATE_OFF
    # Only Central changes a binding: the Frame still reads from the Pi Central last named.
    assert state_of(hass, "sensor", "galleria_frame_frame-1_light").state == light


async def test_unloading_stops_publishing(hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    await settle(hass)
    hass.states.async_set("light.after", STATE_ON, {"friendly_name": "After"})
    await settle(hass)
    assert "light.after" not in {entity for entity, _ in door.published}


# ---- The config flow ----

async def test_the_flow_adds_one_entry_per_central(hass: HomeAssistant, seams: None) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ORIGIN: "Central.Test:8000/"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ORIGIN: ORIGIN}
    assert result["result"].unique_id == ORIGIN
    await hass.async_block_till_done()
    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    again = await hass.config_entries.flow.async_configure(again["flow_id"], {CONF_ORIGIN: "http://central.test:8000"})
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"


@pytest.mark.parametrize(("origin", "error"), [("ftp://central.test", {CONF_ORIGIN: "invalid_origin"}),
                                               ("http://central.test/console", {CONF_ORIGIN: "invalid_origin"})])
async def test_the_flow_refuses_what_is_not_an_origin(hass: HomeAssistant, origin: str, error: dict) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ORIGIN: origin})
    assert result["type"] is FlowResultType.FORM and result["errors"] == error


async def test_the_flow_says_when_the_door_does_not_answer_or_is_not_central(hass: HomeAssistant,
                                                                             door: FakeDoor) -> None:
    from unittest.mock import AsyncMock, patch
    with patch.object(CentralDoor, "connect", AsyncMock(side_effect=DoorUnavailable("refused"))):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ORIGIN: ORIGIN})
    assert result["errors"] == {"base": "cannot_connect"}
    door.state.pop(contract.CENTRAL_BIRTH_KEY)
    with patch.object(CentralDoor, "connect", AsyncMock(return_value=door)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_ORIGIN: ORIGIN})
    assert result["errors"] == {"base": "not_central"}


# ---- A display setup run's lamp asks (decision 0041 §5) ----

def lamp_asks(run: str | None, until: float, lamps: list[dict[str, Any]]) -> bytes:
    return wire(contract.LAMP_ASKS_KEY, {"run": run, "until": int(until), "lamps": lamps})


async def test_lamp_asks_set_the_lights_and_put_them_back_when_they_end(hass: HomeAssistant, entry: MockConfigEntry,
                                                                        door: FakeDoor) -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []

    async def record(call: Any) -> None:
        calls.append((call.domain, call.service, dict(call.data)))

    for domain, service in (("light", "turn_on"), ("light", "turn_off"), ("scene", "create"),
                            ("scene", "turn_on"), ("scene", "delete")):
        hass.services.async_register(domain, service, record)
    until = time.time() + 120
    door.state[contract.LAMP_ASKS_KEY] = lamp_asks("run-1", until, [
        {"entity_id": "light.lamp", "on": True, "brightness_percent": 50},
        {"entity_id": "light.overheads", "on": False}])
    await read_all(hass, entry)
    assert calls == [
        ("scene", "create", {"scene_id": "galleria_lamps_0", "snapshot_entities": ["light.lamp", "light.overheads"]}),
        ("light", "turn_on", {"entity_id": "light.lamp", "brightness_pct": 50}),
        ("light", "turn_off", {"entity_id": "light.overheads"})]

    calls.clear()
    await read_all(hass, entry)
    assert calls == [], "the same asks set nothing again"

    door.state[contract.LAMP_ASKS_KEY] = lamp_asks("run-1", until, [
        {"entity_id": "light.lamp", "on": False}, {"entity_id": "light.overheads", "on": False}])
    await read_all(hass, entry)
    assert calls == [("light", "turn_off", {"entity_id": "light.lamp"})]

    calls.clear()
    door.state[contract.LAMP_ASKS_KEY] = lamp_asks(None, 0, [])
    await read_all(hass, entry)
    assert calls == [("scene", "turn_on", {"entity_id": "scene.galleria_lamps_0"}),
                     ("scene", "delete", {"entity_id": "scene.galleria_lamps_0"})]


async def test_lamp_asks_lapse_while_central_cannot_be_read(hass: HomeAssistant, entry: MockConfigEntry,
                                                            door: FakeDoor) -> None:
    calls: list[tuple[str, str]] = []

    async def record(call: Any) -> None:
        calls.append((call.domain, call.service))

    for domain, service in (("light", "turn_on"), ("scene", "create"), ("scene", "turn_on"), ("scene", "delete")):
        hass.services.async_register(domain, service, record)
    door.state[contract.LAMP_ASKS_KEY] = lamp_asks("run-1", time.time() + 1, [
        {"entity_id": "light.lamp", "on": True, "brightness_percent": 25}])
    await read_all(hass, entry)
    calls.clear()
    door.down = True
    await entry.runtime_data.central.lamps.lapse(time.time() + 5)
    assert calls == [("scene", "turn_on"), ("scene", "delete")]
