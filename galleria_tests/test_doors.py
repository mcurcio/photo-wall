"""Galleria's two transports against a real nats-server ($PHOTO_WALL_NATS_SERVER, the repository's pinned
binary: `python3 scripts/nats_server.py fetch --dest DIR`), each on the configuration the repository
ships, never a copy: a Pi's bus on appliance/bus/node-bus.conf (its read-only door), and Central's hub
on the configuration Fleet generates (central/fleet/node_bus_accounts.py `hub_configuration`, pure),
with Home Assistant's door. These prove Galleria reads and writes as those doors allow, and nothing
else."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import nats
import pytest
from conftest import FakeDoor, birth, display_state, node_state, player_state, port_state, wire
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from nats.errors import Error as NatsError
from nats.js import JetStreamContext
from pytest_homeassistant_custom_component.common import MockConfigEntry

from central.fleet.node_bus_accounts import HubListeners, hub_configuration
from custom_components.galleria import contract
from custom_components.galleria.const import DOMAIN
from custom_components.galleria.door import CentralDoor, DoorUnavailable
from custom_components.galleria.pi import PiReading, PortReading, read_pi, say_switch
from nodeapi.hub import DOOR_CLOSES_SUBJECT

SERVER = os.environ.get("PHOTO_WALL_NATS_SERVER")
pytestmark = pytest.mark.skipif(not SERVER, reason="PHOTO_WALL_NATS_SERVER names no nats-server binary")

SERIAL = "100000003f2a9c"
NODE_BUS_CONF = Path(__file__).resolve().parents[1] / "appliance" / "bus" / "node-bus.conf"
STORE_BYTES = 64 * 1024   # every stream carries its own cap on both servers (max_bytes_required)


@pytest.fixture(autouse=True)
def _sockets(socket_enabled: None) -> Iterator[None]:
    """Home Assistant's harness blocks sockets for every test; these speak to a local nats-server."""
    yield


def _free_port() -> int:
    return _free_ports(1)[0]


