"""The meter (decision 0041 §3): what a Node with a camera states it sees, on its host line's state
as METER_KEY, beside the wired light sensor's key. Stdlib only: the Pi runs it.

A reading is a METER_COLUMNS x METER_ROWS grid over the camera's whole picture, row by row from the
top left, each cell the mean linear camera RGB of its raw pixels (black level taken off, no white
balance, no colour matrix, no gamma, no processing), merged from fixed exposures so every cell is
from its longest unclipped one, in units of raw full scale per second of exposure at unity gain.
A cell clipped in every exposure is CLIPPED. `taken_at` is the Node's wall clock when the frames
were taken (the kernel's verdict on that clock is the host line's own fact); `sequence` rises with
every reading of this start of the meter. `camera` names the sensor model, so Central picks its
colour matrix (central/display_setup/meter_colour.py). `colorimeter` is a colorimeter's last XYZ
(cd/m2) when one is plugged into the same Node (Exact colour), with when it was read.

Wire: canonical JSON (contracts/wire_codec.py rules) with `cells` as base64 of little-endian half
floats (struct 'e', three per cell), so a reading stays under METER_BYTES.

Rules this module owns: the key, the grid, the clipped mark, the wire shape and its cap.
Rules it does NOT own: how the Pi captures and merges (appliance/host/meter.py), what the cells
mean as light (Central's meter_colour).
"""
from __future__ import annotations

import base64
import math
import struct
from dataclasses import dataclass
from typing import Any, Final

from contracts.wire_codec import decode, encode, fields_of, printable, require, whole

METER_KEY: Final = "meter"
METER_COLUMNS: Final = 24
METER_ROWS: Final = 18
METER_CELLS: Final = METER_COLUMNS * METER_ROWS
METER_BYTES: Final = 8192
CLIPPED: Final = -1.0                  # a cell clipped in every exposure
CELL_MAX: Final = 65000.0              # half float's range; a cell past it is CLIPPED
CAMERA_NAME_MAX: Final = 32

Cell = tuple[float, float, float]
Xyz = tuple[float, float, float]


def _cell_ok(cell: object) -> bool:
    return (isinstance(cell, tuple) and len(cell) == 3
            and all(type(v) in (int, float) and math.isfinite(v) and (v == CLIPPED or 0.0 <= v <= CELL_MAX)
                    for v in cell))


def _xyz_ok(xyz: object) -> bool:
    return (isinstance(xyz, tuple) and len(xyz) == 3
            and all(type(v) in (int, float) and math.isfinite(v) and 0.0 <= v <= 1e6 for v in xyz))


@dataclass(frozen=True)
class MeterReading:
    """One reading (module rules)."""
    camera: str
    sequence: int
    taken_at: float
    cells: tuple[Cell, ...]
    colorimeter: Xyz | None = None
    colorimeter_at: float | None = None

    def __post_init__(self) -> None:
        """ValueError("meter_reading") unless camera is 1..CAMERA_NAME_MAX printable characters,
        sequence >= 1, taken_at a finite number >= 0, cells METER_CELLS valid cells, and the
        colorimeter's XYZ and its time both None or both present."""
        require(printable(self.camera, 1, CAMERA_NAME_MAX) and whole(self.sequence, 1)
                and type(self.taken_at) in (int, float) and math.isfinite(self.taken_at) and self.taken_at >= 0
                and isinstance(self.cells, tuple) and len(self.cells) == METER_CELLS
                and all(_cell_ok(cell) for cell in self.cells)
                and (self.colorimeter is None) == (self.colorimeter_at is None)
                and (self.colorimeter is None or _xyz_ok(self.colorimeter))
                and (self.colorimeter_at is None or (type(self.colorimeter_at) in (int, float)
                                                     and math.isfinite(self.colorimeter_at))),
                "meter_reading")

    def cell(self, column: int, row: int) -> Cell:
        return self.cells[row * METER_COLUMNS + column]


def half(value: float) -> float:
    """`value` as the wire keeps it (a half float), CLIPPED kept."""
    return struct.unpack("<e", struct.pack("<e", value))[0]


def _packed(cells: tuple[Cell, ...]) -> str:
    return base64.b64encode(struct.pack(f"<{METER_CELLS * 3}e", *(v for cell in cells for v in cell))).decode()


def _unpacked(text: object) -> tuple[Cell, ...]:
    if not isinstance(text, str):
        raise ValueError("cells")
    raw = base64.b64decode(text.encode(), validate=True)
    if len(raw) != METER_CELLS * 6:
        raise ValueError("cells")
    values = struct.unpack(f"<{METER_CELLS * 3}e", raw)
    return tuple((values[i], values[i + 1], values[i + 2]) for i in range(0, len(values), 3))


def encode_meter_reading(reading: MeterReading) -> bytes:
    """Canonical JSON of at most METER_BYTES, the cells packed (module rule)."""
    wire = {"camera": reading.camera, "sequence": reading.sequence, "taken_at": reading.taken_at,
            "cells": _packed(reading.cells),
            "colorimeter": None if reading.colorimeter is None else list(reading.colorimeter),
            "colorimeter_at": reading.colorimeter_at}
    return encode(wire, METER_BYTES, "meter_reading_too_large")


def decode_meter_reading(raw: bytes) -> MeterReading:
    """The reading `raw` encodes; ValueError("meter_reading") for anything else."""
    def build(value: dict[str, Any]) -> MeterReading:
        fields_of(MeterReading, value)
        colorimeter = value["colorimeter"]
        return MeterReading(camera=value["camera"], sequence=value["sequence"], taken_at=value["taken_at"],
                            cells=_unpacked(value["cells"]),
                            colorimeter=None if colorimeter is None else tuple(colorimeter),
                            colorimeter_at=value["colorimeter_at"])
    return decode(raw, METER_BYTES, MeterReading, build, "meter_reading")


__all__ = ["CAMERA_NAME_MAX", "CELL_MAX", "CLIPPED", "METER_BYTES", "METER_CELLS", "METER_COLUMNS", "METER_KEY",
           "METER_ROWS", "Cell", "MeterReading", "Xyz", "decode_meter_reading", "encode_meter_reading", "half"]
