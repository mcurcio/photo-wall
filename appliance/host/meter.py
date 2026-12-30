"""The camera meter (decision 0041 §3): a Node with a camera states what it sees on its host line's
state as contracts/meter.py METER_KEY, beside the wired light sensor's key. Nothing asks it: it
states, Central consumes (0037: "each hardware device has its own NATS and is responsible for its
own API ... Central is a mere consumer").

Every CYCLE_SECONDS the meter takes one raw frame at each of EXPOSURES (fixed exposure and unity
gain: no auto exposure, no white balance, no processing), turns each into a grid of mean linear
camera RGB (`grid_of`: the Bayer quads of each cell, black level off, over full scale; a cell with
any sampled quad at CLIP_SHARE of full scale or more is clipped in that frame), and merges them
(`merged`: each cell from its longest unclipped exposure, over that exposure, so every cell is in
full scale per second). The reading is put when any cell moved by more than CHANGE_SHARE since the
last put, and at least every REPEAT_SECONDS.

The camera is reached through Picamera2 when it is installed (`picamera2_frames`); a Node with no
camera, or no camera stack, states no meter key and logs once. The image does not carry the camera
stack yet: the bench step installs it (the PR says so). The colorimeter (Exact colour) is ArgyllCMS
`spotread` on the same Node, read when it is installed and a colorimeter is plugged in
(`spotread_xyz`).
"""
from __future__ import annotations

import importlib
import logging
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from contracts.meter import (
    CELL_MAX,
    CLIPPED,
    METER_COLUMNS,
    METER_KEY,
    METER_ROWS,
    MeterReading,
    encode_meter_reading,
    half,
)

log = logging.getLogger(__name__)

EXPOSURES: Final = (1 / 30, 1 / 250, 1 / 2000)     # seconds, unity gain
CYCLE_SECONDS: Final = 1.0
CHANGE_SHARE: Final = 0.005
REPEAT_SECONDS: Final = 30.0
CLIP_SHARE: Final = 0.95
QUAD_STRIDE: Final = 8                              # every 8th Bayer quad each way (speed; plenty per cell)
SPOTREAD_SECONDS: Final = 20.0


@dataclass(frozen=True)
class RawFrame:
    """One raw Bayer frame: `pixels` row-major, `width` x `height`, its black and white levels, the
    Bayer order of its top-left quad ("RGGB", "BGGR", "GRBG", "GBRG") and its exposure (seconds)."""
    pixels: Sequence[int]
    width: int
    height: int
    black: int
    white: int
    order: str
    exposure: float


Grid = list[tuple[float, float, float] | None]       # None: clipped in this frame