def _free_ports(count: int) -> tuple[int, ...]:
    """`count` loopback ports free now, all different: each probe stays bound until every one is
    taken, so the kernel never hands one port out twice (one at a time, a closed probe's port
    could come back for the next listener of the same server, which then fails to bind)."""
    probes = [socket.socket() for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return tuple(probe.getsockname()[1] for probe in probes)
    finally:
        for probe in probes:
            probe.close()


@dataclass(frozen=True)
class Server:
    client_port: int
    door_port: int


@contextmanager
def _serve(path: Path, server: Server, environment: Mapping[str, str] | None = None) -> Iterator[Server]:
    process = subprocess.Popen([SERVER, "-c", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               env={**os.environ, **(environment or {})})
    door_port = server.door_port
    try:
        deadline = time.monotonic() + 10
        while True:
            try:
                socket.create_connection(("127.0.0.1", door_port), timeout=0.2).close()
                break
            except OSError:
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(f"nats-server did not start: {process.stderr.read().decode()}") from None
                time.sleep(0.02)
        yield server
    finally:
        process.terminate()
        process.wait(timeout=10)


@contextmanager
def _node_bus(server: Server, leaf: int) -> Iterator[Server]:
    """A Pi's bus on the shipped node-bus.conf, its per-Node values from the environment as the unit
    gives them (appliance/boot/bus_environment.py): local programs in account API over the loopback
    client port; the door's anonymous WebSocket clients land in `reader`. Its leaf dials nobody."""
    with _serve(NODE_BUS_CONF, server, {
        "PHOTO_WALL_BUS_NAME": json.dumps(contract.bus_server_name(SERIAL)),
        "PHOTO_WALL_BUS_PORT": str(server.client_port),
        "PHOTO_WALL_BUS_DOOR_PORT": str(server.door_port),
        "PHOTO_WALL_BUS_LEAF_URL": json.dumps(f"ws://nobody:nobody@127.0.0.1:{leaf}"),
    }):
        yield server


@pytest.fixture
def pi_bus() -> Iterator[Server]:
    client, door, leaf = _free_ports(3)
    with _node_bus(Server(client, door), leaf) as server:
        yield server


@pytest.fixture
def hub(tmp_path: Path) -> Iterator[Server]:
    """Central's hub on the configuration Fleet generates, with no Pi enrolled: Central's client on
    the client port, Home Assistant's door on the WebSocket listener."""
    client, door, leaf = _free_ports(3)
    server = Server(client, door)
    path = tmp_path / "hub.json"
    path.write_text(hub_configuration([], HubListeners(
        server_name="hub", client_host="127.0.0.1", client_port=server.client_port, websocket_host="127.0.0.1",
        websocket_port=server.door_port, leaf_host="127.0.0.1", leaf_port=leaf, monitor_port=None,
        max_memory_store_bytes=4 * 1024 * 1024)))
    with _serve(path, server):
        yield server


async def _client(url: str, user: str) -> nats.NATS:
    return await nats.connect(url, user=user, password=user, allow_reconnect=False)


async def _local(server: Server) -> nats.NATS:
    """A local program on a Pi's bus (no credentials: the loopback port's user)."""
    return await nats.connect(f"nats://127.0.0.1:{server.client_port}", allow_reconnect=False)


async def _bucket(client: nats.NATS, name: str) -> object:
    return await client.jetstream().create_key_value(bucket=name, history=1, storage="memory",
                                                     max_bytes=STORE_BYTES)


NODE_STATE = json.dumps(node_state("v0.35.0", SERIAL), sort_keys=True, separators=(",", ":")).encode()


def player_state_wire(word: str) -> bytes:
    raw = json.dumps(player_state(word), sort_keys=True, separators=(",", ":")).encode()
    contract.decode_player_state(raw)
    return raw


def _wire(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


async def _state_layers(server: Server, node: dict, player: dict, ports: Mapping[str, PortReading]) -> None:
    """Every layer's statement, each put by its own line's writer into a bus started anew."""
    local = await _local(server)
    try:
        host, apps = await _bucket(local, "state_host"), await _bucket(local, "state_apps")
        display = await _bucket(local, "state_display")
        await host.put(contract.HOST_NODE_KEY, _wire(node))
        await apps.put(contract.PLAYER_STATE_KEY, _wire(player))
        for output_id, reading in ports.items():
            await display.put(contract.PORT_STATE_KEYS[output_id], _wire(reading.port))
            await display.put(contract.DISPLAY_STATE_KEYS[output_id], _wire(reading.display))
    finally:
        await local.close()


@pytest.fixture
async def written_pi(pi_bus: Server) -> AsyncIterator[Server]:
    """The Pi's host and Player lines as their writers put them."""
    local = await _local(pi_bus)
    host, player = await _bucket(local, "state_host"), await _bucket(local, "state_player")
    apps = await _bucket(local, "state_apps")
    await host.put(contract.HOST_NODE_KEY, NODE_STATE)
    await apps.put(contract.PLAYER_STATE_KEY, player_state_wire("running"))
    await host.put(contract.LIGHT_SENSOR_KEY, b'{"reading":{"kind":"measured","lux":120.0}}')
    await player.put(contract.BIRTH_KEY, json.dumps({
        "component": "player", "version": "1.0.0", "pipe": "show", "release_digest": "sha256:ab",
        "schema_majors": {"player": contract.PLAYER_SCHEMA_MAJOR}, "slice_digest": "0" * 64}).encode())
    await player.put(contract.FRAMES_KEY, b'{"frames":[{"frame_id":"frame-1","generation":3,'
                                          b'"output_id":"HDMI-A-1","showing":true,"light_lux":41.0,'
                                          b'"continuing_since":1763200000.5}]}')   # no not_drawn while drawn
    await local.close()
    yield pi_bus


async def test_a_pi_reads_through_its_door(written_pi: Server) -> None:
    reading = await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)
    assert reading == PiReading(
        node=node_state("v0.35.0", SERIAL), player=player_state("running"),
        light_meter={"reading": {"kind": "measured", "lux": 120.0}},
        player_birth=reading.player_birth if isinstance(reading, PiReading) else None,
        frames=({"frame_id": "frame-1", "generation": 3, "output_id": "HDMI-A-1", "showing": True,
                 "light_lux": 41.0, "continuing_since": 1763200000.5},),
        ports={})
    assert reading.player_birth["schema_majors"] == {"player": contract.PLAYER_SCHEMA_MAJOR}


async def test_a_pis_ask_of_a_switch_is_read_and_answered_through_its_door(written_pi: Server) -> None:
    said = {"output_id": "HDMI-A-1", "reads": "off", "waiting": None,
            "answered": {"ask": "0" * 8 + "-0000-4000-8000-" + "0" * 12, "followed": True}}
    asked = {"ports": [{"output_id": "HDMI-A-1", "ask": {"id": said["answered"]["ask"], "wanted": "off"}, "said": None}]}
    door = written_pi.door_port
    assert not await say_switch(SERIAL, "127.0.0.1", said, port=door)            # nobody there to take it
    local, heard, error = await _local(written_pi), [], [True]

    async def switch(message: object) -> None:
        heard.append(message.data)
        await local.publish(message.reply, b"", headers={"Nats-Service-Error": "failed"} if error else None)

    try:
        await (await _bucket(local, "state_display")).put(contract.POWER_SWITCH_KEY, _wire(asked))
        await local.subscribe(contract.NODE_SWITCH_SUBJECT, cb=switch)
        await local.flush()
        assert (await read_pi(SERIAL, "127.0.0.1", port=door)).switches == asked
        assert not await say_switch(SERIAL, "127.0.0.1", said, port=door)        # the Pi refused it
        error.clear()
        assert await say_switch(SERIAL, "127.0.0.1", said, port=door)
        assert heard[-1] == contract.encode_switch_said(said)
        assert not await say_switch("another", "127.0.0.1", said, port=door) and len(heard) == 2
    finally:
        await local.close()


@pytest.mark.parametrize("word", contract.PLAYER_WORDS)
async def test_every_word_of_the_player_reads_through_the_door_as_the_sensor_s_state(
        hass: HomeAssistant, entry: MockConfigEntry, written_pi: Server, word: str) -> None:
    local = await _local(written_pi)
    try:
        apps = await local.jetstream().key_value("state_apps")
        await apps.put(contract.PLAYER_STATE_KEY, player_state_wire(word))
    finally:
        await local.close()

    async def through_the_door(serial: str, address: str) -> PiReading | str:
        return await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)

    with patch("custom_components.galleria.coordinator.read_pi", through_the_door):
        reader = entry.runtime_data.pis["p1"]
        await reader.async_refresh()
        await hass.async_block_till_done()
    sensor = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, "galleria_player_p1_state")
    assert sensor is not None and hass.states.get(sensor).state == word


