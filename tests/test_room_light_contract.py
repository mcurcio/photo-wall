"""The room-light wire facts: the room-lights document, the light sensor reading, what the Player
drew with, a Frame's lighting and the Display's light, each strict and round-tripping."""
from __future__ import annotations

import base64
import json
import random
import zlib

import pytest
from pydantic import ValidationError

from contracts.frame_lighting import (
    AT_FULL,
    FRAME_LIGHTS_MAX,
    AtReading,
    CloseLight,
    FarLight,
    FrameLighting,
    Paper,
    WashLight,
)
from contracts.lut import LutRef
from contracts.node_calibration import lighting_fits, packed_lighting, unpacked_lighting
from contracts.node_picture import UPGRADE_DISPLAY_LIGHT, DisplayLight
from contracts.room_light import (
    CENTRAL_LINE_MAX,
    ROOM_LIGHTS_BYTES,
    ROOM_LIGHTS_MAX,
    CentralWords,
    Dimmer,
    FixedEntry,
    KelvinColour,
    LightSensorReading,
    Measured,
    MeasuredEntry,
    NotReported,
    ReportedEntry,
    RgbColour,
    RoomLightsDocument,
    RoomLightsDrawn,
    Unavailable,
    decode_light_sensor,
    decode_room_lights,
    encode_light_sensor,
    encode_room_lights,
    room_lights_digest,
)

DOCUMENT = RoomLightsDocument(change=7, lights={
    "room": FixedEntry(colour=KelvinColour(kelvin=6500)),
    "bookshelf-spot": ReportedEntry(colour=RgbColour(rgb=(1.0, 0.5, 0.25)), state=Dimmer(on=True, brightness=0.5), doubt=None),
    "daylight": MeasuredEntry(colour=KelvinColour(kelvin=34567.5), state=Measured(lux=320.5), doubt=None),
    "overheads": ReportedEntry(colour=KelvinColour(kelvin=1000), state=Dimmer(on=True, brightness=0.25), doubt=None),
    "hall": ReportedEntry(colour=KelvinColour(kelvin=3000), state=Dimmer(on=False, brightness=0.0), doubt=None),
    "lamp": ReportedEntry(colour=KelvinColour(kelvin=2700), state=NotReported(), doubt=None),
})


def test_the_room_lights_document_round_trips_every_state_and_colour():
    raw = encode_room_lights(DOCUMENT)
    assert decode_room_lights(raw) == DOCUMENT
    assert json.loads(raw)["lights"]["bookshelf-spot"] == {
        "colour": {"kind": "rgb", "rgb": [1.0, 0.5, 0.25]},
        "kind": "reported",
        "state": {"brightness": 0.5, "kind": "dimmer", "on": True}, "doubt": None}
    assert room_lights_digest(decode_room_lights(raw)) == room_lights_digest(DOCUMENT)


def test_the_largest_document_fits_its_cap():
    """Every light in doubt, each line at its longest in four-byte characters. Mutation probe:
    ROOM_LIGHTS_BYTES 32768 -> the largest valid document is refused."""
    words = CentralWords(line1="\U0001F600" * CENTRAL_LINE_MAX, line2="\U0001F600" * CENTRAL_LINE_MAX)
    entry = ReportedEntry(colour=RgbColour(rgb=(1 / 3, 1 / 3, 1 / 3)), state=Dimmer(on=True, brightness=1 / 3), doubt=words)
    largest = RoomLightsDocument(change=2**63 - 1, lights={f"{'x' * 29}{i:03d}": entry for i in range(ROOM_LIGHTS_MAX)})
    assert len(encode_room_lights(largest)) <= ROOM_LIGHTS_BYTES


def test_a_doubt_travels_as_centrals_words_on_reported_and_measured_entries():
    words = CentralWords(line1="Photo Wall can't read Family Room Lights · since 29 Oct 18:05",
                         line2="Its last word: off (26 Oct 15:35) · see Needs attention in Photo Wall")
    document = RoomLightsDocument(change=8, lights={
        "family-room": ReportedEntry(colour=KelvinColour(kelvin=2700), state=Dimmer(on=False, brightness=0.0), doubt=words),
        "daylight": MeasuredEntry(colour=KelvinColour(kelvin=5500), state=Measured(lux=0.0), doubt=words)})
    raw = encode_room_lights(document)
    assert decode_room_lights(raw) == document
    assert json.loads(raw)["lights"]["family-room"]["doubt"] == {"line1": words.line1, "line2": words.line2}
    assert room_lights_digest(document) != room_lights_digest(DOCUMENT)


