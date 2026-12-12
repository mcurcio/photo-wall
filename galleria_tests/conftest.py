"""Galleria under Home Assistant's own test harness (pytest-homeassistant-custom-component), with fakes
at the integration's two transport seams: CentralDoor (Central's hub) and read_pi (a Pi's door). The
doors themselves are proved against a real nats-server in test_doors.py."""
from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the repository root holds custom_components/

from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: E402

from custom_components.galleria import contract  # noqa: E402
from custom_components.galleria.const import CONF_ORIGIN, DOMAIN  # noqa: E402
from custom_components.galleria.door import CentralDoor, DoorUnavailable  # noqa: E402
from custom_components.galleria.pi import PiReading, PortReading  # noqa: E402

ORIGIN = "http://central.test:8000"
EPOCH = "0" * 32
LATEST = "v0.35.0"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> Iterator[None]:
    yield


def wire(key: str, value: dict[str, Any]) -> bytes:
    """`value` as Central writes it under `key`, checked by the contract's own decoder."""
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    contract.decode_central_state(key, raw)
    return raw


def central_state(epoch: str = EPOCH) -> dict[str, bytes]:
    """Central with two Pis and three Frames: frame-1 on Pi p1 (generation 3), frame-2 on Pi p2
    (generation 1), frame-3 on none."""
    return {
        contract.CENTRAL_BIRTH_KEY: wire(contract.CENTRAL_BIRTH_KEY, {"component": "central", "version": "0.35.0"}),
        contract.INSTALLATION_KEY: wire(contract.INSTALLATION_KEY, {
            "frames": [
                {"id": "frame-1", "name": "Hall", "driven_by": {"serial": "p1", "output_id": "HDMI-A-1",
                                                                 "generation": 3}},
                {"id": "frame-2", "name": "Stairs", "driven_by": {"serial": "p2", "output_id": "HDMI-A-1",
                                                                   "generation": 1}},
                {"id": "frame-3", "name": "Spare", "driven_by": None}],
            "players": [{"serial": "p1", "name": "Hall Pi", "address": "10.0.0.1"},
                        {"serial": "p2", "name": "Stairs Pi", "address": "10.0.0.2"}]}),
        contract.ROOM_LIGHTS_KEY: wire(contract.ROOM_LIGHTS_KEY, {"change": 2, "lights": [
            {"id": "overheads", "name": "Overheads", "entry": {
                "kind": "reported", "colour": {"kind": "kelvin", "kelvin": 2700},
                "state": {"kind": "dimmer", "on": True, "brightness": 0.5}, "doubt": None}},
            {"id": "lamp", "name": "Lamp", "entry": {
                "kind": "reported", "colour": {"kind": "kelvin", "kelvin": 3000}, "state": {"kind": "not-reported"},
                "doubt": {"line1": "Photo Wall can't read Lamp · since 27 Oct 18:05",
                          "line2": "Its last word: none yet · see Needs attention in Photo Wall"}}}]}),
        contract.RELEASES_KEY: wire(contract.RELEASES_KEY, {"releases": [
            {"version": "v0.36.0-rc.1", "stable": False, "readiness": "ready"},
            {"version": "v0.36.0", "stable": True, "readiness": "downloading"},
            {"version": LATEST, "stable": True, "readiness": "ready"},
            {"version": "v0.34.0", "stable": True, "readiness": "ready"}]}),
        contract.VERSIONS_KEY: wire(contract.VERSIONS_KEY, {"pis": {
            "p1": {"version": "v0.34.0", "chosen": True, "install": None},
            "p2": {"version": "v0.34.0", "chosen": False, "install": None}}}),
        contract.STATES_EPOCH_KEY: wire(contract.STATES_EPOCH_KEY, {"epoch": epoch}),
    }


class FakeDoor:
    """CentralDoor's seam: Central's state from a dict; publishes and installs recorded."""

    def __init__(self) -> None:
        self.state = central_state()
        self.published: list[tuple[str, dict[str, Any]]] = []
        self.births: list[dict[str, Any]] = []
        self.installs: list[tuple[str, str]] = []
        self.answer: dict[str, Any] = {"kind": "started", "serial": "p1", "version": LATEST, "install": "downloading"}
        self.connected = True
        self.down = False
        self.births_refused = 0   # how many births to come the hub does not take
        self.connection: dict[str, Any] | None = {"server": "NHUB", "client": 7}
        self.reconnected: Any = None   # what the publisher hears a reconnect with

    def on_reconnected(self, heard: Any) -> None:
        self.reconnected = heard

    async def read(self, key: str) -> bytes | None:
        if self.down:
            raise DoorUnavailable("down")
        return self.state.get(key)

    async def publish(self, entity_id: str, state: dict[str, Any]) -> None:
        if self.down:
            raise DoorUnavailable("down")
        contract.encode_home_assistant_state(state)   # the contract's own check of what goes on the wire
        self.published.append((entity_id, state))

    async def publish_birth(self, birth: dict[str, Any]) -> None:
        if self.down:
            raise DoorUnavailable("down")
        if self.births_refused:
            self.births_refused -= 1
            raise DoorUnavailable("birth not taken")
        contract.encode_galleria_birth(birth)   # the contract's own check
        self.births.append(birth)

    async def install_player(self, serial: str, version: str) -> dict[str, Any]:
        self.installs.append((serial, version))
        return self.answer

    async def close(self) -> None:
        pass


