"""The devices and the entity bases every platform shares.

Devices (the design's table): Central (`central:<origin>`), the Installation (`installation:<origin>`),
one per Node (`player:<serial>`, the identifier it has always had, via the Installation) and a Frame per
Frame (`frame:<id>`, via the Installation). Entities appear as Central lists their Nodes and Frames; each
follows the reader that owns its fact (one owner per fact: Central for Frames and releases, the Node for
its layers and what it draws).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .contract import DrivenBy, FrameReport
from .coordinator import (
    CentralCoordinator,
    GalleriaConfigEntry,
    GalleriaRuntime,
    PiCoordinator,
    pi_signal,
)
from .pi import READ_ERRORS, PiReading


def central_device(origin: str) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"central:{origin}")}, name="Central", manufacturer="Photo Wall",
                      model="Central", configuration_url=origin)


def installation_device(origin: str) -> DeviceInfo:
    return DeviceInfo(identifiers={(DOMAIN, f"installation:{origin}")}, name="Installation",
                      manufacturer="Photo Wall", model="Installation")


def node_device(runtime: GalleriaRuntime, serial: str) -> DeviceInfo:
    """The one device of a Node and its layers: named as Central names it (decision 0064), its model the
    kind the Node last stated ("Node" until it states one): what tells it from a Frame of the same name."""
    reader = runtime.pis[serial]
    reading = reader.data
    node = None if reading is None or isinstance(reading.node, str) else reading.node
    return DeviceInfo(identifiers={(DOMAIN, f"player:{serial}")}, name=reader.called,
                      manufacturer="Photo Wall", model=(node["kind"] if node else None) or "Node", serial_number=serial,
                      via_device=(DOMAIN, f"installation:{runtime.origin}"))


def frame_device(runtime: GalleriaRuntime, frame_id: str) -> DeviceInfo:
    """A Frame Central lists, named as Central names it."""
    return DeviceInfo(identifiers={(DOMAIN, f"frame:{frame_id}")}, name=runtime.central.data.frames()[frame_id]["name"],
                      manufacturer="Photo Wall", model="Frame",
                      via_device=(DOMAIN, f"installation:{runtime.origin}"))


def add_as_listed(entry: GalleriaConfigEntry, add_entities: AddConfigEntryEntitiesCallback,
                  wanted: Callable[[], Iterable[tuple[str, Callable[[], Entity]]]]) -> None:
    """Add each entity `wanted` names (by its key) once, now and whenever Central or a Node is read."""
    added: set[str] = set()
    runtime = entry.runtime_data

    @callback
    def add() -> None:
        new = [(key, build) for key, build in wanted() if key not in added]
        added.update(key for key, _ in new)
        if new:
            add_entities([build() for _, build in new])

    @callback
    def pi_read(_serial: str) -> None:
        add()

    add()
    entry.async_on_unload(runtime.central.async_add_listener(add))
    entry.async_on_unload(async_dispatcher_connect(runtime.central.hass, pi_signal(entry.entry_id), pi_read))


class CentralEntity(CoordinatorEntity[CentralCoordinator]):
    """An entity whose fact is Central's."""
    _attr_has_entity_name = True

    def __init__(self, runtime: GalleriaRuntime) -> None:
        super().__init__(runtime.central)
        self.runtime = runtime


class PiEntity(CoordinatorEntity[PiCoordinator]):
    """An entity on one Node's device; unavailable while the Node cannot be read."""
    _attr_has_entity_name = True

    def __init__(self, runtime: GalleriaRuntime, serial: str) -> None:
        super().__init__(runtime.pis[serial])
        self.runtime = runtime
        self.serial = serial
        self._attr_device_info = node_device(runtime, serial)


class FrameEntity(CentralEntity):
    """An entity of a Frame, read from the Node Central names in the Frame's `driven_by`, and only
    while that Node's report for the Frame carries the binding's generation."""

    def __init__(self, runtime: GalleriaRuntime, frame_id: str) -> None:
        super().__init__(runtime)
        self.frame_id = frame_id
        self._attr_device_info = frame_device(runtime, frame_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, pi_signal(self.coordinator.config_entry.entry_id), self._pi_read))

    @callback
    def _pi_read(self, serial: str) -> None:
        self.async_write_ha_state()

    def driver(self) -> tuple[PiReading, DrivenBy] | None:
        """The read of the Node that drives this Frame, with Central's binding (its HDMI port and
        generation); None while no Node drives it or that Node cannot be read. With Central away the Node
        is the one Central last named (only Central changes a binding): the coordinator keeps its last
        successful listing while Home Assistant runs, never across a restart."""
        snapshot = self.coordinator.data
        frame = snapshot.frames().get(self.frame_id) if snapshot else None
        driven_by = frame["driven_by"] if frame else None
        reader = self.runtime.pis.get(driven_by["serial"]) if driven_by else None
        if reader is None or not reader.last_update_success or reader.data is None:
            return None
        return reader.data, driven_by

    def reported(self) -> tuple[PiReading, FrameReport] | None:
        """`driver`'s read and the Frame's report in it, at the binding's generation; None else."""
        found = self.driver()
        if found is None:
            return None
        reading, driven_by = found
        frames = reading.frames
        if isinstance(frames, str) and frames in READ_ERRORS:
            return None
        return next(((reading, report) for report in frames if report["frame_id"] == self.frame_id
                     and report["generation"] == driven_by["generation"]), None)

    def report(self) -> FrameReport | None:
        """`reported`'s report alone."""
        found = self.reported()
        return None if found is None else found[1]

    @property
    def available(self) -> bool:
        return self.report() is not None
