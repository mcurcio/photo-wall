"""The pictures a Pi keeps for its displays, on its Node's bus (decision 0060). Stdlib and contracts only:
the Pi runs it.

One value, `KeptPictures`, rides the `display` line under one key (KEPT_PICTURES_KEY), both ways:

- the desired bucket holds what Central asks the Pi to keep: for each of the Pi's ports whose display Central
  knows, that display's kept picture, "Just for now" on it, and whether a change is being tried on it;
- the state bucket holds what the Pi keeps, put as the Display Host takes it up.

It is the whole value every time (level, not edits), as the power setup is (contracts/node_power.py). The
picture document of each port (contracts/node_picture.py) goes on beside it: it carries a change being tried,
the one-time instruction that puts a display back, and the test pattern, and it is all an older release reads.

The value grows without a new key: a Pi that cannot read one keeps none, says so, and follows the picture
documents, as an older release does.

Rules this module does NOT own: which picture a port shows (rules/kept_pictures.py), and how it is carried
out (appliance/display_host/picture.py).
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from contracts.display_correction import (
    IDENTITY_CORRECTION,
    DisplayCorrection,
    correction_from_wire,
)
from contracts.node_output import OUTPUT_IDS, DisplayIdentity
from contracts.node_picture import (
    LEVEL_MAX,
    PICTURE_DOCUMENT_BYTES,
    PICTURE_LIST,
    DisplayLight,
    SignalRange,
    SoftwarePicture,
    VcpCode,
)
from contracts.wire_codec import decode, encode, fields_of, list_of, object_of, require, whole

KEPT_PICTURES_KEY: Final = "pictures"     # the display line's key, in its desired bucket and its state bucket
KEPT_PICTURES_BYTES: Final = PICTURE_DOCUMENT_BYTES * len(OUTPUT_IDS)   # a kept picture is no larger than a document
HOLD_STEPS_MAX: Final = 2                 # "Just for now": at most this many steps either way


@dataclass(frozen=True)
class DisplayPicture:
    """A display's picture: `hardware`, only codes set in Photo Wall (treat as read-only);
    `software`, always complete; `signal_range`, the Pi's HDMI signal range for this display (no
    default: every constructor decides, and Copy keeps the target's); `light`, the Display's light
    (decision 0028); `correction`, the Display's tone curves and colour matrix (decision 0041),
    measured for this display alone, so Copy keeps the target's."""
    hardware: Mapping[VcpCode, int]
    software: SoftwarePicture
    signal_range: SignalRange
    light: DisplayLight
    correction: DisplayCorrection = IDENTITY_CORRECTION

    def __post_init__(self) -> None:
        """ValueError("display_picture") for a code off PICTURE_LIST, a value outside 0..LEVEL_MAX, or a
        group of another type."""
        require(isinstance(self.hardware, Mapping)
                and all(code in PICTURE_LIST and whole(value, 0, LEVEL_MAX) for code, value in self.hardware.items())
                and isinstance(self.software, SoftwarePicture) and isinstance(self.signal_range, SignalRange)
                and isinstance(self.light, DisplayLight) and isinstance(self.correction, DisplayCorrection),
                "display_picture")


@dataclass(frozen=True)
class Hold:
    """"Just for now" at a Frame (decision 0048 §7): the picture this many steps brighter and warmer
    (negative: dimmer, cooler), until `until` (UTC seconds). Never part of a setting."""
    brighter: int
    warmer: int
    until: float

    def __post_init__(self) -> None:
        """ValueError("picture_hold") for more than HOLD_STEPS_MAX steps either way, or an `until` that is no time."""
        require(whole(self.brighter, -HOLD_STEPS_MAX, HOLD_STEPS_MAX) and whole(self.warmer, -HOLD_STEPS_MAX, HOLD_STEPS_MAX)
                and type(self.until) in (int, float) and math.isfinite(self.until) and self.until >= 0, "picture_hold")


@dataclass(frozen=True)
class KeptPicture:
    """What one display keeps. `output_id`: the port Central last saw it on, and `display` what its EDID
    says it is. `hold`: "Just for now" on it. `trying`: None, or a number while a change is being tried there
    (the port's picture document is then what to show); it rises while the person is still at it, and the Pi
    stops trying once it has not for a while (rules/kept_pictures.py TRYING_SECONDS)."""
    output_id: str
    display: DisplayIdentity
    picture: DisplayPicture
    hold: Hold | None
    trying: int | None

    def __post_init__(self) -> None:
        """ValueError("kept_picture") for an unknown port or a part of another type."""
        require(self.output_id in OUTPUT_IDS and isinstance(self.display, DisplayIdentity)
                and isinstance(self.picture, DisplayPicture) and (self.hold is None or isinstance(self.hold, Hold))
                and (self.trying is None or whole(self.trying, 0)), "kept_picture")


@dataclass(frozen=True)
class KeptPictures:
    """Every picture a Pi keeps: at most one per port, by port."""
    displays: tuple[KeptPicture, ...]

    def __post_init__(self) -> None:
        """ValueError("kept_pictures") unless the ports are unique and in order."""
        require(isinstance(self.displays, tuple) and all(isinstance(kept, KeptPicture) for kept in self.displays),
                "kept_pictures")
        ports = [kept.output_id for kept in self.displays]
        require(ports == sorted(set(ports)), "kept_pictures")


def encode_kept_pictures(kept: KeptPictures | None) -> bytes:
    """Canonical JSON of at most KEPT_PICTURES_BYTES. In the state bucket None is null: the Pi keeps none
    (it could not read the last value it was sent)."""
    return _KEEPS_NONE if kept is None else encode(kept, KEPT_PICTURES_BYTES, "kept_pictures_too_large")


def decode_kept_pictures(raw: bytes) -> KeptPictures:
    """What Central asks the Pi to keep; ValueError("kept_pictures") for anything else."""
    return decode(raw, KEPT_PICTURES_BYTES, KeptPictures,
                  lambda value: KeptPictures(tuple(_kept(each) for each in list_of(value["displays"]))), "kept_pictures")


def decode_stated_pictures(raw: bytes) -> KeptPictures | None:
    """What a Pi states it keeps (None: none); ValueError("kept_pictures")."""
    return None if raw == _KEEPS_NONE else decode_kept_pictures(raw)


_KEEPS_NONE: Final = b"null"


def _kept(value: object) -> KeptPicture:
    kept = fields_of(KeptPicture, value)
    return KeptPicture(**{**kept, "display": DisplayIdentity(**fields_of(DisplayIdentity, kept["display"])),
                          "picture": _picture(kept["picture"]),
                          "hold": None if kept["hold"] is None else Hold(**fields_of(Hold, kept["hold"]))})


def _picture(value: object) -> DisplayPicture:
    picture: dict[str, Any] = fields_of(DisplayPicture, value)
    hardware: Any = dict(object_of(picture["hardware"]))
    return DisplayPicture(hardware, SoftwarePicture(**fields_of(SoftwarePicture, picture["software"])),
                          SignalRange(picture["signal_range"]),
                          DisplayLight(**fields_of(DisplayLight, picture["light"])),
                          correction_from_wire(picture["correction"]))


__all__ = ["HOLD_STEPS_MAX", "KEPT_PICTURES_BYTES", "KEPT_PICTURES_KEY", "DisplayPicture", "Hold", "KeptPicture", "KeptPictures",
           "decode_kept_pictures", "decode_stated_pictures", "encode_kept_pictures"]