@pytest.mark.parametrize("change", [
    lambda value: value["lights"]["hall"].pop("doubt"),
    lambda value: value["lights"]["daylight"].pop("doubt"),
    lambda value: value["lights"]["hall"].update(doubt={"line1": "x" * (CENTRAL_LINE_MAX + 1), "line2": "y"}),
    lambda value: value["lights"]["hall"].update(doubt={"line1": "", "line2": "y"}),
    lambda value: value["lights"]["hall"].update(doubt={"line1": "two\nlines", "line2": "y"}),
    lambda value: value["lights"]["hall"].update(doubt={"line1": "x"}),
    lambda value: value["lights"]["room"].update(doubt=None),
], ids=["reported-without-doubt", "measured-without-doubt", "line-too-long", "line-empty", "line-not-printable",
        "one-line", "fixed-with-doubt"])
def test_a_doubt_is_strict(change):
    value = json.loads(encode_room_lights(DOCUMENT))
    change(value)
    with pytest.raises(ValueError, match="^room_lights_document$"):
        decode_room_lights(json.dumps(value).encode())


@pytest.mark.parametrize("change", [
    lambda value: value["lights"]["hall"]["state"].update(kind="dimmed"),
    lambda value: value["lights"]["hall"]["state"].update(brightness=1.5),
    lambda value: value["lights"]["hall"]["state"].update(on=1),
    lambda value: value["lights"]["room"]["colour"].update(kelvin=40001),
    lambda value: value["lights"]["daylight"]["state"].update(lux=-1),
    lambda value: value["lights"]["daylight"]["state"].update(lux="320"),
    lambda value: value["lights"]["bookshelf-spot"]["colour"].update(rgb=[1, 1]),
    lambda value: value["lights"].update({"Bad Id": value["lights"]["room"]}),
    lambda value: value.update(change=0),
    lambda value: value["lights"]["room"].update(extra=1),
    # A colour and a state that do not belong together cannot be built.
    lambda value: value["lights"]["hall"]["state"].update(rgb=[1, 1, 1]),
    lambda value: value["lights"]["daylight"].update(colour=value["lights"]["bookshelf-spot"]["colour"]),
    lambda value: value["lights"]["daylight"].update(state=value["lights"]["hall"]["state"]),
    lambda value: value["lights"]["room"].update(state=value["lights"]["hall"]["state"]),
    lambda value: value["lights"]["hall"].update(state={"kind": "unavailable"}),
], ids=["state-kind", "brightness", "bool-as-int", "kelvin-range", "lux-negative", "lux-string", "rgb-two",
        "bad-id", "change-0", "extra-field", "dimmer-with-rgb", "measured-with-rgb-colour",
        "measured-with-dimmer", "fixed-with-state", "unavailable-in-document"])
def test_the_document_is_strict(change):
    value = json.loads(encode_room_lights(DOCUMENT))
    change(value)
    with pytest.raises(ValueError, match="^room_lights_document$"):
        decode_room_lights(json.dumps(value).encode())


def test_the_light_sensor_reading_says_lux_or_unavailable():
    for reading in (LightSensorReading(reading=Measured(lux=12.5)), LightSensorReading(reading=Unavailable())):
        assert decode_light_sensor(encode_light_sensor(reading)) == reading
    for raw in (b'{"reading":{"kind":"measured","lux":-1}}', b'{"lux":12}', b'{"reading":{"kind":"not-reported"}}'):
        with pytest.raises(ValueError, match="^light_sensor_reading$"):
            decode_light_sensor(raw)


def test_what_the_player_drew_with_names_a_digest_or_none():
    assert RoomLightsDrawn(drawn=room_lights_digest(DOCUMENT), following=True).drawn == room_lights_digest(DOCUMENT)
    assert RoomLightsDrawn(drawn=None, following=False).drawn is None
    with pytest.raises(ValidationError):
        RoomLightsDrawn(drawn="not-a-digest", following=True)


