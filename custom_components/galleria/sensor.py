"""Sensors: Central's version; each room light as the wall draws it (on the Installation); each layer of a
Node in the word the Node states (the Node, its Player, each HDMI port and the Display on it); a Node's
light meter (only on a Node that writes one); the light on each Frame."""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import LIGHT_LUX, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .contract import (
    CANT_TELL,
    DISPLAY_WORDS,
    NODE_FAULTS,
    PLAYER_WORDS,
    PORT_CONNECTIONS,
    PORT_STATE_KEYS,
    RoomLightListing,
    layer_word,
)
from .coordinator import GalleriaConfigEntry, GalleriaRuntime
from .entity import (
    CentralEntity,
    FrameEntity,
    PiEntity,
    add_as_listed,
    central_device,
    installation_device,
)
from .pi import PiReading, ReadError

ROOM_LIGHT_STATES = ["on", "off", "not_reported"]
HEALTHY = "healthy"   # a Node that states no fault


async def async_setup_entry(hass: HomeAssistant, entry: GalleriaConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    runtime = entry.runtime_data
    registry = er.async_get(hass)

    def hdmi(serial: str, reading: PiReading | None) -> Iterable[tuple[str, Callable[[], Entity]]]:
        """The port and Display sensors of the Node: each once the Node states it, and each that Home
        Assistant already holds (it cannot tell while the Node is silent, also after a restart)."""
        for output_id in PORT_STATE_KEYS:
            for sensor in (PortSensor, DisplaySensor):
                unique_id = sensor.unique_id_of(serial, output_id)
                if (sensor.in_reading(reading, output_id) != "not_yet_written"
                        or registry.async_get_entity_id("sensor", DOMAIN, unique_id) is not None):
                    yield unique_id, lambda sensor=sensor, output_id=output_id: sensor(runtime, serial, output_id)

    def wanted() -> Iterable[tuple[str, Callable[[], Entity]]]:
        yield "central_version", lambda: CentralVersion(runtime)
        snapshot = runtime.central.data
        if snapshot is None:
            return
        for light in (snapshot.room_lights or {}).get("lights", ()):
            yield f"room_light:{light['id']}", lambda light_id=light["id"]: RoomLight(runtime, light_id)
        for frame_id in snapshot.frames():
            yield f"frame_light:{frame_id}", lambda frame_id=frame_id: FrameLight(runtime, frame_id)
        for serial, reader in runtime.pis.items():
            yield f"node_state:{serial}", lambda serial=serial: NodeStateSensor(runtime, serial)
            yield f"player_state:{serial}", lambda serial=serial: PlayerStateSensor(runtime, serial)
            if reader.data is not None and isinstance(reader.data.light_meter, dict):
                yield f"light_meter:{serial}", lambda serial=serial: LightMeter(runtime, serial)
            yield from hdmi(serial, reader.data)

    add_as_listed(entry, async_add_entities, wanted)


class CentralVersion(CentralEntity, SensorEntity):
    _attr_translation_key = "central_version"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, runtime: GalleriaRuntime) -> None:
        super().__init__(runtime)
        self._attr_unique_id = f"galleria_{runtime.origin}_central_version"
        self._attr_device_info = central_device(runtime.origin)

    @property
    def native_value(self) -> str | None:
        birth = self.coordinator.data.birth if self.coordinator.data else None
        return birth["version"] if birth else None


