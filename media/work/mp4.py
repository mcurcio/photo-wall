"""An MP4 or QuickTime file's tables (ISO/IEC 14496-12 and -15), read and written without its pictures: what its video
is like, and a clean file of the same pictures with nothing else in it, neither sound nor place. Pure.

It takes what phones and cameras write, one plain HEVC video from its start to its end, and refuses the rest."""
from __future__ import annotations

import struct
from array import array
from bisect import bisect_right
from collections.abc import Iterator
from itertools import accumulate, pairwise
from typing import Final, NamedTuple

from media.video_check import VideoFacts
from media.work.hevc import UNSPECIFIED, Stream, stream_of

TABLES_BYTES: Final = 4 * 1024**2
"""The most a file's tables may weigh; a phone's five minutes take under one."""
PICTURES_MAX: Final = 20_000
_ROWS: Final = 1 << 20
_BOXES: Final = 256
"""The most boxes in one; a file of a phone has a few dozen."""
_AGREES: Final = .05                                          # seconds
_WAITS: Final = .15                                          # seconds
_UPRIGHT: Final = struct.pack(">9i", 1 << 16, 0, 0, 0, 1 << 16, 0, 0, 0, 1 << 30)
_BT709: Final = 1
_SETS: Final = (32, 33, 34)                                   # the units a decoder needs first: video, sequence, picture
_PLAIN: Final = frozenset({b"hvcC", b"colr", b"pasp", b"fiel", b"btrt", b"chrm"})
"""What a video's description may hold. Another box is HDR, a second eye, or something nobody here has seen."""
_NAMES: Final = {1: "Main", 2: "Main 10"}


class NotPlain(ValueError):
    """The file holds no plain video, or cannot be read. Its text says what was met, never anything of the file's."""


class Box(NamedTuple):
    kind: bytes
    start: int                        # of what it holds
    end: int


class Recorded(NamedTuple):
    """`header`: what goes before the pictures in the clean file. `marks`: where each stretch of pictures starts and
    stops in the one it was read from, in order, one after the other: there can be one a picture."""
    facts: VideoFacts
    keyframe_gap: float
    header: bytes
    marks: array[int]

    @property
    def size(self) -> int:
        return len(self.header) + sum(stop - start for start, stop in self.parts())

    def parts(self) -> Iterator[tuple[int, int]]:
        return zip(self.marks[::2], self.marks[1::2], strict=True)


def box_at(head: bytes, at: int, end: int) -> Box:
    """The box at `at`, by its first 16 bytes; `end`: where whatever holds it ends."""
    if len(head) < 8:
        raise NotPlain("short")
    size, kind = struct.unpack_from(">I4s", head)
    start = at + 8
    if size == 1:
        if len(head) < 16:
            raise NotPlain("short")
        [size], start = struct.unpack_from(">Q", head, 8), at + 16
    stop = end if size == 0 else at + size
    if not start <= stop <= end:
        raise NotPlain("box")
    return Box(kind, start, stop)


def recorded(tables: bytes, file_bytes: int) -> Recorded:
    """`tables`: what the file's `moov` box holds. NotPlain."""
    try:
        return _recorded(memoryview(tables), file_bytes)
    except NotPlain:
        raise
    except (struct.error, ValueError, IndexError, ZeroDivisionError) as error:
        raise NotPlain("unreadable") from error


