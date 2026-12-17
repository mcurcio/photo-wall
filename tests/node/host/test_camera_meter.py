"""The camera meter on a Node (decision 0041 §3, appliance/host/meter.py): a raw frame as a grid,
exposures merged, when a reading is put, the colorimeter's line."""
from __future__ import annotations

from appliance.host.meter import (
    EXPOSURES,
    CameraMeter,
    RawFrame,
    grid_of,
    merged,
    moved,
    spotread_xyz,
)
from contracts.meter import CLIPPED, METER_CELLS, METER_COLUMNS, METER_KEY, decode_meter_reading

WIDTH, HEIGHT = 384, 288        # 16 x 16 pixels a cell


def frame(level: float, exposure: float, *, bright_cell: int | None = None, order: str = "RGGB") -> RawFrame:
    """A flat frame: red at `level`, green at half, blue at a quarter of full scale times the
    exposure's share of the longest; one cell 40x brighter."""
    black, white = 64, 4095
    span = white - black
    pixels = []
    for y in range(HEIGHT):
        for x in range(WIDTH):
            cell = (y * 18 // HEIGHT) * METER_COLUMNS + x * 24 // WIDTH
            gain = 40.0 if cell == bright_cell else 1.0
            colour = order[(y % 2) * 2 + x % 2]
            share = {"R": level, "G": level / 2, "B": level / 4}[colour] * gain * exposure / EXPOSURES[0]
            pixels.append(black + min(span, round(share * span)))
    return RawFrame(pixels, WIDTH, HEIGHT, black, white, order, exposure)


def test_a_flat_frame_is_a_flat_grid_of_linear_rgb():
    grid = grid_of(frame(0.4, EXPOSURES[0]))
    assert len(grid) == METER_CELLS
    r, g, b = grid[100]
    assert abs(r - 0.4) < 0.002 and abs(g - 0.2) < 0.002 and abs(b - 0.1) < 0.002


def test_the_bayer_order_is_read():
    rggb = frame(0.4, EXPOSURES[0])
    as_bggr = RawFrame(rggb.pixels, WIDTH, HEIGHT, rggb.black, rggb.white, "BGGR", rggb.exposure)
    red, _, blue = grid_of(as_bggr)[5]
    assert abs(red - 0.1) < 0.002 and abs(blue - 0.4) < 0.002     # the same pixels, read as BGGR


def test_each_cell_comes_from_its_longest_unclipped_exposure():
    grids = [(exposure, grid_of(frame(0.4, exposure, bright_cell=7))) for exposure in EXPOSURES]
    cells = merged(grids)
    assert grids[0][1][7] is None                     # the bright cell clips at the longest exposure
    assert abs(cells[0][0] - 0.4 / EXPOSURES[0]) < 0.1
    assert abs(cells[7][0] / cells[0][0] - 40) < 1.0  # from a shorter one, in the same units


def test_a_cell_clipped_everywhere_is_marked():
    grids = [(e, [None] * METER_CELLS) for e in EXPOSURES]
    assert merged(grids)[0] == (CLIPPED, CLIPPED, CLIPPED)


def test_a_reading_is_put_when_it_moves_and_every_half_minute():
    puts = []
    now = [1000.0]
    level = [0.4]
    meter = CameraMeter(lambda key, raw: puts.append((key, raw)), lambda e: frame(level[0], e), "imx708",
                        clock=lambda: now[0])
    first = meter.sample()
    assert puts and puts[0][0] == METER_KEY and decode_meter_reading(puts[0][1]) == first
    now[0] += 1
    meter.sample()
    assert len(puts) == 1                             # nothing moved
    level[0] = 0.41
    now[0] += 1
    meter.sample()
    assert len(puts) == 2
    now[0] += 31
    meter.sample()
    assert len(puts) == 3                             # the repeat
    assert not moved(decode_meter_reading(puts[1][1]), decode_meter_reading(puts[2][1]))


def test_spotread_is_read_and_its_absence_is_none():
    out = " Result is XYZ: 95.123456 100.000000 108.900000, D50 Lab: 100.0 0.0 0.0\n"
    assert spotread_xyz(lambda argv: out) == (95.123456, 100.0, 108.9)
    assert spotread_xyz(lambda argv: "no instrument\n") is None