def grid_of(frame: RawFrame) -> Grid:
    """The frame's METER_COLUMNS x METER_ROWS grid (module rule)."""
    offsets = {colour: [] for colour in "RGB"}
    for index, colour in enumerate(frame.order):
        offsets[colour].append((index // 2, index % 2))
    span = max(1, frame.white - frame.black)
    sums = [[0.0, 0.0, 0.0] for _ in range(METER_COLUMNS * METER_ROWS)]
    counts = [0] * (METER_COLUMNS * METER_ROWS)
    clipped = [False] * (METER_COLUMNS * METER_ROWS)
    limit = CLIP_SHARE * span
    pixels, width = frame.pixels, frame.width
    for qy in range(0, frame.height // 2, QUAD_STRIDE):
        row = min(METER_ROWS - 1, qy * 2 * METER_ROWS // frame.height)
        for qx in range(0, width // 2, QUAD_STRIDE):
            cell = row * METER_COLUMNS + min(METER_COLUMNS - 1, qx * 2 * METER_COLUMNS // width)
            values = []
            for colour in "RGB":
                total = 0.0
                for dy, dx in offsets[colour]:
                    value = pixels[(qy * 2 + dy) * width + qx * 2 + dx] - frame.black
                    if value >= limit:
                        clipped[cell] = True
                    total += max(0, value)
                values.append(total / len(offsets[colour]) / span)
            for k in range(3):
                sums[cell][k] += values[k]
            counts[cell] += 1
    return [None if clipped[i] or counts[i] == 0 else (sums[i][0] / counts[i], sums[i][1] / counts[i],
                                                        sums[i][2] / counts[i])
            for i in range(len(sums))]


def merged(grids: Iterable[tuple[float, Grid]]) -> tuple[tuple[float, float, float], ...]:
    """Each cell from its longest unclipped exposure, over that exposure (module rule); CLIPPED in
    every channel when clipped in all, or past CELL_MAX."""
    ordered = sorted(grids, key=lambda pair: -pair[0])
    cells = []
    for i in range(METER_COLUMNS * METER_ROWS):
        value = None
        for exposure, grid in ordered:
            if grid[i] is not None:
                value = tuple(v / exposure for v in grid[i])  # type: ignore[union-attr]
                break
        if value is None or max(value) > CELL_MAX:
            cells.append((CLIPPED, CLIPPED, CLIPPED))
        else:
            cells.append((half(value[0]), half(value[1]), half(value[2])))
    return tuple(cells)


def moved(last: MeterReading | None, now: MeterReading) -> bool:
    """Any cell moved by more than CHANGE_SHARE (relative), or the colorimeter's reading changed."""
    if last is None or last.colorimeter != now.colorimeter:
        return True
    for a, b in zip(last.cells, now.cells, strict=True):
        for x, y in zip(a, b, strict=True):
            if (x == CLIPPED) != (y == CLIPPED):
                return True
            if x != CLIPPED and abs(x - y) > CHANGE_SHARE * max(abs(x), 1e-6):
                return True
    return False


def spotread_xyz(run: Callable[[list[str]], str] | None = None) -> tuple[float, float, float] | None:
    """One colorimeter reading through ArgyllCMS `spotread -x -O` (XYZ, cd/m2), or None when Argyll
    or a colorimeter is not there or the reading fails."""
    if run is None:
        if shutil.which("spotread") is None:
            return None

        def run(argv: list[str]) -> str:
            return subprocess.run(argv, capture_output=True, text=True, timeout=SPOTREAD_SECONDS, check=True).stdout
    try:
        out = run(["spotread", "-x", "-O", "-e"])
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if "Result is XYZ:" in line:
            parts = line.split("XYZ:")[1].split(",")[0].split()
            try:
                x, y, z = (float(v) for v in parts[:3])
            except ValueError:
                return None
            return (x, y, z)
    return None


def picamera2_frames() -> Callable[[float], RawFrame] | None:
    """A capture function (exposure -> RawFrame) on the first camera through Picamera2, or None when
    Picamera2 or a camera is not there.

    Picamera2 is Raspberry Pi's package, outside the Debian pin every Node package's Depends comes
    from (debian-packaging/snapshot.list), so no package can depend on it: it is installed by hand
    on a meter Node and found by name at run time, which the build's import check
    (scripts/import_check.py) rightly does not count as a direct import."""
    try:
        Picamera2 = importlib.import_module("picamera2").Picamera2
    except ImportError:
        return None
    try:
        camera = Picamera2()
        config = camera.create_still_configuration(raw={}, buffer_count=2)
        camera.configure(config)
        camera.set_controls({"AeEnable": False, "AwbEnable": False, "AnalogueGain": 1.0})
        camera.start()
    except Exception:  # noqa: BLE001 - no camera is a normal Node
        log.info("meter: no camera")
        return None
    properties = camera.camera_properties
    model = str(properties.get("Model", "camera"))
    order = str(config["raw"]["format"])[1:5] if str(config["raw"]["format"]).startswith("S") else "RGGB"

    def capture(exposure: float) -> RawFrame:
        camera.set_controls({"ExposureTime": round(exposure * 1e6)})
        for _ in range(3):              # a control takes effect a few frames later
            request = camera.capture_request()
            metadata = request.get_metadata()
            array = request.make_array("raw")
            request.release()
            if abs(metadata.get("ExposureTime", 0) - exposure * 1e6) < 0.1 * exposure * 1e6:
                break
        height, row_bytes = array.shape
        pixels = array.view("<u2").reshape(height, -1)
        width = pixels.shape[1]
        return RawFrame(pixels.ravel().tolist(), width, height, 4096, 65535, order, exposure)
    capture.model = model  # type: ignore[attr-defined]
    return capture


class CameraMeter:
    """Takes a reading every CYCLE_SECONDS on its own thread and puts it when worth it (module
    rules). `capture`: exposure -> RawFrame; `colorimeter`: a reading of the colorimeter or None."""

    def __init__(self, put: Callable[[str, bytes], None], capture: Callable[[float], RawFrame], camera: str, *,
                 colorimeter: Callable[[], tuple[float, float, float] | None] = lambda: None,
                 clock: Callable[[], float] = time.time) -> None:
        self._put, self._capture, self._camera = put, capture, camera
        self._colorimeter, self._clock = colorimeter, clock
        self._last: MeterReading | None = None
        self._last_put = 0.0
        self._sequence = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def sample(self) -> MeterReading:
        taken = self._clock()
        grids = [(exposure, grid_of(self._capture(exposure))) for exposure in EXPOSURES]
        xyz = self._colorimeter()
        self._sequence += 1
        reading = MeterReading(self._camera[:32] or "camera", self._sequence, taken, merged(grids),
                               xyz, None if xyz is None else self._clock())
        if moved(self._last, reading) or taken - self._last_put >= REPEAT_SECONDS:
            self._put(METER_KEY, encode_meter_reading(reading))
            self._last, self._last_put = reading, taken
        return reading

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="host-camera-meter", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.sample()
            except Exception:
                log.exception("host: the camera meter's reading failed")
            self._stop.wait(CYCLE_SECONDS)


def start_camera_meter(put: Callable[[str, bytes], None]) -> CameraMeter | None:
    """A CameraMeter on the first camera, started on its own thread; None (nothing put, ever) when
    the Node has no camera or no camera stack."""
    capture = picamera2_frames()
    if capture is None:
        return None
    meter = CameraMeter(put, capture, getattr(capture, "model", "camera"), colorimeter=spotread_xyz)
    meter.start()
    return meter


__all__ = ["CYCLE_SECONDS", "EXPOSURES", "CameraMeter", "RawFrame", "grid_of", "merged", "moved",
           "picamera2_frames", "spotread_xyz", "start_camera_meter"]