def _recorded(tables: memoryview, file_bytes: int) -> Recorded:
    movie = _Holder(tables)
    if movie.has(b"mvex"):
        raise NotPlain("in pieces")
    tracks = [track for each in movie.all(b"trak")
              if (track := _Holder(each)).inside(b"mdia").one(b"hdlr")[8:12] == b"vide"]
    if len(tracks) != 1:
        raise NotPlain("not one video")
    [track] = tracks
    media = track.inside(b"mdia")
    table = media.inside(b"minf").inside(b"stbl")
    _in_this_file(media.inside(b"minf").inside(b"dinf").one(b"dref"))

    scale = _after_times(media.one(b"mdhd"))
    if not scale:
        raise NotPlain("no clock")
    sizes, spans = _sizes(table.one(b"stsz")), _runs(table.one(b"stts"), "I")
    count = len(sizes)
    if len(spans) != count:
        raise NotPlain("counts")
    later = _runs(table.one(b"ctts"), "i") if table.has(b"ctts") else [0] * count
    if len(later) != count:
        raise NotPlain("counts")
    keys = [at - 1 for at in _numbers(table.one(b"stss"), "I")] if table.has(b"stss") else list(range(count))
    if not keys or keys[0] != 0 or any(not a < b for a, b in pairwise([*keys, count])):
        raise NotPlain("key frames")
    begins = [0, *accumulate(spans)]
    ticks = begins[count]
    if not 0 < ticks < 1 << 31:
        raise NotPlain("no length")
    lift = max(0, -min(later))
    later = [each + lift for each in later]
    shown = [begin + each for begin, each in zip(begins, later, strict=False)]
    if (first := min(shown)) + ticks <= max(shown):
        raise NotPlain("out of time")
    _whole(track, _after_times(movie.one(b"mvhd")), scale, first - lift, ticks)

    described = _described(table.one(b"stsd"))
    stream = described.stream
    marks, chunks = _parts(table, sizes, file_bytes)
    upright = bytes(_matrix(track.one(b"tkhd"), 40)) == bytes(_matrix(movie.one(b"mvhd"), 36)) == _UPRIGHT
    duration = ticks / scale
    facts = VideoFacts(
        codec="hevc", codec_profile=_NAMES.get(stream.profile, "other"), level=stream.level,
        pixel_format="yuv420p" if (stream.chroma, stream.depth) == (1, 8) else "other",
        full_range=stream.full_range or described.full_range, width=stream.width, height=stream.height,
        sar=described.sar or _shape(track.one(b"tkhd"), stream) or stream.sar, orientation=1 if upright else 0, fps=count / duration, duration=duration)
    gap = max((b - a) / scale for a, b in pairwise([*(begins[key] for key in keys), ticks]))
    header = _header(stream, described.sets, scale, ticks, first, spans, later, keys, sizes, chunks)
    return Recorded(facts, gap, header, marks)


# Reading --------------------------------------------------------------------------------------------------------------

class _Holder:
    """The boxes in a box."""

    def __init__(self, data: memoryview, at: int = 0) -> None:
        self._data, self._boxes = data, list(_boxes(data, at))

    def all(self, kind: bytes) -> list[memoryview]:
        return [self._data[box.start:box.end] for box in self._boxes if box.kind == kind]

    def has(self, kind: bytes) -> bool:
        return any(box.kind == kind for box in self._boxes)

    def one(self, kind: bytes) -> memoryview:
        found = self.all(kind)
        if len(found) != 1:
            raise NotPlain("boxes")
        return found[0]

    def inside(self, kind: bytes) -> _Holder:
        return _Holder(self.one(kind))

    def kinds(self) -> set[bytes]:
        return {box.kind for box in self._boxes}


def _boxes(data: memoryview, at: int) -> Iterator[Box]:
    for _ in range(_BOXES):
        if len(data) - at < 8:                                 # QuickTime may end a list with four zero bytes
            return
        box = box_at(bytes(data[at:at + 16]), at, len(data))
        yield box
        at = box.end
    raise NotPlain("long")


def _after_times(head: memoryview) -> int:
    """The ticks a second of an `mvhd` or `mdhd`."""
    [scale] = struct.unpack_from(">I", head, 20 if head[0] == 1 else 12)
    return int(scale)


def _matrix(head: memoryview, at: int) -> memoryview:
    at += 12 if head[0] == 1 else 0
    if len(head) < at + 36:
        raise NotPlain("short")
    return head[at:at + 36]


def _shape(head: memoryview, stream: Stream) -> float | None:
    """The pixels' shape, where only the size the track is shown at tells it; None: it tells none."""
    wide, high = struct.unpack_from(">II", head, 88 if head[0] == 1 else 76)
    if not (wide and high):
        return None
    shape = wide * stream.height / (high * stream.width)
    return None if abs(shape - 1) < .01 else float(shape)


def _numbers(table: memoryview, kind: str, each: int = 1) -> tuple[int, ...]:
    """A table of `each` columns after its version and its count of rows."""
    [rows] = struct.unpack_from(">I", table, 4)
    if rows > _ROWS:
        raise NotPlain("long")
    return struct.unpack_from(f">{rows * each}{kind}", table, 8)


def _runs(table: memoryview, kind: str) -> list[int]:
    """One value a picture, from a table of (pictures, value)."""
    [rows] = struct.unpack_from(">I", table, 4)
    values: list[int] = []
    if rows > PICTURES_MAX:
        raise NotPlain("long")
    for row in range(rows):
        count, value = struct.unpack_from(f">I{kind}", table, 8 + 8 * row)
        if len(values) + count > PICTURES_MAX:
            raise NotPlain("long")
        values += [value] * count
    return values


def _sizes(table: memoryview) -> list[int]:
    size, count = struct.unpack_from(">II", table, 4)
    if not 0 < count <= PICTURES_MAX:
        raise NotPlain("long")
    sizes = [size] * count if size else list(struct.unpack_from(f">{count}I", table, 12))
    if not all(sizes):
        raise NotPlain("an empty picture")
    return sizes


