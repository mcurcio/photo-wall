"""The small linear algebra display setup's fits need, on plain floats (the package is pure:
no numpy). Matrices are row-major lists of rows. Pure."""
from __future__ import annotations

from collections.abc import Sequence

Vector = list[float]
Matrix = list[list[float]]


def solve(a: Sequence[Sequence[float]], b: Sequence[float]) -> Vector:
    """x with a x = b, by Gaussian elimination with partial pivoting. ValueError("singular") when
    `a` is (numerically) singular."""
    n = len(b)
    m = [list(map(float, row)) + [float(value)] for row, value in zip(a, b, strict=True)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[pivot][col]) < 1e-12:
            raise ValueError("singular")
        m[col], m[pivot] = m[pivot], m[col]
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                if f:
                    m[r] = [x - f * y for x, y in zip(m[r], m[col], strict=True)]
    return [m[i][n] / m[i][i] for i in range(n)]


def least_squares(rows: Sequence[Sequence[float]], values: Sequence[float], ridge: float = 0.0) -> Vector:
    """The x minimising |rows x - values|^2 + ridge |x|^2 (normal equations). ValueError("singular")."""
    k = len(rows[0])
    ata = [[sum(r[i] * r[j] for r in rows) + (ridge if i == j else 0.0) for j in range(k)] for i in range(k)]
    atb = [sum(r[i] * v for r, v in zip(rows, values, strict=True)) for i in range(k)]
    return solve(ata, atb)


def mat_vec(a: Sequence[Sequence[float]], v: Sequence[float]) -> Vector:
    return [sum(x * y for x, y in zip(row, v, strict=True)) for row in a]


def mat_mul(a: Sequence[Sequence[float]], b: Sequence[Sequence[float]]) -> Matrix:
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))] for i in range(len(a))]


def inverse3(a: Sequence[Sequence[float]]) -> Matrix:
    """The inverse of a 3 x 3 matrix. ValueError("singular")."""
    columns = [solve(a, [1.0 if i == j else 0.0 for i in range(3)]) for j in range(3)]
    return [[columns[j][i] for j in range(3)] for i in range(3)]


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("empty")
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def quantile(values: Sequence[float], q: float) -> float:
    """The q-quantile (0..1), linear between order statistics."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("empty")
    x = q * (len(ordered) - 1)
    i = int(x)
    if i >= len(ordered) - 1:
        return ordered[-1]
    return ordered[i] + (ordered[i + 1] - ordered[i]) * (x - i)
