"""The two readers: Central's state through its door, and each Node through its read-only door, both
every POLL_SECONDS. What they change is the room lights a display setup asks for (lamps.py) and the displays a
Node asks to be switched (switches.py). Nothing is kept across a Home Assistant restart: a Node's address
comes only from Central's `installation`, so while Central is away after a restart every Node reads
unavailable (the design's rule: a copy would be a cache serving while its source is away)."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN, POLL_SECONDS
from .contract import (
    CENTRAL_BIRTH_KEY,
    DISPLAY_SWITCHES_KEY,
    INSTALLATION_KEY,
    LAMP_ASKS_KEY,
    RELEASES_KEY,
    ROOM_LIGHTS_KEY,
    STATES_EPOCH_KEY,
    VERSIONS_KEY,
    CentralBirth,
    DisplaySwitches,
    FrameListing,
    Installation,
    PlayerListing,
    Releases,
    RoomLightsListing,
    Versions,
    decode_central_state,
)
from .door import CentralDoor, DoorUnavailable
from .lamps import LampKeeper
from .pi import PiReading, read_pi, say_switch
from .states import StatePublisher
from .switches import DisplaySwitches as SwitchKeeper

_LOGGER = logging.getLogger(__name__)
_INTERVAL = timedelta(seconds=POLL_SECONDS)


def pi_signal(entry_id: str) -> str:
    """The dispatcher signal sent, with the serial, after any Node of the entry was read."""
    return f"{DOMAIN}_{entry_id}_pi"


@dataclass(frozen=True)
class CentralSnapshot:
    """Central's state as last read; None: Central has not written that key (or wrote one the
    contract refuses)."""
    birth: CentralBirth | None
    installation: Installation | None
    room_lights: RoomLightsListing | None
    releases: Releases | None
    versions: Versions | None
    states_epoch: str | None
    display_switches: DisplaySwitches | None

    def players(self) -> dict[str, PlayerListing]:
        return {player["serial"]: player for player in (self.installation or {}).get("players", ())}

    def frames(self) -> dict[str, FrameListing]:
        return {frame["id"]: frame for frame in (self.installation or {}).get("frames", ())}

    def switches(self, serial: str) -> dict[str, str] | None:
        """The Home Assistant switch of each of the Node's displays that has one, by HDMI port; None: Central
        has not said (its release may have no such key), which is not the same as none."""
        if self.display_switches is None:
            return None
        return {each["output_id"]: each["entity_id"] for each in self.display_switches["switches"]
                if each["serial"] == serial}

    def latest(self) -> str | None:
        """The newest stable release Central holds ready (releases are listed newest first)."""
        return next((release["version"] for release in (self.releases or {}).get("releases", ())
                     if release["stable"] and release["readiness"] == "ready"), None)


class CentralCoordinator(DataUpdateCoordinator[CentralSnapshot]):
    """Central's state keys, decoded, every POLL_SECONDS. A states epoch other than the one the
    publisher last published every state into publishes them all again. Central's lamp asks are
    applied at each read (lamps.py); while Central cannot be read they lapse on their own."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, door: CentralDoor, publisher: StatePublisher) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} central", update_interval=_INTERVAL)
        self.door = door
        self._publisher = publisher
        self.lamps = LampKeeper(hass)

    async def _value(self, key: str) -> Any:
        raw = await self.door.read(key)
        if raw is None:
            return None
        try:
            return decode_central_state(key, raw)
        except ValueError:
            _LOGGER.warning("Central's %s is not one this Galleria reads", key)
            return None

    async def _async_update_data(self) -> CentralSnapshot:
        try:
            values = {key: await self._value(key) for key in (
                CENTRAL_BIRTH_KEY, INSTALLATION_KEY, ROOM_LIGHTS_KEY, RELEASES_KEY, VERSIONS_KEY, STATES_EPOCH_KEY,
                LAMP_ASKS_KEY, DISPLAY_SWITCHES_KEY)}
        except DoorUnavailable as error:
            await self.lamps.lapse(time.time())
            raise UpdateFailed(f"Central's door: {error}") from error
        await self.lamps.apply(values[LAMP_ASKS_KEY], time.time())
        epoch = values[STATES_EPOCH_KEY]["epoch"] if values[STATES_EPOCH_KEY] is not None else None
        if epoch is not None and epoch != self._publisher.published_epoch:
            await self._publisher.publish_all()
        return CentralSnapshot(birth=values[CENTRAL_BIRTH_KEY], installation=values[INSTALLATION_KEY],
                               room_lights=values[ROOM_LIGHTS_KEY], releases=values[RELEASES_KEY],
                               versions=values[VERSIONS_KEY], states_epoch=epoch,
                               display_switches=values[DISPLAY_SWITCHES_KEY])


class PiCoordinator(DataUpdateCoordinator[PiReading]):
    """One Node, read through its door every POLL_SECONDS at the address and by the name Central lists for it. What it asks
    of its displays' switches is carried out at each read (switches.py)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, serial: str, player: PlayerListing,
                 switches: dict[str, str] | None) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {player['name']}", update_interval=_INTERVAL)
        self.serial = serial
        self._keeper = SwitchKeeper(hass)
        self.listed(player, switches)

    def listed(self, player: PlayerListing, switches: dict[str, str] | None) -> None:
        """What Central lists for this Node now."""
        self._switches = switches
        self.called = player["name"]
        self.name = f"{DOMAIN} {self.called}"
        self.address = player["address"]

    async def _async_update_data(self) -> PiReading:
        if self.address is None:
            raise UpdateFailed(f"Central lists no address for {self.called}")
        reading = await read_pi(self.serial, self.address)
        if reading == "pi_unreachable":
            raise UpdateFailed(f"{self.called} at {self.address} is unreachable")
        issue = f"unreadable_player_{self.serial}"
        if reading.player_birth == "unreadable":
            ir.async_create_issue(self.hass, DOMAIN, issue, is_fixable=False, severity=ir.IssueSeverity.WARNING,
                                  translation_key="unreadable_player",
                                  translation_placeholders={"name": self.called})
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue)
        if not isinstance(reading.switches, str) and self._switches is not None:
            for said in await self._keeper.look(reading.switches, self._switches, time.monotonic()):
                await say_switch(self.serial, self.address, said)     # not taken: said again at the next read
        return reading

    @callback
    def async_update_listeners(self) -> None:
        super().async_update_listeners()
        async_dispatcher_send(self.hass, pi_signal(self.config_entry.entry_id), self.serial)


@dataclass
class GalleriaRuntime:
    """The entry's runtime data: Central's origin, its door, the publisher and the readers."""
    origin: str
    door: CentralDoor
    publisher: StatePublisher
    central: CentralCoordinator
    pis: dict[str, PiCoordinator] = field(default_factory=dict)

    @callback
    def sync_pis(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """One PiCoordinator per Node in Central's installation, at the address and by the name it lists now."""
        if self.central.data is None:
            return
        for serial, player in self.central.data.players().items():
            switches = self.central.data.switches(serial)
            reader = self.pis.get(serial)
            if reader is None:
                reader = self.pis[serial] = PiCoordinator(hass, entry, serial, player, switches)
                entry.async_create_task(hass, reader.async_refresh(), f"{DOMAIN} first read of {reader.called}")
            else:
                reader.listed(player, switches)


type GalleriaConfigEntry = ConfigEntry[GalleriaRuntime]
