"""Picture operations and the picture change text of frame protocol v4 (roadmap 1c, slice T0;
contracts/node_frame.py), with the test pattern (v6, v7) and v8's Display light (decision 0028: the
print look's sliders and the Display's LUT gone)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from contracts.display_correction import TONE_KNOTS, TONE_MAX, DisplayCorrection
from contracts.drawing import BOXES_MAX
from contracts.node_frame import (
    NO_PICTURE_CHANGE,
    PICTURE_OPERATIONS_BYTES,
    PictureOperations,
    decode_picture_operations,
    encode_picture_operations,
    neutral_operations,
    parse_picture_change,
    picture_change_text,
)
from contracts.node_picture import (
    NEUTRAL_SOFTWARE,
    DisplayLight,
    PictureDocument,
    TestPatternAsk,
    decode_picture_document,
    encode_picture_document,
)
from contracts.tuning import PATCH_PATTERNS, TestPattern

LIGHT = DisplayLight(matched_lux=1000.0, black=0.0003)
WARM = PictureOperations("HDMI-A-1", 6, (1.0, 0.7114, 0.4250), 0.5, 24 / 22, LIGHT)
DRAWING = ((2, 3, 4, 5, 0, 65535, 1, 0), (4, 4, 9, 9, 3, 200, 7, 0))
V10_FIELDS = {"output_id", "picture_change", "rgb_multipliers", "contrast_slope", "gamma_exponent", "light",
             "test_pattern", "correction", "test_level", "drawing"}


def _operations(**changes) -> PictureOperations:
    fields = {"output_id": "HDMI-A-1", "picture_change": 6, "rgb_multipliers": (1.0, 1.0, 1.0),
              "contrast_slope": 1.0, "gamma_exponent": 1.0, "light": LIGHT}
    return PictureOperations(**{**fields, **changes})


@pytest.mark.parametrize("operations", [WARM, neutral_operations("Virtual-1", 1, DisplayLight(250, 0.01)),
                                        _operations(contrast_slope=2, gamma_exponent=0.5)])
def test_operations_round_trip(operations):
    raw = encode_picture_operations(operations)
    assert decode_picture_operations(raw) == operations
    assert encode_picture_operations(decode_picture_operations(raw)) == raw


def test_v10_carries_exactly_its_fields():
    """The sliders and the Display's LUT are gone (owner, 2026-10-15, Q2: "the paper replaces
    them"); the Display's light rides in their place; v9 adds the correction (decision 0041)."""
    value = json.loads(encode_picture_operations(WARM))
    assert set(value) == V10_FIELDS
    assert value["light"] == {"matched_lux": 1000.0, "black": 0.0003, "glass": 0.0}
    for old in ("light_factor", "saturation", "highlight_knee", "black_floor", "lut"):
        with pytest.raises(ValueError, match="^picture_operations$"):
            decode_picture_operations(json.dumps({**value, old: None}))


def test_the_encoding_is_canonical_json():
    raw = encode_picture_operations(WARM)
    assert raw == json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":"))
    assert '"rgb_multipliers":[1.0,0.7114,0.425]' in raw
    shuffled = json.dumps(dict(reversed(json.loads(raw).items())))
    assert encode_picture_operations(decode_picture_operations(shuffled)) == raw


def test_neutral_operations_change_nothing_of_the_displays_own():
    assert neutral_operations("HDMI-A-2", 9, LIGHT) == PictureOperations(
        "HDMI-A-2", 9, (1.0, 1.0, 1.0), 1.0, 1.0, LIGHT)


@pytest.mark.parametrize("changes", [
    {"rgb_multipliers": (0.99, 0.5, 0.5)},              # the largest multiplier below 1
    {"rgb_multipliers": (1.0, 0.0, 0.5)},               # a multiplier 0
    {"rgb_multipliers": (1.0, 1.01, 0.5)},              # above 1
    {"rgb_multipliers": (1.0, 1.0)},
    {"rgb_multipliers": [1.0, 1.0, 1.0]},               # not a tuple
    {"rgb_multipliers": (True, 1.0, 1.0)},
    {"contrast_slope": 2.5},
    {"contrast_slope": -0.1},
    {"gamma_exponent": 0.4},
    {"gamma_exponent": 2.1},
    {"gamma_exponent": float("nan")},
    {"light": (1000.0, 0.0003)},
    {"light": None},
    {"picture_change": 0},
    {"picture_change": True},
    {"output_id": ""},
], ids=["largest-below-1", "multiplier-0", "multiplier-above-1", "two-multipliers", "list-multipliers",
        "bool-multiplier", "contrast-2.5", "contrast-negative", "gamma-0.4", "gamma-2.1", "nan", "light-tuple",
        "light-none", "change-0", "bool-change", "empty-output"])
def test_operations_refuse(changes):
    with pytest.raises(ValueError, match="^picture_operations$"):
        _operations(**changes)