def _in_this_file(references: memoryview) -> None:
    [count] = struct.unpack_from(">I", references, 4)
    held = [references[box.start:box.end] for box in _boxes(references, 8)]
    if count != 1 or len(held) != 1 or not held[0][3] & 1:
        raise NotPlain("in another file")


def _whole(track: _Holder, movie_scale: int, scale: int, first: int, ticks: int) -> None:
    """Shown from its first picture to its last, once and at its own pace: what was cut in an editor is not."""
    if not track.has(b"edts"):
        return
    edits = track.inside(b"edts").one(b"elst")
    [count], row = struct.unpack_from(">I", edits, 4), ">QqI" if edits[0] == 1 else ">IiI"
    each = [struct.unpack_from(row, edits, 8 + index * struct.calcsize(row)) for index in range(min(count, 3))]
    if len(each) == 2 and each[0][1] == -1 and each[0][0] / movie_scale <= _WAITS:
        del each[0]                                            # the sound began a moment before the picture
    if len(each) != 1:
        raise NotPlain("cut")
    [(length, at, pace)] = each
    if pace != 1 << 16 or not (at == 0 or abs(at - first) / scale <= _AGREES) or (
            length and abs(length / movie_scale - ticks / scale) > _AGREES):
        raise NotPlain("cut")


class _Described(NamedTuple):
    sets: bytes                       # the decoder's own box
    stream: Stream
    sar: float | None
    full_range: bool


def _described(descriptions: memoryview) -> _Described:
    [count] = struct.unpack_from(">I", descriptions, 4)
    [box, *others] = _boxes(descriptions, 8)
    if count != 1 or others or box.kind != b"hvc1":            # `hev1` may change its mind between pictures
        raise NotPlain("not plain HEVC")
    entry = descriptions[box.start:box.end]
    held = _Holder(entry, 78)
    if held.kinds() - _PLAIN:
        raise NotPlain("more than a plain video")
    sets, stream = _decoder(held.one(b"hvcC"))
    if min(stream.width, stream.height) < 1:
        raise NotPlain("no size")
    if struct.unpack_from(">HH", entry, 24) != (stream.width, stream.height) or not stream.from_corner:
        raise NotPlain("cropped")
    if any(field[0] != 1 for field in held.all(b"fiel")):
        raise NotPlain("interlaced")
    colours, full_range = [stream.colour], False
    for colour in held.all(b"colr"):
        if colour[:4] not in (b"nclx", b"nclc"):
            raise NotPlain("colour")
        primaries, transfer, matrix = struct.unpack_from(">HHH", colour, 4)
        colours.append((primaries, transfer, matrix))
        full_range |= colour[:4] == b"nclx" and bool(colour[10] & 0x80)
    if any(each not in (_BT709, UNSPECIFIED) for colour in colours for each in colour):
        raise NotPlain("colour")
    sar = None
    for shape in held.all(b"pasp"):
        across, down = struct.unpack_from(">II", shape)
        sar = across / down
    return _Described(sets, stream, sar, full_range)


def _decoder(config: memoryview) -> tuple[bytes, Stream]:
    """The `hvcC` with the sets a decoder needs and no other unit, which may say anything."""
    at, kept, stream = 23, [], None
    for _ in range(config[22]):
        kind, [count] = config[at] & 0x3f, struct.unpack_from(">H", config, at + 1)
        at, units = at + 3, []
        for _ in range(count):
            [size] = struct.unpack_from(">H", config, at)
            unit = bytes(config[at + 2:at + 2 + size])
            if len(unit) != size:
                raise NotPlain("short")
            units.append(struct.pack(">H", size) + unit)
            at += 2 + size
            if kind == 33:
                if stream is not None:
                    raise NotPlain("two streams")
                stream = stream_of(unit)
        if kind in _SETS:
            kept.append(struct.pack(">BH", 0x80 | kind, count) + b"".join(units))
    if stream is None or len(kept) != len(_SETS):
        raise NotPlain("no decoder's sets")
    return bytes(config[:22]) + bytes([len(kept)]) + b"".join(kept), stream


def _parts(table: _Holder, sizes: list[int], file_bytes: int) -> tuple[array[int], list[int]]:
    """Where the pictures are; and how many each stretch of them holds."""
    starts = _numbers(table.one(b"stco"), "I") if table.has(b"stco") else _numbers(table.one(b"co64"), "Q")
    rows = list(zip(*[iter(_numbers(table.one(b"stsc"), "I", 3))] * 3, strict=True))
    from_chunk = [row[0] - 1 for row in rows]
    if not rows or from_chunk[0] != 0 or any(not a < b for a, b in pairwise(from_chunk)) or any(
            row[2] != 1 for row in rows) or len(starts) > len(sizes):
        raise NotPlain("chunks")
    marks, chunks, done = array("Q"), [], 0
    for index, start in enumerate(starts):
        held = rows[bisect_right(from_chunk, index) - 1][1]
        stop = start + sum(sizes[done:done + held])
        if not held or done + held > len(sizes) or stop > file_bytes or (marks and start < marks[-1]):
            raise NotPlain("chunks")
        if marks and marks[-1] == start:
            marks[-1] = stop
        else:
            marks.extend((start, stop))
        chunks.append(held)
        done += held
    if done != len(sizes):
        raise NotPlain("chunks")
    return marks, chunks