def birth(major: int = contract.PLAYER_SCHEMA_MAJOR) -> dict[str, Any]:
    return {"component": "player", "version": "1.0.0", "pipe": "show", "release_digest": "sha256:ab",
            "schema_majors": {"player": major}, "slice_digest": "0" * 64}


BOOT = "0123abcd-0123-4abc-8abc-0123456789ab"


def node_state(version: str = "v0.34.0", serial: str = "p1", *, wrong: tuple[str, ...] | str = (),
               step: str = "done", failed: bool = False) -> dict[str, Any]:
    failure = {"reason": "node_storage_capacity", "needed_bytes": None, "room_bytes": None} if failed else None
    return {"serial": serial, "version": version, "boot": BOOT, "kind": "Raspberry Pi 5",
            "start": {"step": step, "failed": failure}, "wrong": wrong if isinstance(wrong, str) else list(wrong)}


def player_state(word: str = "running", notes: tuple[str, ...] = (), why_stopped: str | None = None) -> dict[str, Any]:
    """A Player's statement as its starter writes it: a run while it answers, none while stopped or starting."""
    run = f"{BOOT}.1" if word in ("running", "not_responding") else None
    return {"state": word, "boot": BOOT, "run": run, "version": "1.0.0", "notes": list(notes), "last_restart": None,
            "why_stopped": why_stopped, "wrong_since": None}


ANSWERED = "2026-12-10T21:04:00Z"


def port_state(output_id: str = "HDMI-A-1", connection: str = "connected", picture: str | None = None,
               why_nothing: str | None = None) -> dict[str, Any]:
    """A port's statement: drawn while connected and nothing while not, unless `picture` says else."""
    connected = connection == "connected"
    return {"output_id": output_id, "connection": connection, "picture_size": [2560, 1440] if connected else None,
            "picture": picture or ("drawn" if connected else "nothing"), "why_nothing": why_nothing,
            "picture_due_since": None, "nothing_since": None}


def display_state(output_id: str = "HDMI-A-1", word: str = "on") -> dict[str, Any]:
    """A Display's statement; one that cannot tell never answered and is not known."""
    known = word != "cant_tell"
    return {"output_id": output_id, "state": word, "last_answered": ANSWERED if known else None,
            "identity": {"maker": "XYM", "product": 5475, "name": "MNN", "serial": None} if known else None,
            "drops_signal_when_off": False, "last_power_change": "confirmed" if known else None}


def frame_report(frame_id: str, generation: int, showing: bool = True, lux: float | None = 41.0) -> dict[str, Any]:
    """A Frame report as the Player's line carries it: no `not_drawn` while it draws (contracts/node_state.py
    `encode_frame_reports`)."""
    return {"frame_id": frame_id, "generation": generation, "output_id": "HDMI-A-1", "showing": showing,
            "light_lux": lux, "continuing_since": None}


class FakePis:
    """read_pi's seam: one reading per serial ("pi_unreachable" when absent)."""

    def __init__(self) -> None:
        self.readings: dict[str, PiReading | str] = {
            "p1": PiReading(node=node_state(), player=player_state(),
                            light_meter={"reading": {"kind": "measured", "lux": 120.0}}, player_birth=birth(), frames=(frame_report("frame-1", 3),),
                            ports={"HDMI-A-1": PortReading(port_state(), display_state()),
                                   "HDMI-A-2": PortReading(port_state("HDMI-A-2", "disconnected"),
                                                           display_state("HDMI-A-2", "cant_tell"))}),
            # frame-2's report carries generation 2; Central's binding is generation 1
            "p2": PiReading(node=node_state(serial="p2"), player=player_state(), light_meter=None,
                            player_birth=birth(),
                            frames=(frame_report("frame-2", 2, showing=True, lux=80.0),), ports={}),
        }
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, serial: str, address: str) -> PiReading | str:
        self.calls.append((serial, address))
        return self.readings.get(serial, "pi_unreachable")

    def set(self, serial: str, **changes: Any) -> None:
        self.readings[serial] = replace(self.readings[serial], **changes)


@pytest.fixture
def door() -> FakeDoor:
    return FakeDoor()


@pytest.fixture
def pis() -> FakePis:
    return FakePis()


@pytest.fixture
def seams(door: FakeDoor, pis: FakePis) -> Iterator[None]:
    with (patch.object(CentralDoor, "connect", AsyncMock(return_value=door)),
          patch("custom_components.galleria.coordinator.read_pi", pis)):
        yield


@pytest.fixture
async def entry(hass: Any, seams: None) -> MockConfigEntry:
    """Galleria set up for ORIGIN, every reader read once."""
    config_entry = MockConfigEntry(domain=DOMAIN, unique_id=ORIGIN, data={CONF_ORIGIN: ORIGIN}, title="Galleria")
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry
