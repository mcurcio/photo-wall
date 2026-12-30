"""A Display's software correction: what Photo Wall does for what the display's own settings could
not fix (decision 0041). Stdlib only: Central, Display Host and the Player all read it.

- `tone`: three curves (red, green, blue), each TONE_KNOTS knots uniform in the encoded (sRGB)
  signal, knot k the drive value (0..TONE_MAX) for the encoded value k / (TONE_KNOTS - 1). Knot 0
  is 0 (black pinned), a curve never falls, and its last knot is its channel's white: at least
  WHITE_KNOT_MIN, the largest of the three exactly TONE_MAX (so what is left of the white balance
  after the display's own gains rides here, never brightening a channel past its full drive). Between knots
  the value is linear (`tone_at`; the validation found linear on 33 knots within 0.03 % of a spline).
- `matrix`: a 3 x 3 matrix on linear RGB, row-major, each row summing to 1 within MATRIX_ROW_SLACK
  (white stays white: white is the gains' job) and each entry in MATRIX_MIN..MATRIX_MAX.

Rules this module owns (one home each): the knot count and scale, the identity, what a valid
correction is, the curve's interpolation (`tone_at`) and the matrix's product (`matrix_applied`);
the Player's shader mirrors both (player/look_shader.py) and its scalar reference calls them
(player/geometry.py `display_steps`). Where each step sits in the Player's order is the Player's.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

TONE_KNOTS: Final = 33                 # uniform in the encoded signal (decision 0041, validation)
TONE_MAX: Final = 65535                # a knot's drive value, 16 bits
WHITE_KNOT_MIN: Final = TONE_MAX // 2   # a channel's white drive is at least half (a sane white balance)
MATRIX_MIN: Final = -1.0
MATRIX_MAX: Final = 2.0
MATRIX_ROW_SLACK: Final = 1e-6         # each row's sum is 1 within this

Curve = tuple[int, ...]
Matrix = tuple[float, float, float, float, float, float, float, float, float]

IDENTITY_CURVE: Final[Curve] = tuple(round(TONE_MAX * k / (TONE_KNOTS - 1)) for k in range(TONE_KNOTS))
IDENTITY_MATRIX: Final[Matrix] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def valid_curve(curve: object) -> bool:
    """A tuple of TONE_KNOTS ints (never bools) in 0..TONE_MAX, never falling, first 0, last at
    least WHITE_KNOT_MIN."""
    return (isinstance(curve, tuple) and len(curve) == TONE_KNOTS
            and all(type(knot) is int and 0 <= knot <= TONE_MAX for knot in curve)
            and curve[0] == 0 and curve[-1] >= WHITE_KNOT_MIN
            and all(a <= b for a, b in zip(curve, curve[1:], strict=False)))


def valid_tone(tone: object) -> bool:
    """Three valid curves whose largest white (last knot) is exactly TONE_MAX."""
    return (isinstance(tone, tuple) and len(tone) == 3 and all(valid_curve(curve) for curve in tone)
            and max(curve[-1] for curve in tone) == TONE_MAX)


def valid_matrix(matrix: object) -> bool:
    """Nine finite numbers (ints accepted, never bools) in MATRIX_MIN..MATRIX_MAX, each row summing
    to 1 within MATRIX_ROW_SLACK."""
    if not (isinstance(matrix, tuple) and len(matrix) == 9):
        return False
    if not all(type(v) in (int, float) and math.isfinite(v) and MATRIX_MIN <= v <= MATRIX_MAX for v in matrix):
        return False
    return all(abs(sum(matrix[r * 3:r * 3 + 3]) - 1.0) <= MATRIX_ROW_SLACK for r in range(3))


@dataclass(frozen=True)
class DisplayCorrection:
    """The Display's tone curves and colour matrix (module rules). Identity (`IDENTITY_CORRECTION`)
    changes nothing."""
    tone: tuple[Curve, Curve, Curve]
    matrix: Matrix

    def __post_init__(self) -> None:
        """ValueError("display_correction") unless tone is valid (`valid_tone`) and matrix valid."""
        if not (valid_tone(self.tone) and valid_matrix(self.matrix)):
            raise ValueError("display_correction")

    @property
    def tone_is_identity(self) -> bool:
        return all(curve == IDENTITY_CURVE for curve in self.tone)

    @property
    def matrix_is_identity(self) -> bool:
        return tuple(float(v) for v in self.matrix) == IDENTITY_MATRIX


IDENTITY_CORRECTION: Final = DisplayCorrection(tone=(IDENTITY_CURVE,) * 3, matrix=IDENTITY_MATRIX)


def tone_at(curve: Sequence[int], value: float) -> float:
    """The curve's drive value (0..1) for an encoded `value` (clamped to 0..1), linear between knots."""
    x = min(1.0, max(0.0, value)) * (TONE_KNOTS - 1)
    i = min(int(x), TONE_KNOTS - 2)
    t = x - i
    return (curve[i] + (curve[i + 1] - curve[i]) * t) / TONE_MAX


def matrix_applied(matrix: Sequence[float], rgb: Sequence[float]) -> tuple[float, float, float]:
    """`matrix` (row-major) times linear `rgb`, each result clamped to 0 and up (a negative light
    is no light; the gains and the clamp after them bound the top)."""
    r, g, b = rgb
    return tuple(max(0.0, matrix[i * 3] * r + matrix[i * 3 + 1] * g + matrix[i * 3 + 2] * b)
                 for i in range(3))  # type: ignore[return-value]


def correction_wire(correction: DisplayCorrection) -> dict[str, list[Any]]:
    """`correction` as its wire object {"tone": [[...] x 3], "matrix": [9 numbers]}."""
    return {"tone": [list(curve) for curve in correction.tone], "matrix": list(correction.matrix)}


def correction_from_wire(value: object) -> DisplayCorrection:
    """The correction a wire object {"tone": [[...] x 3], "matrix": [9 numbers]} holds;
    ValueError("display_correction") for anything else."""
    if not isinstance(value, dict) or set(value) != {"tone", "matrix"}:
        raise ValueError("display_correction")
    tone: Any = value["tone"]
    matrix: Any = value["matrix"]
    if not (isinstance(tone, list) and len(tone) == 3 and all(isinstance(c, list) for c in tone)
            and isinstance(matrix, list)):
        raise ValueError("display_correction")
    return DisplayCorrection(tone=tuple(tuple(c) for c in tone), matrix=tuple(matrix))  # type: ignore[arg-type]


__all__ = ["IDENTITY_CORRECTION", "IDENTITY_CURVE", "IDENTITY_MATRIX", "MATRIX_MAX", "MATRIX_MIN",
           "MATRIX_ROW_SLACK", "TONE_KNOTS", "TONE_MAX", "WHITE_KNOT_MIN", "Curve", "DisplayCorrection", "Matrix",
           "correction_from_wire", "correction_wire", "matrix_applied", "tone_at", "valid_curve", "valid_matrix", "valid_tone"]
