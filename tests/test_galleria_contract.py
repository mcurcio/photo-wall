"""Galleria's generated contract (custom_components/galleria/contract.py) is `contracts`' own: the file
is what scripts/galleria_contract.py writes now, it needs only the stdlib, and each of its codecs
reads what the repository's twin writes (and the reverse), as strictly."""
from __future__ import annotations

import ast
import importlib.util
import sys
import uuid
from types import ModuleType
from typing import Any

import pytest

from contracts import central_api as c
from contracts import home_assistant as h
from contracts import (
    layers,
    node_link,
    node_output,
    node_player,
    node_ports,
    node_state,
    node_switch,
)
from contracts import room_light as r
from scripts import galleria_contract

CONTRACT = galleria_contract.GENERATED


def _contract() -> ModuleType:
    """contract.py loaded by path: the integration's package imports Home Assistant, which the
    repository's environment does not hold."""
    spec = importlib.util.spec_from_file_location("galleria_contract_under_test", CONTRACT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


contract = _contract()

_TAG = "v0.35.0"
_ENTRY = r.ReportedEntry(colour=r.KelvinColour(kelvin=2712.5), state=r.Dimmer(on=True, brightness=0.5), doubt=None)

# One sample per wire value Galleria reads, each under the repository's own encoder.
CENTRAL_STATES: dict[str, Any] = {
    c.BIRTH_KEY: c.CentralBirth(version="0.35.0"),
    c.INSTALLATION_KEY: c.Installation(
        frames=(c.FrameListing(id="frame-1", name="Hall", driven_by=c.DrivenBy(
                    serial="75628d0c", output_id="HDMI-A-1", generation=3)),
                c.FrameListing(id="frame-2", name="Stairs", driven_by=None)),
        players=(c.PlayerListing(serial="75628d0c", name="Hall Pi", address="192.168.1.20"),
                 c.PlayerListing(serial="aa11", name="Spare", address=None))),
    c.LISTENING_KEY: c.Listening(entities=("light.test", "sensor.lux")),
    c.ROOM_LIGHTS_KEY: c.RoomLightsListing(change=4, lights=(
        c.RoomLightListing(id="overheads", name="Overheads", entry=_ENTRY),
        c.RoomLightListing(id="lamp", name="Lamp", entry=r.ReportedEntry(
            colour=r.RgbColour(rgb=(1.0, 0.6, 0.2)), state=r.NotReported(), doubt=None)),
        c.RoomLightListing(id="daylight", name="Daylight", entry=r.MeasuredEntry(
            colour=r.KelvinColour(kelvin=34000.0), state=r.Measured(lux=812.5), doubt=None)),
        c.RoomLightListing(id="sconce", name="Sconce", entry=r.FixedEntry(colour=r.KelvinColour(kelvin=3000))))),
    c.RELEASES_KEY: c.Releases(releases=(
        c.ReleaseListing(version="v0.36.0-rc.1", stable=False, readiness="ready"),
        c.ReleaseListing(version=_TAG, stable=True, readiness="downloading"))),
    c.VERSIONS_KEY: c.Versions(pis={"75628d0c": c.PiVersion(version=_TAG, chosen=True, install="restarting"),
                                    "aa11": c.PiVersion(version=None, chosen=False, install=None)}),
    c.DISPLAY_SWITCHES_KEY: c.DisplaySwitches(switches=(
        c.DisplaySwitch(serial="75628d0c", output_id="HDMI-A-1", entity_id="switch.hall_tv"),)),
    c.STATES_EPOCH_KEY: c.StatesEpoch(epoch="0123456789abcdef0123456789abcdef"),
}
HOME_ASSISTANT_STATES = (
    h.HomeAssistantLight(name="Test", on=True, brightness=128, colour=h.HomeAssistantKelvin(kelvin=2700)),
    h.HomeAssistantLight(name="Hue", on=True, brightness=40, colour=h.HomeAssistantRgb(rgb=(255, 200, 10))),
    h.HomeAssistantLight(name="Off", on=False, brightness=None, colour=None),
    h.HomeAssistantIlluminance(name="Lux", lux=12.5),
    h.HomeAssistantIlluminance(name="Lux", lux=None),
    h.HomeAssistantColourTemperature(name="Sky", kelvin=4321.5),
    h.HomeAssistantColourTemperature(name="Sky", kelvin=None),
    h.HomeAssistantUnavailable(entity_kind="light", name="Gone"),
    h.HomeAssistantUnavailable(entity_kind="colour-temperature", name="Gone"),
)
BIRTH = node_state.Birth(component="player", version="1.0.0", pipe="show", release_digest="sha256:ab",
                         schema_majors={"player": 1}, slice_digest="0" * 64)
FRAME_REPORTS = node_state.FrameReports(frames=(
    node_state.FrameReport(frame_id="frame-1", generation=3, output_id="HDMI-A-1", showing=True, light_lux=41.0,
                           continuing_since=1731700000.5),
    node_state.FrameReport(frame_id="frame-2", generation=1, output_id="HDMI-A-2", showing=False, light_lux=None,
                           not_drawn=node_state.FrameNotDrawn(reason=layers.PlayerReason.NO_TIME,
                                                              since="2026-12-10T21:04:00Z"))))
ANSWERS = (c.InstallStarted(serial="75628d0c", version=_TAG, install="downloading"),
           c.InstallRefused(refusal=c.InstallRefusal.UNKNOWN_VERSION))


NODE = node_state.NodeState(serial="75628d0c", version=_TAG, boot="0123abcd-0123-4abc-8abc-0123456789ab")
NODE_STATES = (
    NODE,
    NODE.model_copy(update={"kind": "Raspberry Pi 5", "wrong": (), "start": node_state.StartStep(
        step=layers.StartStepName.DONE, failed=None)}),
    node_state.NodeState(serial="75628d0c", version=_TAG, boot=NODE.boot, kind="Raspberry Pi 5",
                         wrong=(layers.NodeFault.TOO_HOT, layers.NodeFault.START_FAILED),
                         start=node_state.StartStep(
                             step=layers.StartStepName.PREPARE_PLAYER,
                             failed=node_state.StartFailure(reason="node_storage_capacity", needed_bytes=3 << 30,
                                                            room_bytes=2 << 30))),
)
RUN = "0123abcd-0123-4abc-8abc-0123456789ab.1"
PLAYER_STATES = (
    node_player.PlayerState(state=layers.PlayerWord.STARTING_UP, boot=NODE.boot, run=None, version="1.0.0",
                            notes=(), last_restart=None),
    node_player.PlayerState(state=layers.PlayerWord.RUNNING, boot=NODE.boot, run=RUN, version="1.0.0",
                            notes=(layers.PlayerNote.LOW_ON_OPEN_FILES, layers.PlayerNote.CANNOT_DRAW),
                            last_restart=node_player.LastRestart(
                                request_id="ask-1", step=layers.PlayerRestartStep.STARTED, new_run=RUN)),
    node_player.PlayerState(state=layers.PlayerWord.STOPPED, boot=NODE.boot, run=None, version="1.0.0",
                            notes=(), last_restart=node_player.LastRestart(
                                request_id="ask-2", step=layers.PlayerRestartStep.COULD_NOT_START, new_run=None)),
    node_player.PlayerState(state=layers.PlayerWord.STOPPED, boot=NODE.boot, run=None, version="1.0.0",
                            notes=(), last_restart=None, why_stopped=layers.PlayerStopped.NOT_PREPARED,
                            wrong_since="2026-12-10T21:04:00Z"),
)
PORT_STATES = (
    node_ports.PortState(output_id="HDMI-A-1", connection=layers.PortConnection.CONNECTED, picture_size=(2560, 1440),
                         picture=layers.PortPicture.NOTHING, why_nothing=layers.PortReason.NO_PLAYER,
                         picture_due_since="2026-12-10T21:04:00Z", nothing_since="2026-12-10T21:04:00Z"),
    node_ports.PortState(output_id="HDMI-A-2", connection=layers.PortConnection.DISCONNECTED, picture_size=None,
                         picture=layers.PortPicture.NOTHING, why_nothing=None),
)
DISPLAY_STATES = (
    node_ports.DisplayState(output_id="HDMI-A-1", state=layers.DisplayWord.ON, last_answered="2026-12-10T21:04:00Z",
                            identity=node_output.DisplayIdentity("XYM", 5475, "MNN", None),
                            drops_signal_when_off=True, last_power_change=node_output.PowerResult.CONFIRMED),
    node_ports.DisplayState(output_id="HDMI-A-2", state=layers.DisplayWord.CANT_TELL, last_answered=None, identity=None,
                            drops_signal_when_off=False, last_power_change=None),
)


def _fields(name: str) -> set[str]:
    return set(getattr(contract, name).__annotations__)


def test_the_committed_contract_is_what_the_generator_writes() -> None:
    assert galleria_contract.main(["--check"]) == 0


def test_what_the_two_sides_say_is_the_newest_numbered_contract() -> None:
    """Mutation probe: change any key, cap or shape Galleria reads or writes -> fails until it has a number."""
    digest = galleria_contract.contract_digest()
    assert h.GALLERIA_CONTRACTS[-1] == digest, (
        "what Galleria and Photo Wall say to each other changed: append this digest to "
        f"contracts/home_assistant.py GALLERIA_CONTRACTS, replacing no released one: {digest}")
    assert len(set(h.GALLERIA_CONTRACTS)) == h.GALLERIA_CONTRACT == contract.GALLERIA_CONTRACT


def test_the_digest_reads_what_a_schema_means_never_how_it_is_written() -> None:
    said = {"type": "object", "title": "T", "required": ["a", "b"],
            "properties": {"a": {"enum": ["x", "y"]}, "title": {"type": "string", "default": None}}}
    meaning = galleria_contract._meaning
    assert meaning(said) == meaning({**said, "title": "Other", "description": "words", "required": ["b", "a"],
                                     "properties": {"title": {"default": None, "type": "string"}, "a": {"enum": ["y", "x"]}}})
    for changed in ({"a": said["properties"]["a"]},                                   # a field named like a note
                    {**said["properties"], "title": {"type": "string", "default": "n"}}):   # a left-out field's meaning
        assert meaning(said) != meaning({**said, "properties": changed})


def test_each_typed_dict_marks_what_its_schema_does_not_require_as_not_required() -> None:
    """A property with a default may be left out on the wire (a Frame report leaves `not_drawn` out while it
    is None): its TypedDict key is NotRequired, so a reader typed by it never takes it as always there."""
    # Read as a type checker reads it: under postponed annotations the runtime's key sets miss NotRequired.
    optional = {node.name: {field.target.id for field in node.body if isinstance(field, ast.AnnAssign)
                            and ast.unparse(field.annotation).startswith("NotRequired[")}
                for node in ast.parse(CONTRACT.read_text(encoding="utf-8")).body if isinstance(node, ast.ClassDef)}
    objects = {name: schema for name, schema in galleria_contract.definitions().items() if "properties" in schema}
    assert set(optional) == set(objects)
    for name, schema in objects.items():
        assert optional[name] == set(schema["properties"]) - set(schema.get("required", ())), name
    assert optional["FrameReport"] == {"continuing_since", "not_drawn", "presenting"}


def test_the_contract_imports_only_the_stdlib() -> None:
    tree = ast.parse(CONTRACT.read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split(".")[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module}
    assert imported - {"__future__"} <= set(sys.stdlib_module_names)


@pytest.mark.parametrize("serial", ["75628d0c", "aa11", "A:b_c.d-e", "x" * 128])
def test_bus_server_name_is_the_node_links(serial: str) -> None:
    assert contract.bus_server_name(serial) == node_link.bus_server_name(serial)


@pytest.mark.parametrize("serial", ["", "a b", "x" * 129, "é"])
def test_bus_server_name_refuses_what_the_node_link_refuses(serial: str) -> None:
    with pytest.raises(ValueError):
        node_link.bus_server_name(serial)
    with pytest.raises(ValueError, match="node_link_serial"):
        contract.bus_server_name(serial)


@pytest.mark.parametrize("key", sorted(CENTRAL_STATES))
def test_central_state_round_trips(key: str) -> None:
    value = CENTRAL_STATES[key]
    decoded = contract.decode_central_state(key, c.encode_central_state(key, value))
    assert decoded == value.model_dump(mode="json")
    assert set(decoded) == _fields(type(value).__name__)


@pytest.mark.parametrize("state", HOME_ASSISTANT_STATES, ids=lambda state: f"{state.kind}")
def test_home_assistant_state_round_trips_both_ways(state: Any) -> None:
    wire = state.model_dump(mode="json")
    assert set(wire) == _fields(type(state).__name__)
    assert contract.decode_home_assistant_state(h.encode_home_assistant_state(state)) == wire
    assert contract.encode_home_assistant_state(wire) == h.encode_home_assistant_state(state)


def test_pi_reads_round_trip() -> None:
    reading = r.LightSensorReading(reading=r.Measured(lux=3.5))
    assert contract.decode_birth(node_state.encode_birth(BIRTH)) == BIRTH.model_dump(mode="json")
    stated = FRAME_REPORTS.model_dump(mode="json")
    stated["frames"][0].pop("not_drawn")    # left out while None (contracts/node_state.py encode_frame_reports)
    for frame in stated["frames"]:
        frame.pop("presenting")
    assert contract.decode_frame_reports(node_state.encode_frame_reports(FRAME_REPORTS)) == stated
    assert contract.decode_light_sensor(r.encode_light_sensor(reading)) == reading.model_dump(mode="json")
    unavailable = r.LightSensorReading(reading=r.Unavailable())
    assert contract.decode_light_sensor(r.encode_light_sensor(unavailable)) == {"reading": {"kind": "unavailable"}}
    assert set(BIRTH.model_dump()) == _fields("Birth")
    assert set(FRAME_REPORTS.frames[0].model_dump()) == _fields("FrameReport")


@pytest.mark.parametrize("state", NODE_STATES)
def test_node_state_round_trips(state: node_state.NodeState) -> None:
    decoded = contract.decode_node_state(node_state.encode_node_state(state))
    assert decoded == state.model_dump(mode="json")
    assert set(decoded) == _fields("NodeState")


@pytest.mark.parametrize("state", PLAYER_STATES, ids=lambda state: f"{state.state.value}-{state.why_stopped}")
def test_player_state_round_trips(state: node_player.PlayerState) -> None:
    decoded = contract.decode_player_state(node_player.encode_player_state(state))
    assert decoded == state.model_dump(mode="json")
    assert set(decoded) == _fields("PlayerState")


@pytest.mark.parametrize("state", PORT_STATES, ids=lambda state: state.output_id)
def test_port_state_round_trips(state: node_ports.PortState) -> None:
    decoded = contract.decode_port_state(node_ports.encode_port_state(state))
    assert decoded == state.model_dump(mode="json")
    assert set(decoded) == _fields("PortState")


@pytest.mark.parametrize("state", DISPLAY_STATES, ids=lambda state: state.output_id)
def test_display_state_round_trips(state: node_ports.DisplayState) -> None:
    decoded = contract.decode_display_state(node_ports.encode_display_state(state))
    assert decoded == state.model_dump(mode="json")
    assert set(decoded) == _fields("DisplayState")


def test_a_displays_switch_ask_and_answer_round_trip() -> None:
    """Decision 0065: Galleria reads the Node's asks and writes what the switch did."""
    ask = node_switch.PowerAsk(id=uuid.UUID(int=7), wanted=node_output.Power.OFF)
    said = node_switch.SwitchSaid(output_id="HDMI-A-1", reads=node_output.Power.OFF, waiting=None,
                                  answered=node_switch.AnsweredAsk(ask=ask.id, followed=True))
    waiting = node_switch.SwitchSaid(output_id="HDMI-A-2", reads=None, answered=None,
                                     waiting=node_switch.SwitchWaiting.SWITCH_OFFLINE)
    asked = node_switch.PowerSwitches(ports=(
        node_switch.SwitchedPort(output_id="HDMI-A-1", ask=ask, said=said),
        node_switch.SwitchedPort(output_id="HDMI-A-2", ask=ask, said=None)))
    assert contract.decode_power_switches(node_switch.encode_power_switches(asked)) == asked.model_dump(mode="json")
    for word in (said, waiting):
        wire = word.model_dump(mode="json")
        assert contract.encode_switch_said(wire) == node_switch.encode_switch_said(word)
        assert node_switch.decode_switch_said(contract.encode_switch_said(wire)) == word
        assert set(wire) == _fields("SwitchSaid")
    with pytest.raises(ValueError, match="power_switches"):
        contract.decode_power_switches(node_switch.encode_power_switches(asked).replace(b'"off"', b'"dim"'))
    with pytest.raises(ValueError):
        contract.encode_switch_said({**said.model_dump(mode="json"), "answered": {"ask": "not-an-id", "followed": True}})


def test_the_words_and_keys_are_the_layers() -> None:
    assert contract.NODE_FAULTS == tuple(fault.value for fault in layers.NodeFault)
    assert contract.PORT_CONNECTIONS == tuple(word.value for word in layers.PortConnection)
    assert contract.DISPLAY_WORDS == tuple(word.value for word in layers.DisplayWord)
    assert contract.PORT_STATE_KEYS == {output: node_ports.port_state_key(output) for output in ("HDMI-A-1", "HDMI-A-2")}
    assert contract.DISPLAY_STATE_KEYS == {
        output: node_ports.display_state_key(output) for output in ("HDMI-A-1", "HDMI-A-2")}
    assert contract.PLAYER_WORDS == tuple(word.value for word in layers.PlayerWord)
    assert contract.CANT_TELL == layers.CANT_TELL
    assert (contract.HOST_NODE_KEY, contract.HOST_NODE_BYTES) == (node_state.HOST_NODE_KEY, node_state.HOST_NODE_BYTES)
    assert (contract.PLAYER_STATE_KEY, contract.PLAYER_STATE_BYTES) == (
        node_player.PLAYER_STATE_KEY, node_player.PLAYER_STATE_BYTES)


@pytest.mark.parametrize("stated", [*(word.value for word in layers.PlayerWord), None])
@pytest.mark.parametrize("reached", [True, False])
def test_layer_word_is_the_one_reading_rule(stated: str | None, reached: bool) -> None:
    twin = layers.layer_word(layers.PlayerWord, None if stated is None else layers.PlayerWord(stated),
                             reached=reached)
    assert contract.layer_word(stated, reached=reached) == twin.value


@pytest.mark.parametrize("reported", [True, False, None])
@pytest.mark.parametrize("player", [*layers.PlayerWord, None])
@pytest.mark.parametrize("port", [*layers.PortConnection, None])
@pytest.mark.parametrize("why", [*layers.PortReason, None])
def test_frame_showing_is_centrals_rule(
        reported: bool | None, player: layers.PlayerWord | None, port: layers.PortConnection | None,
        why: layers.PortReason | None) -> None:
    assert contract.frame_showing(
        reported, player=None if player is None else player.value,
        port=None if port is None else port.value, why_nothing=None if why is None else why.value) is layers.frame_showing(
            reported, player=player, port=port, why_nothing=why)


@pytest.mark.parametrize("raw", [
    b'{"serial":"75628d0c","version":"v1","boot":"0123abcd-0123-4abc-8abc-0123456789ab","extra":1}',
    b'{"serial":"75628d0c","version":"","boot":"0123abcd-0123-4abc-8abc-0123456789ab"}',
    b'{"serial":"75628d0c","version":"v1"}',
])
def test_the_copy_refuses_a_node_state_the_contract_refuses(raw: bytes) -> None:
    with pytest.raises(ValueError):
        node_state.decode_node_state(raw)
    with pytest.raises(ValueError, match="node_state"):
        contract.decode_node_state(raw)


def test_the_copy_refuses_a_player_word_the_contract_refuses() -> None:
    raw = node_player.encode_player_state(PLAYER_STATES[0]).replace(b"starting_up", b"asleep")
    with pytest.raises(ValueError):
        node_player.decode_player_state(raw)
    with pytest.raises(ValueError, match="player_state"):
        contract.decode_player_state(raw)


@pytest.mark.parametrize("answer", ANSWERS, ids=lambda answer: answer.kind)
def test_install_round_trips_both_ways(answer: Any) -> None:
    assert contract.decode_install_answer(c.encode_install_answer(answer)) == answer.model_dump(mode="json")
    request = {"serial": "75628d0c", "version": _TAG}
    assert c.decode_install_player(contract.encode_install_player(request)) == c.InstallPlayer(**request)
    assert contract.INSTALL_REFUSALS == tuple(refusal.value for refusal in c.InstallRefusal)


@pytest.mark.parametrize("raw", [
    b'{"state":{"kind":"light","name":"x","on":1,"brightness":null,"colour":null}}',               # int for bool
    b'{"state":{"kind":"light","name":"x","on":true,"brightness":true,"colour":null}}',            # bool for int
    b'{"state":{"kind":"light","name":"x","on":true,"brightness":256,"colour":null}}',             # past LEVEL_MAX
    b'{"state":{"kind":"light","name":"x","on":true,"brightness":1,"colour":{"kind":"rgb","rgb":[1,2]}}}',  # short rgb
    b'{"state":{"kind":"light","name":"x","on":true,"brightness":1,"colour":{"kind":"kelvin","kelvin":0}}}',  # not > 0
    b'{"state":{"kind":"colour-temperature","name":"x","kelvin":-1}}',                             # not > 0
    b'{"state":{"kind":"illuminance","name":"x","lux":1,"extra":1}}',                               # unknown field
    b'{"state":{"kind":"illuminance","name":"x"}}',                                                 # missing field
    b'{"state":{"kind":"illuminance","name":"","lux":1}}',                                          # empty name
    b'{"state":{"kind":"illuminance","name":"x","lux":NaN}}',                                       # NaN
    b'{"state":{"kind":"unavailable","entity_kind":"switch","name":"x"}}',                          # outside the enum
    b'{"state":{"kind":"illuminance","name":"x","lux":1},"state":{"kind":"illuminance","name":"y","lux":1}}',
])
def test_the_copy_refuses_what_the_contract_refuses(raw: bytes) -> None:
    with pytest.raises(ValueError):
        h.decode_home_assistant_state(raw)
    with pytest.raises(ValueError, match="home_assistant_state"):
        contract.decode_home_assistant_state(raw)


def test_a_serial_key_past_its_pattern_and_an_unknown_state_key_are_refused() -> None:
    raw = b'{"pis":{"a b":{"version":null,"chosen":false,"install":null}}}'
    with pytest.raises(ValueError):
        c.decode_central_state(c.VERSIONS_KEY, raw)
    with pytest.raises(ValueError, match="central_state"):
        contract.decode_central_state(c.VERSIONS_KEY, raw)
    with pytest.raises(ValueError, match="central_state"):
        contract.decode_central_state("not-a-key", b"{}")
