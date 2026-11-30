"""Galleria's states publisher (custom_components/galleria/states.py) end to end, Home Assistant to
Central: Home Assistant's states go through Galleria's own publisher and door (`publish_all` and the
state-change listener, `CentralDoor.publish` over a NATS client that keeps what it was handed), and
each published value is read by Central's Home Assistant listener as the hub would hand it.

The repository's environment holds no Home Assistant, so the few Home Assistant names states.py
imports are stood in for here while it loads (and taken out again), each as Home Assistant defines it.
"""
from __future__ import annotations

import asyncio
import enum
import importlib
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from test_home_assistant_adapter import Reports

from central.infra.home_assistant import references
from central.infra.home_assistant.states import HomeAssistantListener
from central.room_light.model import LightStated, ReporterRef
from contracts.central_api import (
    HOME_ASSISTANT_STATES_PREFIX,
    STATES_EPOCH_KEY,
    StatesEpoch,
    encode_central_state,
)
from contracts.room_light import Dimmer, Unavailable
from nodeapi.hub import Heard

GALLERIA = Path(__file__).resolve().parents[1] / "custom_components" / "galleria"
EPOCH = "0123456789abcdef0123456789abcdef"


class State:
    """homeassistant.core.State as states.py reads it."""

    def __init__(self, entity_id: str, state: str, attributes: dict[str, Any] | None = None) -> None:
        self.entity_id = entity_id
        self.domain, self.object_id = entity_id.split(".", 1)
        self.state = state
        self.attributes = attributes or {}

    @property
    def name(self) -> str:
        return self.attributes.get("friendly_name") or self.object_id.replace("_", " ")


@dataclass
class Entry:
    """homeassistant.helpers.entity_registry.RegistryEntry: the integration that made the entity."""
    platform: str


def _home_assistant() -> dict[str, types.ModuleType]:
    """The Home Assistant modules states.py imports, with the names and values it reads."""
    class SensorDeviceClass(enum.StrEnum):
        ILLUMINANCE = "illuminance"
        TEMPERATURE = "temperature"

    class UnitOfTemperature(enum.StrEnum):
        KELVIN = "K"

    def module(name: str, **names: object) -> types.ModuleType:
        made = types.ModuleType(name)
        made.__dict__.update(names)
        return made

    registry = module("homeassistant.helpers.entity_registry", RegistryEntry=Entry,
                      async_get=lambda hass: hass.registry)
    return {
        "homeassistant": module("homeassistant"),
        "homeassistant.components": module("homeassistant.components"),
        "homeassistant.components.sensor": module("homeassistant.components.sensor",
                                                  SensorDeviceClass=SensorDeviceClass),
        "homeassistant.const": module(
            "homeassistant.const", ATTR_DEVICE_CLASS="device_class", ATTR_UNIT_OF_MEASUREMENT="unit_of_measurement",
            EVENT_STATE_CHANGED="state_changed", STATE_ON="on", STATE_UNAVAILABLE="unavailable",
            STATE_UNKNOWN="unknown", UnitOfTemperature=UnitOfTemperature),
        "homeassistant.core": module(
            "homeassistant.core", CALLBACK_TYPE=object, Event=dict, EventStateChangedData=dict,
            HomeAssistant=object, State=State, callback=lambda function: function),
        "homeassistant.helpers": module("homeassistant.helpers", entity_registry=registry),
        "homeassistant.helpers.entity_registry": registry,
        "homeassistant.loader": module("homeassistant.loader", async_get_integration=_integration),
    }


