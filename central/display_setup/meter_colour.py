"""A meter reading's cells as light (decision 0041 §3). Pure.

- Camera RGB to XYZ: each camera model's matrix (`CAMERA_TO_XYZ`). The IMX708's (Camera Module 3)
  is the Raspberry Pi tuning file's 6500 K white gains and colour matrix (imx708.json, `rpi.awb`
  and `rpi.ccm`) composed with sRGB's primaries; the validation found a camera alone not accurate
  enough for colour, so Exact colour replaces it per display model (`colour.camera_correction`).
  Luminance is kept in the meter's own units (`CANDELA_PER_UNIT` a nominal scale): every light the
  run learns is measured by the same meter, so the scale cancels in every ratio the Player draws.
- Where the screen is: the cells that change most between a white and a black screen, less a
  cell's border (`screen_cells`).
- A patch's light: the mean XYZ of its cells, clipped cells left out (`patch`).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Final

from central.display_setup.linear import mat_vec
from central.display_setup.model import Xyz
from contracts.meter import CLIPPED, METER_CELLS, METER_COLUMNS, METER_ROWS, MeterReading

# sRGB (linear) to XYZ, D65 (IEC 61966-2-1).
SRGB_TO_XYZ: Final = ((0.4124, 0.3576, 0.1805), (0.2126, 0.7152, 0.0722), (0.0193, 0.1192, 0.9505))
_IMX708_GAINS: Final = (2.05, 1.0, 1.62)            # rpi.awb at 6500 K: red and blue gains over green
_IMX708_CCM: Final = ((1.64, -0.48, -0.16), (-0.29, 1.62, -0.33), (-0.03, -0.52, 1.55))   # rpi.ccm at 6500 K


def _composed(ccm: tuple[tuple[float, ...], ...], gains: tuple[float, float, float]) -> tuple[tuple[float, ...], ...]:
    scaled = tuple(tuple(ccm[i][j] * gains[j] for j in range(3)) for i in range(3))
    return tuple(tuple(sum(SRGB_TO_XYZ[i][k] * scaled[k][j] for k in range(3)) for j in range(3)) for i in range(3))


CAMERA_TO_XYZ: Final[Mapping[str, tuple[tuple[float, ...], ...]]] = MappingProxyType({
    "imx708": _composed(_IMX708_CCM, _IMX708_GAINS),
    "imx708_wide": _composed(_IMX708_CCM, _IMX708_GAINS),
})
GENERIC_CAMERA: Final = _composed(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), (1.9, 1.0, 1.6))
CANDELA_PER_UNIT: Final = 1.0                        # nominal: the meter's units are its own
SCREEN_SHARE: Final = 0.5                            # a screen cell changes by more than this share of the most


def camera_matrix(camera: str) -> tuple[tuple[float, ...], ...]:
    return CAMERA_TO_XYZ.get(camera, GENERIC_CAMERA)


def cell_xyz(reading: MeterReading, index: int,
             correction: tuple[tuple[float, ...], ...] | None = None) -> Xyz | None:
    """Cell `index` as XYZ (None when clipped), through the camera's matrix and then `correction`
    (a 3 x 3 on XYZ, Exact colour's per display model) when given."""
    cell = reading.cells[index]
    if CLIPPED in cell:
        return None
    xyz = mat_vec(camera_matrix(reading.camera), cell)
    if correction is not None:
        xyz = mat_vec(correction, xyz)
    return (xyz[0], xyz[1], xyz[2])


def patch(reading: MeterReading, cells: Iterable[int],
          correction: tuple[tuple[float, ...], ...] | None = None) -> Xyz:
    """The mean XYZ of `cells` that are not clipped. ValueError("patch_clipped") when every cell is,
    ValueError("patch_empty") with no cells."""
    chosen = tuple(cells)
    if not chosen:
        raise ValueError("patch_empty")
    values = [xyz for xyz in (cell_xyz(reading, i, correction) for i in chosen) if xyz is not None]
    if not values:
        raise ValueError("patch_clipped")
    n = len(values)
    return (sum(v[0] for v in values) / n, sum(v[1] for v in values) / n, sum(v[2] for v in values) / n)


def luminance(reading: MeterReading, index: int) -> float | None:
    xyz = cell_xyz(reading, index)
    return None if xyz is None else xyz[1]


def screen_cells(white: MeterReading, black: MeterReading) -> frozenset[int]:
    """The cells inside the screen: those whose luminance rises from `black` to `white` by more than
    SCREEN_SHARE of the largest rise, less any cell with a neighbour (of 4) outside, so no cell
    straddles the screen's edge. A cell clipped in `white` counts as risen most. Empty when nothing
    rose."""
    rises = []
    for i in range(METER_CELLS):
        w, b = luminance(white, i), luminance(black, i)
        rises.append(float("inf") if w is None else max(0.0, w - (b or 0.0)))
    finite = [r for r in rises if r != float("inf")]
    top = max(finite, default=0.0)
    if top <= 0 and float("inf") not in rises:
        return frozenset()
    inside = {i for i, r in enumerate(rises) if r == float("inf") or r > SCREEN_SHARE * top}

    def kept(i: int) -> bool:
        column, row = i % METER_COLUMNS, i // METER_COLUMNS
        neighbours = [(column + dx, row + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        return all(0 <= c < METER_COLUMNS and 0 <= r < METER_ROWS and r * METER_COLUMNS + c in inside
                   for c, r in neighbours)
    return frozenset(i for i in inside if kept(i))


def chromaticity(xyz: Xyz) -> tuple[float, float]:
    """CIE 1976 u'v' of `xyz`; (0, 0) for black."""
    x, y, z = xyz
    d = x + 15 * y + 3 * z
    return (0.0, 0.0) if d <= 0 else (4 * x / d, 9 * y / d)


def card_lux(card: Xyz, reflectance: float = 0.18) -> float:
    """The light on a grey card of `reflectance` (a Lambertian surface: E = pi L / rho), lux in the
    meter's units."""
    return 3.141592653589793 * card[1] * CANDELA_PER_UNIT / reflectance