# Writing --------------------------------------------------------------------------------------------------------------

def _box(kind: bytes, *held: bytes) -> bytes:
    data = b"".join(held)
    return struct.pack(">I4s", len(data) + 8, kind) + data


def _table(kind: bytes, rows: list[tuple[int, ...]]) -> bytes:
    return _box(kind, struct.pack(">II", 0, len(rows)), *(struct.pack(f">{len(row)}I", *row) for row in rows))


def _in_runs(values: list[int]) -> list[tuple[int, ...]]:
    runs: list[tuple[int, ...]] = []
    for value in values:
        if runs and runs[-1][1] == value:
            runs[-1] = runs[-1][0] + 1, value
        else:
            runs.append((1, value))
    return runs


def _header(stream: Stream, sets: bytes, scale: int, ticks: int, first: int, spans: list[int], later: list[int],
            keys: list[int], sizes: list[int], chunks: list[int]) -> bytes:
    """Everything before the pictures, which follow one another. One clock throughout, and no time of day."""
    shown = struct.pack(">HH", stream.width, stream.height)
    entry = _box(b"hvc1", bytes(6), struct.pack(">H", 1), bytes(16), shown, struct.pack(">IIIH", 72 << 16, 72 << 16, 0, 1),
                 bytes(32), struct.pack(">Hh", 24, -1), _box(b"hvcC", sets),
                 _box(b"colr", b"nclx", struct.pack(">HHHB", _BT709, _BT709, _BT709, 0)),
                 _box(b"pasp", struct.pack(">II", 1, 1)))
    held = [(chunk, count, 1) for chunk, count in enumerate(chunks, 1)]
    by_chunk = [row for before, row in zip([None, *held], held, strict=False) if before is None or before[1] != row[1]]

    def with_offsets(starts: list[int]) -> bytes:
        table = _box(b"stbl", _box(b"stsd", struct.pack(">II", 0, 1), entry), _table(b"stts", _in_runs(spans)),
                     _table(b"ctts", _in_runs(later)) if any(later) else b"",
                     _table(b"stss", [(key + 1,) for key in keys]), _table(b"stsc", list(by_chunk)),
                     _box(b"stsz", struct.pack(f">III{len(sizes)}I", 0, 0, len(sizes), *sizes)),
                     _table(b"stco", [(start,) for start in starts]))
        info = _box(b"minf", _box(b"vmhd", struct.pack(">IQ", 1, 0)),
                    _box(b"dinf", _box(b"dref", struct.pack(">II", 0, 1), _box(b"url ", struct.pack(">I", 1)))), table)
        media = _box(b"mdia", _box(b"mdhd", struct.pack(">IIIIIHH", 0, 0, 0, scale, ticks, 0x55c4, 0)),
                     _box(b"hdlr", bytes(8), b"vide", bytes(12), b"video\0"), info)
        track = _box(b"trak", _box(b"tkhd", struct.pack(">IIIIII", 3, 0, 0, 1, 0, ticks), bytes(16), _UPRIGHT,
                                   struct.pack(">II", stream.width << 16, stream.height << 16)),
                     _box(b"edts", _box(b"elst", struct.pack(">IIIiI", 0, 1, ticks, first, 1 << 16))), media)
        movie = _box(b"moov", _box(b"mvhd", struct.pack(">IIIIIIH", 0, 0, 0, scale, ticks, 1 << 16, 1 << 8), bytes(10), _UPRIGHT,
                                   bytes(24), struct.pack(">I", 2)), track)
        return (_box(b"ftyp", b"isom", struct.pack(">I", 512), b"isomiso2mp41hvc1") + movie
                + struct.pack(">I4s", 8 + sum(sizes), b"mdat"))

    weighs, held_before = [0, *accumulate(sizes)], [0, *accumulate(chunks)]
    begins = [weighs[done] for done in held_before[:-1]]
    before = len(with_offsets(begins))                         # as long, whatever the offsets are
    return with_offsets([before + begin for begin in begins])


__all__ = ["TABLES_BYTES", "Box", "NotPlain", "Recorded", "box_at", "recorded"]
