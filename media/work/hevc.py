"""What an HEVC stream says of itself in its sequence parameter set (H.265 §7.3.2.2), as far as a Player must know: a
phone's file can name a colour or a size outside it that the decoder does not go by. Pure."""
from __future__ import annotations

from typing import Final, NamedTuple

UNSPECIFIED: Final = 2
"""H.273: no colour primaries, transfer or matrix is stated."""
_SET_BYTES: Final = 4096
_SAR: Final = {1: (1, 1), 2: (12, 11), 3: (10, 11), 4: (16, 11), 5: (40, 33), 6: (24, 11), 7: (20, 11), 8: (32, 11),
               9: (80, 33), 10: (18, 11), 11: (15, 11), 12: (64, 33), 13: (160, 99), 14: (4, 3), 15: (3, 2), 16: (2, 1)}


class Stream(NamedTuple):
    profile: int                      # 1 is Main
    level: int                        # 30 x the level
    chroma: int                       # 1 is 4:2:0
    depth: int                        # the deeper of brightness and colour
    width: int
    height: int
    from_corner: bool                 # the picture starts at the top left of what is decoded
    sar: float
    full_range: bool
    colour: tuple[int, int, int]      # H.273 primaries, transfer, matrix


class _Bits:
    """ValueError past the end."""

    def __init__(self, data: bytes) -> None:
        self._all, self._left = int.from_bytes(data), len(data) * 8

    def u(self, count: int) -> int:
        self._left -= count
        if self._left < 0:
            raise ValueError("hevc_short")
        return self._all >> self._left & (1 << count) - 1

    def ue(self, most: int = 1 << 16) -> int:
        zeros = 0
        while not self.u(1):
            zeros += 1
            if zeros > 31:
                raise ValueError("hevc_number")
        value = (1 << zeros) - 1 + self.u(zeros)
        if value > most:
            raise ValueError("hevc_number")
        return value


def stream_of(unit: bytes) -> Stream:
    """Of a sequence parameter set as it is stored, its two header bytes first. ValueError."""
    if len(unit) > _SET_BYTES:
        raise ValueError("hevc_long")
    bits = _Bits(unit[2:].replace(b"\0\0\3", b"\0\0"))
    bits.u(4)
    layers = bits.u(3)                                         # above the first
    bits.u(1)
    bits.u(3)
    profile = bits.u(5)
    bits.u(80)
    level = bits.u(8)
    _skip_layers(bits, layers)
    bits.ue()
    chroma = bits.ue(3)
    if chroma == 3:
        bits.u(1)
    width, height, from_corner = bits.ue(), bits.ue(), True
    if bits.u(1):
        left, right, top, bottom = (bits.ue() for _ in range(4))
        across, down = 2 if chroma in (1, 2) else 1, 2 if chroma == 1 else 1
        width, height = width - across * (left + right), height - down * (top + bottom)
        from_corner = not (left or top)
    depth = 8 + max(bits.ue(8), bits.ue(8))
    order_bits = bits.ue(12) + 4
    for _ in range(layers + 1 if bits.u(1) else 1):
        for _ in range(3):
            bits.ue(1 << 31)
    for _ in range(6):
        bits.ue()
    if bits.u(1) and bits.u(1):
        _skip_scaling_lists(bits)
    bits.u(2)
    if bits.u(1):
        bits.u(8)
        bits.ue()
        bits.ue()
        bits.u(1)
    _skip_picture_sets(bits)
    if bits.u(1):
        for _ in range(bits.ue(32)):
            bits.u(order_bits + 1)
    bits.u(2)
    sar, full_range, colour = _shown(bits) if bits.u(1) else (1., False, (UNSPECIFIED,) * 3)
    return Stream(profile, level, chroma, depth, width, height, from_corner, sar, full_range, colour)


def _skip_layers(bits: _Bits, layers: int) -> None:
    told = [(bits.u(1), bits.u(1)) for _ in range(layers)]
    if layers:
        bits.u(2 * (8 - layers))
    for profile, level in told:
        bits.u(88 * profile + 8 * level)


def _skip_scaling_lists(bits: _Bits) -> None:
    for size in range(4):
        for _ in range(2 if size == 3 else 6):
            if not bits.u(1):
                bits.ue()
                continue
            for _ in range(min(64, 1 << 4 + 2 * size) + (size > 1)):
                bits.ue()


def _skip_picture_sets(bits: _Bits) -> None:
    """Which pictures a picture may be made from: a set may be told as another's with changes, so each is worked out."""
    sets: list[list[int]] = []
    for index in range(bits.ue(64)):
        if index and bits.u(1):
            by = (-1 if bits.u(1) else 1) * (bits.ue(1 << 15) + 1)
            changed = []
            for distance in (*sets[-1], 0):
                if bits.u(1) or bits.u(1):                     # used by this picture, or else kept for a later one
                    changed.append(distance + by)
        else:
            counts, changed = (bits.ue(16), bits.ue(16)), []
            for sign, count in zip((-1, 1), counts, strict=True):
                at = 0
                for _ in range(count):
                    at += sign * (bits.ue(1 << 15) + 1)
                    bits.u(1)
                    changed.append(at)
        sets.append([*sorted((at for at in changed if at < 0), reverse=True), *sorted(at for at in changed if at > 0)])


def _shown(bits: _Bits) -> tuple[float, bool, tuple[int, int, int]]:
    """The pixels' shape and the colour (§E.2.1)."""
    sar, full_range, colour = (1, 1), False, (UNSPECIFIED,) * 3
    if bits.u(1):
        kind = bits.u(8)
        sar = (bits.u(16), bits.u(16)) if kind == 255 else _SAR.get(kind, (1, 1))
    if bits.u(1):
        bits.u(1)
    if bits.u(1):
        bits.u(3)
        full_range = bool(bits.u(1))
        if bits.u(1):
            colour = (bits.u(8), bits.u(8), bits.u(8))
    return sar[0] / sar[1] if all(sar) else 1., full_range, colour


__all__ = ["UNSPECIFIED", "Stream", "stream_of"]