async def test_a_node_is_one_device_and_each_layer_says_its_word_through_the_door(
        hass: HomeAssistant, entry: MockConfigEntry, door: FakeDoor) -> None:
    """The whole way: a Node too hot, with one Display off and one port out; then its bus stopped, then
    back with other words. The sensors are read as Home Assistant reads them, after one poll."""
    client, door_port, leaf = _free_ports(3)
    server = Server(client, door_port)
    door.state[contract.INSTALLATION_KEY] = wire(contract.INSTALLATION_KEY, {
        "frames": [], "players": [{"serial": SERIAL, "name": "Mantel Pi", "address": "127.0.0.1"}]})

    async def through_the_door(serial: str, address: str) -> PiReading | str:
        return await read_pi(serial, address, port=door_port)

    async def words() -> dict[str, str]:
        await entry.runtime_data.central.async_refresh()
        await hass.async_block_till_done()
        await entry.runtime_data.pis[SERIAL].async_refresh()
        await hass.async_block_till_done()
        registry = er.async_get(hass)
        device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, f"player:{SERIAL}")})
        assert (device.name, device.model) == ("Mantel Pi", "Raspberry Pi 5")
        states = [hass.states.get(found.entity_id) for found in er.async_entries_for_device(registry, device.id)
                  if found.domain == "sensor"]
        return {state.name.removeprefix("Mantel Pi "): state.state for state in states}

    with patch("custom_components.galleria.coordinator.read_pi", through_the_door):
        with _node_bus(server, leaf):
            await _state_layers(server, node_state("v0.35.0", SERIAL, wrong=("too_hot",)), player_state(), {
                "HDMI-A-1": PortReading(port_state(picture="nothing", why_nothing="off_on_purpose"),
                                        display_state(word="off")),
                "HDMI-A-2": PortReading(port_state("HDMI-A-2", "disconnected"), display_state("HDMI-A-2", "cant_tell"))})
            assert await words() == {
                "Node": "too_hot", "Player": "running", "HDMI 1": "connected", "Display on HDMI 1": "off",
                "HDMI 2": "disconnected", "Display on HDMI 2": "cant_tell"}
        assert set((await words()).values()) == {"cant_tell"}
        with _node_bus(server, leaf):
            await _state_layers(server, node_state("v0.35.0", SERIAL), player_state("starting_up"), {
                "HDMI-A-1": PortReading(port_state(), display_state()),
                "HDMI-A-2": PortReading(port_state("HDMI-A-2"), display_state("HDMI-A-2", "not_responding"))})
            assert await words() == {
                "Node": "healthy", "Player": "starting_up", "HDMI 1": "connected", "Display on HDMI 1": "on",
                "HDMI 2": "connected", "Display on HDMI 2": "not_responding"}


