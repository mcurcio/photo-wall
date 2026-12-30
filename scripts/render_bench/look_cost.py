"""`python -m scripts.render_bench.look_cost [--video V.mp4] [--size 2995x2140] [--soak 300]`: what
finishing one video frame costs the Pi's GPU (decision 0047), for one to four lights, the exact look
and the baked one, one video and two. Prints one JSON line per case.

Needs only the GPU: no screen, no Weston. Stop the Player first, so nothing else draws. Each frame
is drawn as the Player draws it (player/fit_pass.py into player/gpu.py's targets) and waited for
(glFinish), so a time is the whole of a frame's GPU work with nothing beside it. With `--video` the
source is that clip's first decoded frame, through the decoder's own layout, whose conversion is
part of the cost; without it, a plain 1920 x 1080 picture, which leaves that out. The temperature
is printed with each case: a hot Pi slows down.

`--soak SECONDS` measures heat instead: a video's 30 frames a second, no faster, for that long with
the exact look, then the baked one, then the exact one again, at 1080p and at `--size`. Each part's
line gives the GPU's busy share, the temperature at its start and end, and whether the firmware
slowed the Pi down. The third part shows what the first owed to a Pi that was still warming up. The
decoder and Weston are not running, so the temperatures compare the looks, not the wall.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Final

from appliance.host.host_linux import LinuxHostSampler
from contracts.display_correction import (
    IDENTITY_CORRECTION,
    TONE_KNOTS,
    TONE_MAX,
    DisplayCorrection,
)
from contracts.frame_lighting import (
    AT_FULL,
    CloseLight,
    FarLight,
    FrameLight,
    FrameLighting,
    Paper,
    WashLight,
)
from contracts.node_frame import PictureOperations
from contracts.node_picture import DisplayLight
from contracts.photo_crop import CENTRED
from contracts.room_light import FixedEntry, KelvinColour, RoomLightsDocument
from player.geometry import picture_lights
from scripts.render_bench.gpu_load import gpu_busy

MM_PER_PIXEL: Final = 0.25          # a 43" 4K Display's
FRAME_SECONDS: Final = 1 / 30
VIDEO_WAIT: Final = 10.0

_LIGHTS: Final[tuple[FrameLight, ...]] = (
    WashLight(light="room", lux=60, reference=AT_FULL),
    FarLight(light="room", lux=80, reference=AT_FULL, from_degrees=290, steep_degrees=30, softness_degrees=20),
    CloseLight(light="room", lux=300, reference=AT_FULL, across_mm=0, up_mm=600, out_mm=600,
               inner_beam_degrees=30, outer_beam_degrees=60),
    FarLight(light="room", lux=50, reference=AT_FULL, from_degrees=60, steep_degrees=35, softness_degrees=5))
_ROOM: Final = RoomLightsDocument(change=1, lights={"room": FixedEntry(colour=KelvinColour(kelvin=3000))})
_CORRECTION: Final = DisplayCorrection(
    tone=(tuple(round(TONE_MAX * (k / (TONE_KNOTS - 1)) ** 1.05) for k in range(TONE_KNOTS)),) * 3,
    matrix=(0.96, 0.03, 0.01, 0.02, 0.96, 0.02, 0.01, 0.03, 0.96))


@dataclass(frozen=True)
class Case:
    """One thing measured: the finish `size`, how many `lights`, a `corrected` Display or not, the
    look `baked` or exact, how many `videos` are finished per frame time, and whether the
    room's light is `changing` with every frame (a fading lamp: each reads the bake it has), or a
    light is `moved` with every frame (a person dragging it: each draws the map it needs)."""
    size: tuple[int, int]
    lights: int
    corrected: bool
    baked: bool
    videos: int
    changing: bool = False
    moved: bool = False


def cases(size: tuple[int, int]) -> Iterator[Case]:
    """What a run measures, at 1080p and at `size`. Pure."""
    for finished in ((1920, 1080), size):
        for lights in (1, 2, 3, 4):
            for baked in (False, True):
                yield Case(finished, lights, True, baked, 1)
        yield Case(finished, 1, False, False, 1)        # as October's bench measured it: no correction
        yield Case(finished, 3, True, True, 2)
        yield Case(finished, 3, True, True, 1, changing=True)
        yield Case(finished, 3, True, True, 1, moved=True)


def request(case: Case, source: Any, moved_mm: int = 0) -> Any:
    """The fit pass's request for `case` (player/fit_pass.py `FitRequest`), its close light `moved_mm`."""
    from player.fit_pass import FitRequest
    operations = PictureOperations("bench", 1, (1.0, 0.97, 0.94), 1.05, 1.02, DisplayLight(250, 0.0005),
                                   correction=_CORRECTION if case.corrected else IDENTITY_CORRECTION)
    lighting = FrameLighting(mat_depth_mm=5, paper=Paper(whiteness=0.9, ink_density=1.8), lights=tuple(
        light.model_copy(update={"across_mm": light.across_mm + moved_mm}) if isinstance(light, CloseLight) else light
        for light in _LIGHTS[:case.lights]))
    width, height = case.size
    lights = picture_lights(lighting, _ROOM, (width * MM_PER_PIXEL, height * MM_PER_PIXEL), operations.light)
    return FitRequest(source, CENTRED, width / height, case.size, 0, operations, lights, None)


