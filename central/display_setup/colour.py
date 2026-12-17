"""Exact colour (decision 0041 §3): the colour matrix from a colorimeter, and the camera's correction
for that display model. Pure.

The colorimeter reads red, green, blue and white at full (raw patches, after the display settings
and the tone curves, so each channel is already linear and white is D65). With P the display's
primaries (columns: each channel's XYZ), the matrix M that makes the display show sRGB's colours is
P^-1 S (S: sRGB's primaries, scaled to the display's white), each row normalised to sum to 1 (white
is the gains' and the curves' job) and its entries bounded to the contract's range.

The camera's correction for a display model is the 3 x 3 on XYZ that takes the camera's reading of
the four patches to the colorimeter's, by least squares, so a later camera-only run on the same
model reads colour as the colorimeter did (the validation: camera alone dE 3 to 6 on saturated
colours; with the correction, within the colorimeter's own).
"""
from __future__ import annotations

from collections.abc import Sequence

from central.display_setup.linear import inverse3, least_squares, mat_mul
from central.display_setup.meter_colour import SRGB_TO_XYZ
from central.display_setup.model import Xyz
from contracts.display_correction import IDENTITY_MATRIX, MATRIX_MAX, MATRIX_MIN, Matrix


def colour_matrix(red: Xyz, green: Xyz, blue: Xyz) -> Matrix:
    """The correction's matrix (module rule). The identity when the primaries span no space."""
    p = [[red[i], green[i], blue[i]] for i in range(3)]
    white_y = red[1] + green[1] + blue[1]
    if white_y <= 0:
        return IDENTITY_MATRIX
    s = [[v * white_y for v in row] for row in SRGB_TO_XYZ]
    try:
        m = mat_mul(inverse3(p), s)
    except ValueError:
        return IDENTITY_MATRIX
    rows = []
    for row in m:
        total = sum(row)
        if total <= 0:
            return IDENTITY_MATRIX
        rows.append([min(MATRIX_MAX, max(MATRIX_MIN, v / total)) for v in row])
    flat = []
    for i, row in enumerate(rows):
        row[i] += 1.0 - sum(row)        # bounding can move a row's sum: the diagonal takes it back
        if not MATRIX_MIN <= row[i] <= MATRIX_MAX:
            return IDENTITY_MATRIX
        flat.extend(row)
    return tuple(flat)  # type: ignore[return-value]


def camera_correction(camera: Sequence[Xyz], colorimeter: Sequence[Xyz]) -> tuple[tuple[float, ...], ...]:
    """The 3 x 3 on XYZ taking `camera`'s readings to `colorimeter`'s (module rule), by least squares
    with a light ridge toward the identity's scale. ValueError("too_few") under three patches."""
    if len(camera) < 3 or len(camera) != len(colorimeter):
        raise ValueError("too_few")
    rows = [list(c) for c in camera]
    out = []
    for i in range(3):
        out.append(tuple(least_squares(rows, [c[i] for c in colorimeter], ridge=1e-9)))
    return tuple(out)