async def test_a_slow_node_is_read_inside_one_budget(written_pi: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its keys are asked for together: nine answers of 0.4 s each fit one budget of 1.5 s; nine that
    take longer than the budget end the read at it, once."""
    monkeypatch.setattr("custom_components.galleria.pi.PI_TIMEOUT", 1.5)
    answered, delay = JetStreamContext.get_last_msg, 0.4

    async def slow(*args: object, **options: object) -> object:
        await asyncio.sleep(delay)
        return await answered(*args, **options)

    monkeypatch.setattr(JetStreamContext, "get_last_msg", slow)
    reading = await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)
    assert isinstance(reading, PiReading) and reading.node == node_state("v0.35.0", SERIAL)
    delay = 10
    before = time.monotonic()
    assert await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port) == "pi_unreachable"
    assert time.monotonic() - before < 3


async def test_a_player_line_of_the_major_before_reads_unreadable_and_its_node_still_reads(written_pi: Server) -> None:
    local = await _local(written_pi)
    try:
        player = await local.jetstream().key_value("state_player")
        await player.put(contract.BIRTH_KEY, _wire(birth(contract.PLAYER_SCHEMA_MAJOR - 1)))
    finally:
        await local.close()
    reading = await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)
    assert isinstance(reading, PiReading)
    assert (reading.player_birth, reading.frames) == ("unreadable", "unreadable")
    assert reading.node == node_state("v0.35.0", SERIAL)


async def test_a_player_state_of_another_shape_reads_unreadable_through_the_door(written_pi: Server) -> None:
    local = await _local(written_pi)
    try:
        apps = await local.jetstream().key_value("state_apps")
        await apps.put(contract.PLAYER_STATE_KEY, b'{"state":"asleep"}')
    finally:
        await local.close()
    reading = await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)
    assert isinstance(reading, PiReading) and reading.player == "unreadable"
    assert reading.node == node_state("v0.35.0", SERIAL)   # the Node's own reading is untouched


async def test_a_door_that_answers_another_server_name_reads_unreachable(written_pi: Server) -> None:
    assert await read_pi("another-pi", "127.0.0.1", port=written_pi.door_port) == "pi_unreachable"


async def test_a_door_nobody_answers_reads_unreachable() -> None:
    assert await read_pi(SERIAL, "127.0.0.1", port=_free_port()) == "pi_unreachable"


async def test_central_s_door_that_nobody_answers_is_unavailable_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # nats-py retries a first connect forever when it may reconnect forever; the door bounds it
    monkeypatch.setattr("custom_components.galleria.door.CENTRAL_TIMEOUT", 0.25)
    with pytest.raises(DoorUnavailable):
        await CentralDoor.connect(f"http://127.0.0.1:{_free_port()}")


async def test_a_fresh_bus_reads_not_yet_written_and_no_meter(pi_bus: Server) -> None:
    reading = await read_pi(SERIAL, "127.0.0.1", port=pi_bus.door_port)
    assert reading == PiReading(node="not_yet_written", player="not_yet_written", light_meter=None,
                                player_birth="not_yet_written", frames="not_yet_written", ports={})


async def test_the_pi_door_refuses_a_write(written_pi: Server) -> None:
    reader = await nats.connect(f"ws://127.0.0.1:{written_pi.door_port}", allow_reconnect=False)
    try:
        with pytest.raises((NatsError, asyncio.TimeoutError)):
            await reader.jetstream(timeout=1).publish(contract.HOST_STATE_PREFIX + contract.HOST_NODE_KEY, b"{}")
        # Its one request with a reply naming a stored key: the reply lands in the reader's own account.
        await reader.publish(f"{contract.NODE_DOOR_API_PREFIX}.STREAM.MSG.GET.{contract.HOST_STATE_STREAM}",
                             json.dumps({"last_by_subj": contract.HOST_STATE_PREFIX + contract.HOST_NODE_KEY}).encode(),
                             reply=contract.HOST_STATE_PREFIX + contract.HOST_NODE_KEY)
        await reader.flush()
    finally:
        await reader.close()
    reading = await read_pi(SERIAL, "127.0.0.1", port=written_pi.door_port)
    assert isinstance(reading, PiReading) and reading.node == node_state("v0.35.0", SERIAL)


async def test_central_s_door_reads_publishes_and_installs(hub: Server) -> None:
    central = await _client(f"nats://127.0.0.1:{hub.client_port}", "central-api")
    try:
        door = await CentralDoor.connect(f"http://127.0.0.1:{hub.door_port}")
        try:
            assert door.connected
            with pytest.raises(DoorUnavailable):   # no states bucket yet
                await door.publish("light.test", {"kind": "illuminance", "name": "Lux", "lux": 1.0})
            assert await door.read(contract.CENTRAL_BIRTH_KEY) is None   # no state bucket yet

            state = await _bucket(central, "state_central")
            states = await _bucket(central, "home_assistant")
            birth = b'{"component":"central","version":"0.35.0"}'
            await state.put(contract.CENTRAL_BIRTH_KEY, birth)
            assert await door.read(contract.CENTRAL_BIRTH_KEY) == birth
            assert await door.read(contract.RELEASES_KEY) is None

            light = {"kind": "light", "name": "Test", "on": True, "brightness": 128,
                     "colour": {"kind": "kelvin", "kelvin": 2700.0}}
            await door.publish("light.test", light)
            entry = await states.get("light.test")
            assert contract.decode_home_assistant_state(entry.value) == light
            connection = door.connection
            assert connection is not None and connection["client"] >= 1
            galleria = {"component": "galleria", "version": "1.2.3",
                        "kinds": ["light", "illuminance", "colour-temperature"], "connection": connection}
            await door.publish_birth(galleria)
            entry = await states.get(contract.GALLERIA_BIRTH_KEY)
            assert entry.value == contract.encode_galleria_birth(galleria)

            async def answer(message: nats.aio.msg.Msg) -> None:
                request = json.loads(message.data)
                await message.respond(json.dumps({"answer": {"kind": "refused", "refusal": "unknown_version"}}
                                                 if request["version"] != "v0.35.0" else
                                                 {"answer": {"kind": "started", "serial": request["serial"],
                                                             "version": request["version"],
                                                             "install": "downloading"}}).encode())

            await central.subscribe(contract.INSTALL_PLAYER_SUBJECT, cb=answer)
            await central.flush()
            assert await door.install_player(SERIAL, "v0.35.0") == {
                "kind": "started", "serial": SERIAL, "version": "v0.35.0", "install": "downloading"}
            assert await door.install_player(SERIAL, "v9.9.9") == {"kind": "refused", "refusal": "unknown_version"}
        finally:
            await door.close()
    finally:
        await central.close()


async def test_central_s_door_refuses_home_assistant_writing_central_s_state(hub: Server) -> None:
    central = await _client(f"nats://127.0.0.1:{hub.client_port}", "central-api")
    state = await _bucket(central, "state_central")
    birth = b'{"component":"central","version":"0.35.0"}'
    await state.put(contract.CENTRAL_BIRTH_KEY, birth)
    client = await nats.connect(f"ws://127.0.0.1:{hub.door_port}/{contract.DOOR_PATH}",
                                user=contract.HOME_ASSISTANT_USER, password=contract.HOME_ASSISTANT_USER,
                                allow_reconnect=False)
    target = contract.CENTRAL_STATE_PREFIX + contract.CENTRAL_BIRTH_KEY
    try:
        with pytest.raises((NatsError, asyncio.TimeoutError)):
            await client.jetstream(timeout=1).publish(target, b"{}")
        # Its allowed read with a reply naming Central's state: the reply lands in its own account.
        await client.publish(f"{contract.CENTRAL_DOOR_API_PREFIX}.STREAM.MSG.GET.{contract.CENTRAL_STATE_STREAM}",
                             json.dumps({"last_by_subj": target}).encode(), reply=target)
        await client.flush()
        assert (await client.jetstream(prefix=contract.CENTRAL_DOOR_API_PREFIX, timeout=1).get_last_msg(
            contract.CENTRAL_STATE_STREAM, target)).data == birth
    finally:
        await client.close()
        await central.close()


async def test_a_closed_door_connection_is_heard_by_central_and_galleria_reconnects_as_a_new_one(hub: Server) -> None:
    """The hub announces the close of a door connection to Central's own client (the hub
    configuration imports the door account's disconnect events), naming the connection Galleria's
    birth names; nats-py reconnects as a new connection and Galleria hears it (`on_reconnected`)."""
    central = await _client(f"nats://127.0.0.1:{hub.client_port}", "central-api")
    fleet = await _client(f"nats://127.0.0.1:{hub.client_port}", "fleet")
    closes: list[dict] = []
    reconnected = asyncio.Event()

    async def heard(message: nats.aio.msg.Msg) -> None:
        closes.append(json.loads(message.data))

    async def again() -> None:
        reconnected.set()

    await central.subscribe(DOOR_CLOSES_SUBJECT, cb=heard)
    await central.flush()
    try:
        door = await CentralDoor.connect(f"http://127.0.0.1:{hub.door_port}")
        door.on_reconnected(again)
        try:
            before = door.connection
            assert before is not None
            kicked = await fleet.request(f"$SYS.REQ.SERVER.{before['server']}.KICK",
                                         json.dumps({"cid": before["client"]}).encode(), timeout=2)
            assert "error" not in json.loads(kicked.data)
            await asyncio.wait_for(reconnected.wait(), 10)
            after = door.connection
            assert after is not None and after != before
            for _ in range(50):
                if closes:
                    break
                await asyncio.sleep(0.05)
            assert [(close["server"]["id"], close["client"]["id"]) for close in closes] == [
                (before["server"], before["client"])]
        finally:
            await door.close()
    finally:
        await fleet.close()
        await central.close()