def measure(case: Case, source: Any, fitter: Any, gl: Any, targets: list[Any], frames: int) -> list[float]:
    """The seconds each of `frames` frame times took to finish on the GPU, `case.videos` draws each."""
    from player.look_bake import BakedLook
    fit, moves = request(case, source), [request(case, source, at) for at in range(8)] if case.moved else []

    def dimmed(share: float) -> Any:
        return replace(fit, lights=replace(fit.lights, lights=tuple(
            replace(light, rgb=tuple(value * share for value in light.rgb)) for light in fit.lights.lights)))
    looks = [BakedLook() if case.baked else None for _ in range(case.videos)]
    try:
        for look in looks:
            if look is not None:
                fitter.bake(look, fit)
                if look.refused or not look.curve_entries:
                    raise RuntimeError("look_not_baked")
        times = []
        for frame in range(frames + 5):
            now = fit
            if case.changing:
                now = dimmed(1 - frame % 50 / 100)
            elif case.moved:
                now = moves[frame % len(moves)]
            began = time.perf_counter()
            for index, look in enumerate(looks):
                fitter.draw(now, targets[(frame + index) % len(targets)], look)
            gl.glFinish()
            times.append(time.perf_counter() - began)
        return times[5:]                        # the first few link and allocate
    finally:
        for look in looks:
            if look is not None:
                fitter.forget(look)


def named(case: Case) -> dict[str, Any]:
    """What a line says of its case. Pure."""
    return {**asdict(case), "size": list(case.size)}


def report(case: Case, times: list[float]) -> dict[str, Any]:
    """One case's line: milliseconds, and whether it keeps 30 frames a second. Pure."""
    ordered = sorted(times)
    slowest = ordered[min(len(ordered) - 1, int(len(ordered) * 0.99))]
    return {**named(case), "median_ms": round(statistics.median(times) * 1000, 2), "p99_ms": round(slowest * 1000, 2), "keeps_30": slowest < FRAME_SECONDS}


def soaks(size: tuple[int, int]) -> Iterator[Case]:
    """What a heat run plays, in order: exact, baked, exact, at 1080p and at `size`. Pure."""
    for finished in ((1920, 1080), size):
        for baked in (False, True, False):
            yield Case(finished, 3, True, baked, 1)