async def _integration(hass: object, domain: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(version="0.0.0")


def _galleria_states() -> types.ModuleType:
    """custom_components/galleria/states.py loaded with its package's own modules, the package's
    __init__ (Home Assistant's setup) left out."""
    stand_ins = _home_assistant()
    taken = {name: sys.modules[name] for name in stand_ins if name in sys.modules}
    package = types.ModuleType("galleria_under_test")
    package.__path__ = [str(GALLERIA)]
    sys.modules.update(stand_ins)
    sys.modules[package.__name__] = package
    try:
        return importlib.import_module(f"{package.__name__}.states")
    finally:
        for name in stand_ins:
            sys.modules.pop(name, None)
        sys.modules.update(taken)


states = _galleria_states()
door_module = sys.modules["galleria_under_test.door"]
DOMAIN = sys.modules["galleria_under_test.const"].DOMAIN


class JetStream:
    """nats-py's JetStream context as the door uses it: Central's states epoch to read, and every
    publish kept as the hub would take it."""

    def __init__(self) -> None:
        self.published: list[tuple[str, bytes]] = []

    async def get_last_msg(self, stream: str, subject: str) -> types.SimpleNamespace:
        assert subject.endswith(STATES_EPOCH_KEY)
        return types.SimpleNamespace(headers=None,
                                     data=encode_central_state(STATES_EPOCH_KEY, StatesEpoch(epoch=EPOCH)))

    async def publish(self, subject: str, payload: bytes) -> None:
        self.published.append((subject, payload))


class Client:
    """nats-py's Client as the door uses it, connected."""

    def __init__(self) -> None:
        self.stream = JetStream()
        self.is_connected = True
        self.client_id = 7
        self._server_info = {"server_id": "N" * 56}

    def jetstream(self, prefix: str, timeout: float) -> JetStream:
        return self.stream


@dataclass
class Registry:
    entries: dict[str, Entry] = field(default_factory=dict)

    def async_get(self, entity_id: str) -> Entry | None:
        return self.entries.get(entity_id)


class States:
    def __init__(self, held: list[State]) -> None:
        self.held = held

    def async_all(self, domains: tuple[str, ...]) -> list[State]:
        return [state for state in self.held if state.domain in domains]


class Hass:
    def __init__(self, held: list[State], registry: Registry) -> None:
        self.states = States(held)
        self.registry = registry


def _central_hears(published: list[tuple[str, bytes]]) -> list[tuple]:
    """What Central's Home Assistant listener records of each value the hub took, in order."""
    reports = Reports()
    listener = HomeAssistantListener(reports, reports, reports)   # type: ignore[arg-type]
    prefix = HOME_ASSISTANT_STATES_PREFIX
    asyncio.run(listener.heard("e" * 32, tuple(Heard(subject.removeprefix(prefix), payload)
                                                for subject, payload in published)))
    return [told for told in reports.told if told[0] == "light"]


def _light(entity: str, report: object) -> tuple:
    return ("light", ReporterRef(source=references.SOURCE, address=entity), report)


def test_a_switch_reaches_central_as_a_light_on_at_full_or_off():
    """Mutation probes: "switch" out of LIGHT_DOMAINS in Galleria's contract copy -> no switch is
    published; Central's listener judging a light by the `light` domain alone -> each is refused. Both fail."""
    held = [State("switch.tree", "on", {"friendly_name": "Christmas tree"}),
            State("switch.kettle", "off"),
            State("switch.porch", "unavailable"),
            State("switch.galleria_identify", "on"),   # Galleria's own: never published
            State("binary_sensor.door", "on")]          # no room-light kind
    hass = Hass(held, Registry({"switch.galleria_identify": Entry(platform=DOMAIN)}))
    client = Client()
    publisher = states.StatePublisher(hass, door_module.CentralDoor(client))

    asyncio.run(publisher.publish_all())

    assert publisher.published_epoch == EPOCH
    assert _central_hears(client.stream.published) == [
        _light("switch.tree", LightStated(state=Dimmer(on=True, brightness=1.0), colour=None)),
        _light("switch.kettle", LightStated(state=Dimmer(on=False, brightness=0.0), colour=None)),
        _light("switch.porch", Unavailable())]


def test_a_switch_s_change_is_published_as_a_light_state():
    hass = Hass([], Registry({"switch.galleria_identify": Entry(platform=DOMAIN)}))
    publisher = states.StatePublisher(hass, door_module.CentralDoor(Client()))

    def changed(entity_id: str, new: State | None, old: State | None = None) -> None:
        publisher._changed(types.SimpleNamespace(data={"entity_id": entity_id, "new_state": new, "old_state": old}))

    changed("switch.tree", State("switch.tree", "on", {"friendly_name": "Christmas tree"}))
    changed("switch.galleria_identify", State("switch.galleria_identify", "on"))
    changed("switch.kettle", None, old=State("switch.kettle", "off"))   # removed: unavailable, a light
    assert publisher._pending == {
        "switch.tree": {"kind": "light", "name": "Christmas tree", "on": True, "brightness": None, "colour": None},
        "switch.kettle": {"kind": "unavailable", "entity_kind": "light", "name": "kettle"}}
    assert states.is_published("switch.tree", None)
    assert not states.is_published("switch.galleria_identify", Entry(platform=DOMAIN))
