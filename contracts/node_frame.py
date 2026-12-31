"""Correlation of an actual normal app draw with its compositor commit.

This tag is a witness, never execution or display admission authority. The
renderer supplies its actual ordered visible layers; an operational Trial has a
separate tag and cannot impersonate normal representative media.

Frame protocol v4 (roadmap 1c; run ledger .claude/runs/display-1c.md;
appliance/display_host/native/photo-wall-frame-v1.xml) adds the picture:
- the `picture` event carries `PictureOperations` (Display Host's controller -> shell -> the
  Player, one per Output) as canonical JSON of at most PICTURE_OPERATIONS_BYTES. Operations, not
  settings: the Player applies them with no table and knows nothing of displays, DDC/CI or
  Central (owner steer 2026-10-10: what the Player receives says what it means);
- the `tag_picture` request names, beside the frame tag, the picture change the tagged buffer
  was drawn with; the shell echoes it in its `presented` event, so the controller reports the
  newest picture change the Player presented. Its wire text is `picture_change_text`'s.

Picture operations v5 to v7 (the print look, display tuning, calibration targets) added the print
look's steps, `test_pattern` (contracts/tuning.py `TestPattern`) and the calibration targets'
patterns. The Wayland messages are unchanged (the interface stays version 4); a Player and a display
host from different releases refuse each other's text (the strict codec below), as a Pi's release
ships whole.

Picture operations v8 carry the Display's light (`light`, contracts/node_picture.py `DisplayLight`,
the one home of its ranges) in place of the print look's sliders. The test patterns: WHITE,
GREY_RAMP and TARGET_POST_SOFTWARE go through white balance, contrast and gamma only, never the
room's light, the paper or the mat; BLACK_LEVEL and TARGET_PRE_SOFTWARE are raw. Outside every
opening stays black.

Picture operations v9 (decision 0041) carry the Display's correction (`correction`,
contracts/display_correction.py `DisplayCorrection`): the colour matrix on the linear signal first,
the tone curves last before dither. The raw patterns (BLACK_LEVEL, TARGET_PRE_SOFTWARE, PATCH_RAW)
skip it too. `test_level` is a patch pattern's level (contracts/tuning.py PATCH_PATTERNS).

Picture operations v10 (decision 0048) carry `drawing`, the boxes TestPattern.DRAWING draws
(contracts/drawing.py), and the light's `glass`.

One home each here: the operations' shape, ranges and codec; the picture change's wire text. How
settings become operations is Display Host's (appliance/display_host/picture.py `operations_for`);
what each operation does, in which order, is the Player's (player/geometry.py, the scalar reference
its shaders are tested against).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from typing import Final

from contracts.display_correction import (
    IDENTITY_CORRECTION,
    DisplayCorrection,
    correction_from_wire,
    correction_wire,
)
from contracts.drawing import Drawing, drawing_from_wire
from contracts.node_picture import DisplayLight
from contracts.node_protocol import counter, digest, token
from contracts.strict_json import loads_object
from contracts.tuning import Level, TestPattern, valid_level, valid_test_drawing

# One `picture` event's operations, encoded. The native clients keep the same bound (MAX_OPERATIONS in
# native/shell.c and native/frame-client.c, held by tests/test_node_frame_picture.py); a Wayland message
# holds 4096 bytes in all.
PICTURE_OPERATIONS_BYTES: Final = 3500
CONTRAST_SLOPE_MAX: Final = 2.0           # contrast_slope in 0..2
GAMMA_EXPONENT_MIN: Final = 0.5           # gamma_exponent in 0.5..2
GAMMA_EXPONENT_MAX: Final = 2.0
NO_PICTURE_CHANGE: Final = "0"            # tag_picture's text before any picture event reached the Player


@dataclass(frozen=True)
class PictureOperations:
    """What the Player's final pass does to one Output's picture (v9). The order and each step's
    formula are the Player's (player/geometry.py `final_pixel`); in brief: the Frame's paper under
    the room's light (from the Frame's binding and the room-lights document, never from here) as a
    signal between the panel's black and its white at the Display's matched lux (`light`), the fixed
    highlight rolloff, white balance (`rgb_multipliers`, the largest 1), encode for the screen,
    `contrast_slope` about mid-grey (0.5), `gamma_exponent`, clamp, the correction's tone curve,
    dither (the correction's matrix comes first, on the linear signal), then black outside the
    Output's Frame openings. `picture_change` is the picture document's change these came from,
    echoed by the Player's tag. `test_pattern`: drawn instead of the Frame's photos (the module's
    rule; the pattern's layout is player/geometry.py `pattern_signal`); None: the photos."""
    output_id: str
    picture_change: int
    rgb_multipliers: tuple[float, float, float]
    contrast_slope: float
    gamma_exponent: float
    light: DisplayLight
    test_pattern: TestPattern | None = None
    correction: DisplayCorrection = IDENTITY_CORRECTION
    test_level: Level | None = None     # a patch pattern's level (decision 0041), else None
    drawing: Drawing | None = None      # DRAWING's boxes (decision 0048), else None

    def __post_init__(self) -> None:
        """ValueError("picture_operations") unless output_id is a node token, picture_change >= 1,
        every number is a finite float (an int is accepted and kept as given, never a bool), each
        multiplier is in (0, 1] with the largest exactly 1.0, 0 <= contrast_slope <=
        CONTRAST_SLOPE_MAX, GAMMA_EXPONENT_MIN <= gamma_exponent <= GAMMA_EXPONENT_MAX, light is a
        DisplayLight (its ranges are its own), test_pattern is None or a TestPattern, correction a
        DisplayCorrection, and test_level and drawing valid for the pattern (contracts/tuning.py
        `valid_level`, `valid_test_drawing`)."""
        multipliers = self.rgb_multipliers
        try:
            token(self.output_id)
            counter(self.picture_change, 1)
        except ValueError as error:
            raise ValueError("picture_operations") from error
        valid = (isinstance(multipliers, tuple) and len(multipliers) == 3
                 and all(_number(value, 0, 1) and value > 0 for value in multipliers)
                 and max(multipliers) == 1.0
                 and _number(self.contrast_slope, 0, CONTRAST_SLOPE_MAX)
                 and _number(self.gamma_exponent, GAMMA_EXPONENT_MIN, GAMMA_EXPONENT_MAX)
                 and isinstance(self.light, DisplayLight)
                 and (self.test_pattern is None or isinstance(self.test_pattern, TestPattern))
                 and isinstance(self.correction, DisplayCorrection)
                 and valid_level(self.test_pattern, self.test_level)
                 and valid_test_drawing(self.test_pattern, self.drawing))
        if not valid:
            raise ValueError("picture_operations")


def neutral_operations(output_id: str, picture_change: int, light: DisplayLight) -> PictureOperations:
    """Operations that change nothing of the Display's own: multipliers (1, 1, 1), slope 1, exponent
    1, no test pattern, the identity correction, with the Display's light as given."""
    return PictureOperations(output_id=output_id, picture_change=picture_change, rgb_multipliers=(1.0, 1.0, 1.0),
                             contrast_slope=1.0, gamma_exponent=1.0, light=light, test_pattern=None)


def encode_picture_operations(operations: PictureOperations) -> str:
    """Canonical JSON (sorted keys, no spaces, tuples as lists, the light as an object of its
    fields, a test pattern as its value, the correction as {"tone", "matrix"} lists, floats as Python's repr) of at most
    PICTURE_OPERATIONS_BYTES; ValueError("picture_operations_too_large") past it (never for valid
    operations: every field at its longest fits)."""
    value = {field.name: getattr(operations, field.name) for field in fields(PictureOperations)}
    value["rgb_multipliers"] = list(operations.rgb_multipliers)
    value["light"] = asdict(operations.light)
    value["test_pattern"] = None if operations.test_pattern is None else operations.test_pattern.value
    value["correction"] = correction_wire(operations.correction)
    value["test_level"] = None if operations.test_level is None else list(operations.test_level)
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    if len(raw.encode()) > PICTURE_OPERATIONS_BYTES:
        raise ValueError("picture_operations_too_large")
    return raw


def decode_picture_operations(raw: str) -> PictureOperations:
    """The operations `raw` encodes (contracts.strict_json rules; exactly its fields, the light
    exactly its own, a test pattern null or one of TestPattern's values); ValueError("picture_operations")
    for anything else."""
    value = loads_object(raw.encode(), max_bytes=PICTURE_OPERATIONS_BYTES) if isinstance(raw, str) else None
    if value is None or set(value) != {field.name for field in fields(PictureOperations)}:
        raise ValueError("picture_operations")
    multipliers, light = value["rgb_multipliers"], value["light"]
    if not isinstance(multipliers, list) or not isinstance(light, dict) or (
            set(light) != {field.name for field in fields(DisplayLight)}):
        raise ValueError("picture_operations")
    pattern, level = value["test_pattern"], value["test_level"]
    try:
        if level is not None:
            if not isinstance(level, list):
                raise ValueError("test_level")
            level = tuple(level)
        correction = correction_from_wire(value["correction"])
        display = DisplayLight(**light)
        drawing = drawing_from_wire(value["drawing"])
        if pattern is not None:
            pattern = TestPattern(pattern)
    except (ValueError, TypeError) as error:
        raise ValueError("picture_operations") from error
    return PictureOperations(**{**value, "rgb_multipliers": tuple(multipliers), "light": display,
                                "test_pattern": pattern, "correction": correction, "test_level": level,
                                "drawing": drawing})


def picture_change_text(change: int | None) -> str:
    """tag_picture's picture change argument: the decimal change, or NO_PICTURE_CHANGE for None.
    ValueError("picture_change") for a change below 1."""
    if change is None:
        return NO_PICTURE_CHANGE
    _picture_change(change)
    return str(change)


def parse_picture_change(text: str) -> int | None:
    """The inverse of `picture_change_text`: None for NO_PICTURE_CHANGE; ValueError("picture_change")
    for anything but a canonical decimal of 1..2**63-1."""
    if text == NO_PICTURE_CHANGE:
        return None
    if not isinstance(text, str) or _CANONICAL_CHANGE.fullmatch(text) is None:
        raise ValueError("picture_change")
    return _picture_change(int(text))


_CANONICAL_CHANGE: Final = re.compile(r"[1-9][0-9]{0,18}")


def _picture_change(change: int) -> int:
    """`change` when it is a node counter of at least 1; ValueError("picture_change") otherwise."""
    try:
        counter(change, 1)
    except ValueError as error:
        raise ValueError("picture_change") from error
    return change


def _number(value: object, minimum: float, maximum: float) -> bool:
    """A finite float or int (never a bool) in minimum..maximum."""
    return type(value) in (int, float) and math.isfinite(value) and minimum <= value <= maximum


def frame_witness_tag(*, output_id: str, frame_id: str, binding_generation: int, config_revision: int,
                      calibration: dict, layers: tuple[dict, ...]) -> str:
    token(output_id)
    token(frame_id)
    counter(binding_generation, 1)
    counter(config_revision, 1)
    if type(calibration) is not dict or type(layers) is not tuple or len(layers) > 64:
        raise ValueError("node_frame_witness_invalid")
    seen = set()
    for layer in layers:
        if type(layer) is not dict or set(layer) != {"assignment_id", "variant_sha256"}:
            raise ValueError("node_frame_layer_invalid")
        token(layer["assignment_id"])
        if layer["assignment_id"] in seen:
            raise ValueError("node_frame_layer_duplicate")
        seen.add(layer["assignment_id"])
        if layer["variant_sha256"] is not None:
            digest(layer["variant_sha256"])
    value = {"output_id": output_id, "frame_id": frame_id, "binding_generation": binding_generation,
             "config_revision": config_revision, "calibration": calibration, "layers": layers}
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > 16384:
        raise ValueError("node_frame_witness_too_large")
    return sha256(b"photo-wall-app-frame-v2\0"+raw).hexdigest()