def _lighting(*lights) -> FrameLighting:
    return FrameLighting(mat_depth_mm=4.5, lights=lights, paper=Paper(whiteness=0.9, ink_density=2.3))


def test_a_frame_lighting_holds_the_three_kinds_and_its_paper():
    lighting = FrameLighting(
        mat_depth_mm=4.5,
        lights=(WashLight(light="room", lux=150, reference=AT_FULL),
                FarLight(light="daylight", lux=300, reference=AtReading(lux=1200), from_degrees=270, steep_degrees=30,
                         softness_degrees=20),
                CloseLight(light="bookshelf-spot", lux=400, reference=AT_FULL, across_mm=0, up_mm=350,
                           out_mm=250, inner_beam_degrees=20, outer_beam_degrees=40)),
        paper=Paper(whiteness=0.92, ink_density=2.3, profile=LutRef("ab" * 32, "lut33-perceptual-relcol-bpc-1")))
    assert FrameLighting.model_validate_json(lighting.model_dump_json()) == lighting


@pytest.mark.parametrize("bad", [
    lambda: CloseLight(light="s", lux=1, reference=AT_FULL, across_mm=0, up_mm=0, out_mm=1,
                       inner_beam_degrees=40, outer_beam_degrees=40),
    lambda: WashLight(light="s", lux=0, reference=AT_FULL),
    lambda: WashLight(light="s", lux=1, reference="dimmer-at-full"),
    lambda: WashLight(light="s", lux=1, reference=400),
    lambda: WashLight(light="s", lux=1, reference={"kind": "at-reading"}),
    lambda: Paper(whiteness=0.9, ink_density=0.1),
    lambda: _lighting(*(WashLight(light="s", lux=1, reference=AtReading(lux=1)) for _ in range(FRAME_LIGHTS_MAX + 1))),
])
def test_a_frame_lighting_refuses_what_has_no_physical_meaning(bad):
    with pytest.raises(ValidationError):
        bad()


def _full(digits: int) -> FrameLighting:
    """FRAME_LIGHTS_MAX close lights, each its own random room light and numbers of `digits` decimals."""
    draw = random.Random(16)

    def number(low: float, high: float) -> float:
        return round(draw.uniform(low, high), digits)
    return FrameLighting(
        mat_depth_mm=19.5,
        lights=tuple(CloseLight(
            light=f"{draw.getrandbits(128):032x}", lux=number(1, 190000), reference=AtReading(lux=number(1, 190000)),
            across_mm=number(-5000, 5000), up_mm=number(-5000, 5000), out_mm=number(1, 5000),
            inner_beam_degrees=number(1, 80), outer_beam_degrees=number(90, 170)) for _ in range(FRAME_LIGHTS_MAX)),
        paper=Paper(whiteness=0.91, ink_density=2.35, profile=LutRef(f"{draw.getrandbits(256):064x}", "z" * 64)))


def test_a_full_frame_lighting_fits_the_trial():
    """Mutation probe: MAX_LIGHTING_BYTES 1536 -> sixteen close lights to 0.01 do not fit."""
    lighting = _full(2)
    assert lighting_fits(lighting)
    assert unpacked_lighting(packed_lighting(lighting)) == lighting
    assert not lighting_fits(_full(15))         # refused when it is saved, never cut


@pytest.mark.parametrize("packed", [
    None, "", "not base64!", base64.b64encode(b"not zlib").decode(),
    base64.b64encode(zlib.compress(b"{}")).decode(), base64.b64encode(zlib.compress(b"[]")).decode(),
    base64.b64encode(zlib.compress(b" " * 10**6)).decode(),
    packed_lighting(FrameLighting(mat_depth_mm=0, lights=(), paper=Paper(whiteness=.9, ink_density=2)))[:-8]])
def test_a_packed_lighting_that_is_not_one_is_refused(packed):
    with pytest.raises(ValueError, match="trial_envelope_invalid"):
        unpacked_lighting(packed)


def test_the_display_light_has_physical_ranges():
    assert UPGRADE_DISPLAY_LIGHT == DisplayLight(matched_lux=1000.0, black=0.0003)
    for matched, black in ((5, 0.0003), (1000, 0), (1000, 0.5), (True, 0.001)):
        with pytest.raises(ValueError, match="^display_light$"):
            DisplayLight(matched_lux=matched, black=black)