@pytest.mark.parametrize("raw", [
    encode_picture_operations(WARM).replace('"contrast_slope":0.5', '"contrast_slope":NaN'),
    encode_picture_operations(WARM)[:-1] + ',"unknown":1}',
    encode_picture_operations(WARM)[:-1] + ',"contrast_slope":0.5}',            # duplicate key
    json.dumps({key: value for key, value in json.loads(encode_picture_operations(WARM)).items()
                if key != "light"}),
    encode_picture_operations(WARM).replace('"rgb_multipliers":[1.0,0.7114,0.425]', '"rgb_multipliers":"white"'),
    encode_picture_operations(WARM) + " " * (PICTURE_OPERATIONS_BYTES + 1 - len(encode_picture_operations(WARM))),
    "[]",
    "not json",
], ids=["nan", "unknown-field", "duplicate-key", "missing-field", "multipliers-not-a-list", "past-the-cap",
        "not-object", "not-json"])
def test_decoding_refuses(raw):
    with pytest.raises(ValueError, match="^picture_operations$"):
        decode_picture_operations(raw)


def test_the_largest_operations_fit_the_event():
    long_id = "a" * 128   # a node token's longest
    raw = encode_picture_operations(_operations(
        output_id=long_id, picture_change=2**63 - 1, rgb_multipliers=(1.0, 1 / 3, 1 / 7), contrast_slope=1 / 3 + 1,
        gamma_exponent=1 / 3 + 1, light=DisplayLight(1 / 3 + 1000, 1 / 3 / 1000 + 0.00001),
        test_pattern=TestPattern.TARGET_POST_SOFTWARE))
    assert len(raw) <= PICTURE_OPERATIONS_BYTES   # the largest real operations fit with room to spare


def test_v6_operations_carry_the_test_pattern_and_round_trip():
    """Mutation probe: decode the pattern as its plain string (not TestPattern(...)) -> the
    operations' validator refuses every pattern."""
    for pattern in TestPattern:
        operations = _operations(test_pattern=pattern,
                                 test_level=(1, 2, 3) if pattern in PATCH_PATTERNS else None,
                                 drawing=DRAWING if pattern is TestPattern.DRAWING else None)
        raw = encode_picture_operations(operations)
        assert json.loads(raw)["test_pattern"] == pattern.value
        assert decode_picture_operations(raw) == operations
    assert json.loads(encode_picture_operations(neutral_operations("HDMI-A-1", 1, LIGHT)))[
        "test_pattern"] is None
    value = json.loads(encode_picture_operations(_operations(test_pattern=TestPattern.WHITE)))
    for bad in ("bars", 1, ["white"], {"pattern": "white"}):
        with pytest.raises(ValueError, match="^picture_operations$"):
            decode_picture_operations(json.dumps({**value, "test_pattern": bad}))
    del value["test_pattern"]
    with pytest.raises(ValueError, match="^picture_operations$"):
        decode_picture_operations(json.dumps(value))
    with pytest.raises(ValueError, match="^picture_operations$"):
        _operations(test_pattern="white")


def test_the_picture_change_text_both_ways():
    assert picture_change_text(None) == NO_PICTURE_CHANGE == "0"
    assert picture_change_text(17) == "17"
    assert parse_picture_change("0") is None
    assert parse_picture_change("17") == 17
    assert parse_picture_change(picture_change_text(2**63 - 1)) == 2**63 - 1
    for text in ("017", "-1", "+1", " 1", "1.0", "", "x", str(2**63)):
        with pytest.raises(ValueError, match="^picture_change$"):
            parse_picture_change(text)
    for change in (0, -1, True, 2**63):
        with pytest.raises(ValueError, match="^picture_change$"):
            picture_change_text(change)


def test_the_native_clients_hold_the_longest_operations():
    """A correction at its longest never reached a Player while the C programs kept 1,024 bytes."""
    for source in ("shell.c", "frame-client.c"):
        text = (Path(__file__).parents[1] / "appliance/display_host/native" / source).read_text()
        assert f"#define MAX_OPERATIONS {PICTURE_OPERATIONS_BYTES} " in text, source


def test_the_longest_drawing_and_correction_fit_the_operations_and_the_document():
    drawing = ((8191, 8191, 8192, 8192, 0, 65535, 65535, 65535),) * BOXES_MAX
    longest = DisplayCorrection(tone=((0, *(TONE_MAX - 1,) * (TONE_KNOTS - 2), TONE_MAX),) * 3,
                                matrix=(1.2345678901234567, -0.1172839450617283, -0.1172839450617284) * 3)
    light = DisplayLight(1234.567890123456, 0.012345678901234567, 0.012345678901234567)
    operations = _operations(test_pattern=TestPattern.DRAWING, drawing=drawing, correction=longest, light=light,
                             picture_change=2**62)
    assert decode_picture_operations(encode_picture_operations(operations)) == operations
    document = PictureDocument("HDMI-A-1", 2**62, {code: 65535 for code in ("10", "12", "14", "16", "18", "1A")},
                               NEUTRAL_SOFTWARE, test_pattern=TestPatternAsk(TestPattern.DRAWING, 2**62, drawing=drawing),
                               light=light, correction=longest)
    assert decode_picture_document(encode_picture_document(document)) == document