class RoomLight(CentralEntity, SensorEntity):
    """A room light as the wall draws it: on, off or not reported; its level and kelvin as drawn."""
    _attr_translation_key = "room_light"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ROOM_LIGHT_STATES

    def __init__(self, runtime: GalleriaRuntime, light_id: str) -> None:
        super().__init__(runtime)
        self.light_id = light_id
        self._attr_unique_id = f"galleria_{runtime.origin}_room_light_{light_id}"
        self._attr_device_info = installation_device(runtime.origin)
        listing = self._listing()
        self._attr_name = listing["name"] if listing else light_id

    def _listing(self) -> RoomLightListing | None:
        snapshot = self.coordinator.data
        lights = (snapshot.room_lights or {}).get("lights", ()) if snapshot else ()
        return next((light for light in lights if light["id"] == self.light_id), None)

    @property
    def available(self) -> bool:
        return super().available and self._listing() is not None

    def _drawn(self) -> tuple[str, float | None, dict[str, Any]]:
        """(state, level, extra attributes) of the light's entry as drawn."""
        entry = self._listing()["entry"]
        state = entry.get("state")
        if entry["kind"] == "fixed":
            return "on", 1.0, {}
        if state["kind"] in ("not-reported", "unavailable"):
            return "not_reported", None, {}
        if state["kind"] == "measured":
            return ("on" if state["lux"] > 0 else "off"), None, {"lux": state["lux"]}
        return ("on" if state["on"] else "off"), (state["brightness"] if state["on"] else 0.0), {}

    @property
    def native_value(self) -> str | None:
        return self._drawn()[0] if self._listing() else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self._listing():
            return None
        _, level, extra = self._drawn()
        colour = self._listing()["entry"]["colour"]
        return {"level": level, "kelvin": colour.get("kelvin"), "rgb": colour.get("rgb"), **extra}


class LayerSensor(PiEntity, SensorEntity):
    """One layer of a Node, in its own word as the Node states it. Always available: a Node not reached, a
    statement not written and one that cannot be read all read `cant_tell`, the layers' one reading rule
    (contracts/layers.py), because here that is the answer, not a missing value."""
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, runtime: GalleriaRuntime, serial: str, unique_id: str) -> None:
        super().__init__(runtime, serial)
        self._attr_unique_id = unique_id

    def _statement(self, reading: PiReading) -> Mapping[str, Any] | ReadError:
        """The layer's own statement in `reading`."""
        raise NotImplementedError

    def _word(self, stated: Mapping[str, Any]) -> str:
        return stated["state"]

    def _details(self, stated: Mapping[str, Any]) -> dict[str, Any]:
        """The attributes of `stated` (empty: nothing is stated)."""
        raise NotImplementedError

    def _stated(self) -> Mapping[str, Any] | None:
        """The layer's statement, when the Node was reached by the last read and the statement is one."""
        reading = self.coordinator.data if self.coordinator.last_update_success else None
        statement = self._statement(reading) if reading else None
        return None if statement is None or isinstance(statement, str) else statement

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> str:
        stated = self._stated()
        return layer_word(self._word(stated) if stated else None, reached=self.coordinator.last_update_success)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._details(self._stated() or {})


class NodeStateSensor(LayerSensor):
    """The Node's health: `healthy`, or the first of its faults in its own order; `faults` holds them all."""
    _attr_translation_key = "node_state"
    _attr_options = [HEALTHY, *NODE_FAULTS, CANT_TELL]

    def __init__(self, runtime: GalleriaRuntime, serial: str) -> None:
        super().__init__(runtime, serial, f"galleria_node_{serial}_state")

    def _statement(self, reading: PiReading) -> Mapping[str, Any] | ReadError:
        return reading.node

    def _word(self, stated: Mapping[str, Any]) -> str:
        wrong = stated["wrong"]
        return wrong if wrong == CANT_TELL else wrong[0] if wrong else HEALTHY

    def _details(self, stated: Mapping[str, Any]) -> dict[str, Any]:
        wrong, start = stated.get("wrong", CANT_TELL), stated.get("start")
        starting = start is not None and start["step"] != "done" and start["failed"] is None
        return {"faults": [] if wrong == CANT_TELL else list(wrong), "version": stated.get("version"),
                "starting": start["step"] if starting else None}