def soak(case: Case, source: Any, fitter: Any, gl: Any, targets: list[Any], seconds: float,
         busy: Callable[[], float], host: LinuxHostSampler) -> dict[str, Any]:
    """Play `case` for `seconds` at a video's pace: the GPU's load and the Pi's heat. A frame that
    is late starts at once and counts as `late`."""
    from player.look_bake import BakedLook
    fit = request(case, source)
    look = BakedLook() if case.baked else None
    if look is not None:
        fitter.bake(look, fit)
    try:
        before = _heat(host)
        busy()
        slowed = late = frame = 0
        began = time.perf_counter()
        while (due := began + frame * FRAME_SECONDS) < began + seconds:
            wait = due - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            fitter.draw(fit, targets[frame % len(targets)], look)
            gl.glFinish()
            late += time.perf_counter() > due + FRAME_SECONDS
            frame += 1
            if frame % 30 == 0:
                slowed += _heat(host)["throttled"] is True
        return {"soak_seconds": seconds, "gpu_busy": round(busy(), 3), "late_frames": late, "frames": frame,
                "celsius_before": before["celsius"], "celsius_after": _heat(host)["celsius"],
                "seconds_throttled": None if before["throttled"] is None else slowed}
    finally:
        if look is not None:
            fitter.forget(look)


def _heat(host: LinuxHostSampler) -> dict[str, Any]:
    """The Pi's temperature and whether it is slowed down for heat now; None for what it does not
    say (appliance/host/host_linux.py reads both)."""
    readings = {name: value for name, value, *_ in (*host.throttling(), *host.sample())}
    flags = [readings[name] for name in ("throttled_now", "soft_temperature_limit_now") if name in readings]
    return {"celsius": readings.get("soc_temperature"), "throttled": any(flags) if flags else None}


def _plain(gpu: Any) -> Any:
    from player.fit_pass import FitSource
    size = (1920, 1080)
    texture = gpu.texture(size)
    row = b"".join(bytes((x & 255, (x >> 3) & 255, 128, 255)) for x in range(size[0]))
    gpu.upload(texture, size, len(row), row * size[1], (0, size[1]))
    return FitSource(texture, False, size, "bt709", False)


def _decoded(gpu: Any, path: Path) -> tuple[Any, Callable[[], None]]:
    """The clip's first decoded frame as the Player samples it, and what lets it go."""
    from player.decode import VideoFrames
    from player.fit_pass import FitSource
    video = VideoFrames(path.resolve(), lambda: None)
    until = time.monotonic() + VIDEO_WAIT
    while (frame := video.latest()) is None:
        if time.monotonic() > until:
            video.close()
            raise RuntimeError("no_video_frame")
        time.sleep(0.01)

    def close() -> None:
        video.done(frame)
        gpu.forget_frames(video.buffers())
        video.close()

    return FitSource(gpu.import_frame(frame), True, frame.size, "bt709", False), close


def _size(text: str) -> tuple[int, int]:
    width, _, height = text.partition("x")
    return int(width), int(height)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--video", type=Path, help="an HEVC clip the Pi decodes (1080p or 4K)")
    parser.add_argument("--size", type=_size, default=(2995, 2140), help="the large finish size, WIDTHxHEIGHT")
    parser.add_argument("--frames", type=int, default=120, help="frame times per case")
    parser.add_argument("--soak", type=float, metavar="SECONDS", help="measure heat: SECONDS for each part")
    args = parser.parse_args(argv)
    from player.fit_pass import FitPass
    from player.gpu import Gpu
    gpu = Gpu()
    close: Callable[[], None] = lambda: None        # noqa: E731
    try:
        fitter = FitPass(gpu.gl)
        source, close = (_plain(gpu), close) if args.video is None else _decoded(gpu, args.video)
        print(json.dumps({"gpu": gpu.renderer, "source": list(source.size), "decoded": source.external}), flush=True)
        host = LinuxHostSampler()
        busy = gpu_busy() if args.soak else None
        size, targets = None, []
        for case in soaks(args.size) if args.soak else cases(args.size):
            if case.size != size:
                for target in targets:
                    gpu.free(target)
                size, targets = case.size, [gpu.target(case.size, opaque=True) for _ in range(3)]
            if busy is not None:
                line = {**named(case), **soak(case, source, fitter, gpu.gl, targets, args.soak, busy, host)}
            else:
                times = measure(case, source, fitter, gpu.gl, targets, args.frames)
                line = {**report(case, times), **_heat(host)}
            print(json.dumps(line), flush=True)
        fitter.close()
    finally:
        close()
        gpu.close()
    return 0


__all__ = ["Case", "cases", "main", "measure", "named", "report", "request", "soak", "soaks"]


if __name__ == "__main__":
    sys.exit(main())