class PlayerStateSensor(LayerSensor):
    """The Player's state, stated by the program that starts it."""
    _attr_translation_key = "player_state"
    _attr_options = list(PLAYER_WORDS)

    def __init__(self, runtime: GalleriaRuntime, serial: str) -> None:
        super().__init__(runtime, serial, f"galleria_player_{serial}_state")

    def _statement(self, reading: PiReading) -> Mapping[str, Any] | ReadError:
        return reading.player

    def _details(self, stated: Mapping[str, Any]) -> dict[str, Any]:
        return {"notes": list(stated.get("notes", ())), "why_stopped": stated.get("why_stopped")}


class HdmiSensor(LayerSensor):
    """A layer at one HDMI port, named by the number in the port's id ("HDMI-A-1": HDMI 1)."""
    part: Literal["port", "display"]   # the layer's statement in a PortReading, and its unique id's end

    def __init__(self, runtime: GalleriaRuntime, serial: str, output_id: str) -> None:
        super().__init__(runtime, serial, self.unique_id_of(serial, output_id))
        self.output_id = output_id
        self._attr_translation_placeholders = {"number": output_id.rsplit("-", 1)[1]}

    @classmethod
    def unique_id_of(cls, serial: str, output_id: str) -> str:
        return f"galleria_node_{serial}_{output_id}_{cls.part}"

    @classmethod
    def in_reading(cls, reading: PiReading | None, output_id: str) -> Mapping[str, Any] | ReadError:
        port = reading.ports.get(output_id) if reading else None
        return getattr(port, cls.part) if port else "not_yet_written"

    def _statement(self, reading: PiReading) -> Mapping[str, Any] | ReadError:
        return self.in_reading(reading, self.output_id)


class PortSensor(HdmiSensor):
    """An HDMI port: whether a screen is connected to it."""
    part = "port"
    _attr_translation_key = "port_connection"
    _attr_options = list(PORT_CONNECTIONS)

    def _word(self, stated: Mapping[str, Any]) -> str:
        return stated["connection"]

    def _details(self, stated: Mapping[str, Any]) -> dict[str, Any]:
        return {"picture_size": stated.get("picture_size"), "picture": stated.get("picture", CANT_TELL),
                "why_nothing": stated.get("why_nothing")}


class DisplaySensor(HdmiSensor):
    """The Display on an HDMI port, by its own last answer (`last_answered`, the Node's clock)."""
    part = "display"
    _attr_translation_key = "display_state"
    _attr_options = list(DISPLAY_WORDS)

    def _details(self, stated: Mapping[str, Any]) -> dict[str, Any]:
        identity = stated.get("identity")
        return {"last_answered": stated.get("last_answered"), "name": identity["name"] if identity else None,
                "last_power_change": stated.get("last_power_change")}


class LightMeter(PiEntity, SensorEntity):
    """The Node's wired light meter, in lux."""
    _attr_translation_key = "light_meter"
    _attr_device_class = SensorDeviceClass.ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, runtime: GalleriaRuntime, serial: str) -> None:
        super().__init__(runtime, serial)
        self._attr_unique_id = f"galleria_player_{serial}_light_meter"

    def _reading(self) -> dict | None:
        meter = self.coordinator.data.light_meter if self.coordinator.data else None
        return meter["reading"] if isinstance(meter, dict) else None

    @property
    def available(self) -> bool:
        reading = self._reading()
        return super().available and reading is not None and reading["kind"] == "measured"

    @property
    def native_value(self) -> float | None:
        reading = self._reading()
        return reading["lux"] if reading and reading["kind"] == "measured" else None


class FrameLight(FrameEntity, SensorEntity):
    """The light on the Frame at its centre, as its Player last drew it."""
    _attr_translation_key = "frame_light"
    _attr_device_class = SensorDeviceClass.ILLUMINANCE
    _attr_native_unit_of_measurement = LIGHT_LUX
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, runtime: GalleriaRuntime, frame_id: str) -> None:
        super().__init__(runtime, frame_id)
        self._attr_unique_id = f"galleria_frame_{frame_id}_light"

    @property
    def native_value(self) -> float | None:
        report = self.report()
        return report["light_lux"] if report else None


