"""Throwaway bench of the thread "Find the Pi's true 4K limits": what each step of the baked video
program costs or saves on the Pi's GPU. It patches the Player in memory only and leaves nothing.

Made for photo-wall PR 187 at 4aa10d86 or later (`player.fit_pass._Steps` exists). A variant whose
text is not in the checkout prints `does_not_apply` and is skipped, so a moved head cannot be timed
as something it is not.

On the Pi, Player and display software stopped, in the same overlay as look_cost:
    PYTHONPATH=<repo> python3 limits_bench.py --video CLIP [--size 2995x2140] [--frames 90]
        [--only a,b] [--videos 2] [--parity]
Here, on software GL (no times, pictures only):
    PYTHONPATH=<repo>:<repo>/tests python3 limits_bench.py --check

One JSON line per (variant, source, lights). `as_built` is timed again after every two variants, so
each saving is read against a neighbour on a Pi whose heat drifts. Variants:

  what the head already has, undone one at a time (the saving each one gave):
    no_invalidate     the target's old picture is loaded again before each draw
    video_uniform     `video` is a setting again, so both decodes are worked out (+13 run instructions)
    dither_computed   the dither is worked out per pixel, not read from the light map's alpha
    roll_other        the highlight rolloff forced on where the peak is 1 or less (same picture), and
                      forced off where it is above (NOT the same picture: a timing only)
  what the head does not have yet (the saving still open):
    lean_uv           the source point as one transform of the pixel, not two
    lean_place        the curve table's place as one multiply-add
    lean_map          the light map holds the share times the paper's constants, not its square root
    lean_rest         those three together
    shape_map         the light map holds each placed light's shape (up to three), not the lights' sum:
                      a lamp's brightness and colour are then plain numbers, so a room light that
                      changes needs no new map (the design PR 187 is moving to)
    shape_lean        shape_map with lean_uv, lean_place and the paper's constants folded into those numbers
Each variant's line for the video source also has `bake_ms`: one whole bake of the look, finished.
    clear_instead     glClear where the head invalidates (should cost the same)
  the floor (NOT the same picture: a timing of the least a GPU pass of this shape can do):
    floor_none        read the picture, multiply by a 256 x 256 shade map, add a dither read from a table
    floor17           and look the result up in a 3D colour table, 17 a side, bytes
    floor33           the same, 33 a side, bytes
    floor33f          the same, 33 a side, half floats
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
from array import array
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import player.look_bake as B

import player.fit_pass as F
from contracts.frame_lighting import SHEET_WHITENESS
from scripts.render_bench import look_cost as L


class DoesNotApply(Exception):
    """The checkout does not hold the text a variant changes."""


def swap(text: str, old: str, new: str) -> str:
    if old not in text:
        raise DoesNotApply(old.strip()[:70])
    return text.replace(old, new)


KEEP: dict[str, Any] = dict(fragment=F._fragment, baked=F._BAKED_GLSL, map_main=B._MAP_MAIN,
                            uniforms=F.look_uniforms, bind=B.LookBake.bind, axes=F._picture_axes,
                            uv=F.fit_source_uv)
EDITS: list[Callable[[Any, str], str]] = []                 # on a linked program's fragment text
SETTERS: list[Callable[[Any, int, Any, Any], None]] = []    # extra uniforms, after look_uniforms
BINDERS: list[Callable[[Any, Any, Any, int], None]] = []    # extra uniforms, after LookBake.bind
SEEN: dict[Any, Any] = {}                                   # the last draw's axes and window
SWITCH = {"invalidate": "keep"}


def _fragment(steps: Any) -> str:
    text = KEEP["fragment"](steps)
    for edit in EDITS:
        text = edit(steps, text)
    return text


def _uniforms(gl: Any, program: int, operations: Any, lights: Any, **named: Any) -> None:
    KEEP["uniforms"](gl, program, operations, lights, **named)
    for setter in SETTERS:
        setter(gl, program, operations, lights)


def _bind(self: Any, look: Any, request: Any, program: int) -> None:
    KEEP["bind"](self, look, request, program)
    for binder in BINDERS:
        binder(self._gl, look, request, program)


def _axes(size: Any, turn: Any) -> Any:
    SEEN["axes"] = KEEP["axes"](size, turn)
    return SEEN["axes"]


def _uv(u: float, v: float, *rest: Any) -> Any:
    SEEN[(u, v)] = KEEP["uv"](u, v, *rest)
    return SEEN[(u, v)]


def install() -> None:
    F._fragment, F.look_uniforms, B.LookBake.bind = _fragment, _uniforms, _bind
    F._picture_axes, F.fit_source_uv = _axes, _uv


def restore() -> None:
    F._BAKED_GLSL, B._MAP_MAIN = KEEP["baked"], KEEP["map_main"]
    EDITS.clear(), SETTERS.clear(), BINDERS.clear()
    SWITCH["invalidate"] = "keep"


class Gl:
    """The GL, with the head's invalidate dropped or made a clear when a variant asks."""

    def __init__(self, gl: Any) -> None:
        self._gl = gl

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gl, name)

    def glInvalidateFramebuffer(self, *args: Any) -> None:       # noqa: N802 - GL's name
        gl = self._gl
        if SWITCH["invalidate"] == "keep":
            gl.glInvalidateFramebuffer(*args)
        elif SWITCH["invalidate"] == "clear":
            gl.glClearColor(0.0, 0.0, 0.0, 1.0)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)


def _put(gl: Any, program: int, name: str, *values: float) -> None:
    place = gl.glGetUniformLocation(program, name)
    if place >= 0:
        (gl.glUniform1f, gl.glUniform2f)[len(values) - 1](place, *values)


def no_invalidate() -> None:
    SWITCH["invalidate"] = "drop"


def clear_instead() -> None:
    SWITCH["invalidate"] = "clear"


def video_uniform() -> None:
    EDITS.append(lambda steps, text: swap(text, "const int video = 1;\n", "uniform int video;\n")
                 if steps.video else text)

    def setter(gl: Any, program: int, *_: Any) -> None:
        place = gl.glGetUniformLocation(program, "video")
        if place >= 0:
            gl.glUniform1i(place, 1)
    SETTERS.append(setter)


def dither_computed() -> None:
    F._BAKED_GLSL = swap(F._BAKED_GLSL, "dither = light.a;", "dither = dither_step(at);")


def roll_other() -> None:
    EDITS.append(lambda steps, text: swap(text, f"const int roll_on = {int(steps.roll_on)};",
                                          f"const int roll_on = {int(not steps.roll_on)};")
                 if steps.kind != "exact" else text)


def lean_uv() -> None:
    def edit(steps: Any, text: str) -> str:
        if steps.kind == "exact":
            return text
        text = swap(text, "texture(media, mix(window.xy, window.zw, picture))",
                    "texture(media, uv_origin+gl_FragCoord.x*uv_per_x+gl_FragCoord.y*uv_per_y)")
        return swap(text, "uniform vec4 window;",
                    "uniform vec4 window;\nuniform vec2 uv_origin;\nuniform vec2 uv_per_x;\nuniform vec2 uv_per_y;")

    def setter(gl: Any, program: int, *_: Any) -> None:
        origin, per_x, per_y = SEEN["axes"]
        (left, top), (right, bottom) = SEEN[(0, 0)], SEEN[(1, 1)]
        wide, high = right - left, bottom - top
        _put(gl, program, "uv_origin", left + wide * origin[0], top + high * origin[1])
        _put(gl, program, "uv_per_x", wide * per_x[0], high * per_x[1])
        _put(gl, program, "uv_per_y", wide * per_y[0], high * per_y[1])
    EDITS.append(edit)
    SETTERS.append(setter)


def lean_place() -> None:
    F._BAKED_GLSL = swap(swap(F._BAKED_GLSL, "vec3 place = (root*(curve_size-1.0)+0.5)/curve_size;",
                              "vec3 place = root*curve_fold.x+curve_fold.y;"),
                         "uniform float curve_size;", "uniform float curve_size;\nuniform vec2 curve_fold;")
    BINDERS.append(lambda gl, look, request, program: _put(
        gl, program, "curve_fold", (look.curve_entries - 1) / look.curve_entries, 0.5 / look.curve_entries))


def lean_map() -> None:
    # The map: share*(1-paper_black)*panel_gain, not the share's root. The frame then needs
    # (paper_k+photo)*map-black_gain, where the head works (paper_black+(1-paper_black)*photo)*share,
    # less panel_black, times panel_gain.
    B._MAP_MAIN = swap(B._MAP_MAIN, "sqrt(light_share(picture_point()))",
                       "light_share(picture_point())*((1.0-paper_black)*panel_gain)")
    F._BAKED_GLSL = swap(F._BAKED_GLSL, "share = light.rgb*light.rgb;", "share = light.rgb;")
    _paper_in_share()


def _paper_black(lights: Any) -> float:
    return 10 ** -lights.paper.ink_density if lights is not None else 0.0


def _paper_in_share() -> None:
    """The frame's side of a share that already holds (1-paper_black)*panel_gain."""
    baked = swap(F._BAKED_GLSL, "balanced(printed(linear, share))",
                 "balanced(light_even == 0 ? highlight_rolled(max((paper_k+(lut_on == 1 ? lut_applied(linear)"
                 " : linear))*share-black_gain, 0.0)) : printed(linear, share))")
    F._BAKED_GLSL = swap(baked, "uniform vec3 even_share;",
                         "uniform vec3 even_share;\nuniform float paper_k;\nuniform float black_gain;")

    def setter(gl: Any, program: int, operations: Any, lights: Any) -> None:
        paper_black = _paper_black(lights)
        black = operations.light.black
        _put(gl, program, "paper_k", paper_black / (1 - paper_black))
        _put(gl, program, "black_gain", black / (1 - black))
    SETTERS.append(setter)


_SHAPE_MAIN = """
void main() {
    vec2 m = picture_point()*mat_size;
    vec3 shapes = vec3(0.0);
    int slot = 0;
    for (int j = 0; j < FRAME_LIGHTS_MAX; j++) {
        if (j >= light_count) break;
        if (light_kind[j] == LIGHT_WASH) continue;
        float shape = light_kind[j] == LIGHT_CLOSE ? close_shape(j, m) : 1.0;
        float value = shape > 0.0 ? shape*reached(j, m) : 0.0;
        if (slot == 0) shapes.r = value; else if (slot == 1) shapes.g = value; else shapes.b = value;
        slot++;
    }
    color = vec4(shapes, dither_step(ivec2(gl_FragCoord.xy)));
}
"""


def shape_map(folded: bool = False) -> None:
    # The map: the share of each placed light that reaches the pixel (irradiance's own shape*reached),
    # one light a channel. The frame adds them up with each light's colour, and the washes' sum.
    swap(B._MAP_MAIN, "sqrt(light_share(picture_point()))", "")
    swap(B._MAP_MAIN, "dither_step(ivec2(gl_FragCoord.xy))", "")
    B._MAP_MAIN = _SHAPE_MAIN
    baked = swap(F._BAKED_GLSL, "share = light.rgb*light.rgb;",
                 "share = shape_base+light.r*shape_rgb[0]+light.g*shape_rgb[1]+light.b*shape_rgb[2];")
    F._BAKED_GLSL = swap(baked, "uniform vec3 even_share;",
                         "uniform vec3 even_share;\nuniform vec3 shape_base;\nuniform vec3 shape_rgb[3];")

    def setter(gl: Any, program: int, operations: Any, lights: Any) -> None:
        if lights is None:
            return
        scale = lights.paper.whiteness / (SHEET_WHITENESS * operations.light.matched_lux)
        if folded:
            scale *= (1 - _paper_black(lights)) / (1 - operations.light.black)
        base, placed = [0.0, 0.0, 0.0], []
        for light in lights.lights:
            if light.kind == "wash":
                base = [have + scale * more for have, more in zip(base, light.rgb, strict=True)]
            else:
                placed.append([scale * value for value in light.rgb])
        if len(placed) > 3:
            raise DoesNotApply("more than three placed lights")
        placed += [[0.0, 0.0, 0.0]] * (3 - len(placed))
        if (place := gl.glGetUniformLocation(program, "shape_base")) >= 0:
            gl.glUniform3f(place, *base)
        if (place := gl.glGetUniformLocation(program, "shape_rgb")) >= 0:
            gl.glUniform3fv(place, 3, [value for rgb in placed for value in rgb])
    SETTERS.append(setter)


def shape_lean() -> None:
    shape_map(folded=True), _paper_in_share(), lean_uv(), lean_place()


def lean_rest() -> None:
    lean_uv(), lean_place(), lean_map()


# The floor: the least a GPU pass of this shape can do. Read the picture, multiply by one small smooth
# shade map, look the result up in one small 3D colour table, add a dither read from a 4 x 4 table.
# Nothing of the head's look is left in the frame's program, so this is NOT the same picture: a timing.
FLOOR_UNITS = {"floor_shade": 5, "floor_table": 6, "floor_dither": 7}   # past the Player's own 0 to 3
_FLOOR: dict[Any, int] = {}        # the floor's textures, made once (one GL context a process)
_FLOOR_MAIN = """
uniform sampler2D floor_shade;
uniform highp sampler3D floor_table;
uniform sampler2D floor_dither;
uniform vec2 floor_fold;
void main() {
    vec2 picture = picture_point();
    vec3 shaded = texture(media, mix(window.xy, window.zw, picture)).rgb*texture(floor_shade, picture).rgb;
    vec3 stored = FLOOR_TABLE;
    color = vec4(stored+texelFetch(floor_dither, ivec2(gl_FragCoord.xy) & 3, 0).r, 1.0);
}
"""
_BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


def _floor_texture(gl: Any, name: str, key: Any, target: int, sampling: int, upload: Callable[[], None]) -> int:
    """The floor's texture `key`, made on its own unit so no other unit's binding is touched."""
    gl.glActiveTexture(gl.GL_TEXTURE0 + FLOOR_UNITS[name])
    if key not in _FLOOR:
        _FLOOR[key] = int(gl.glGenTextures(1))
        gl.glBindTexture(target, _FLOOR[key])
        for parameter in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
            gl.glTexParameteri(target, parameter, sampling)
        for parameter in (gl.GL_TEXTURE_WRAP_S, gl.GL_TEXTURE_WRAP_T, gl.GL_TEXTURE_WRAP_R):
            gl.glTexParameteri(target, parameter, gl.GL_CLAMP_TO_EDGE)
        upload()
    gl.glBindTexture(target, _FLOOR[key])
    return _FLOOR[key]


def floor(cells: int = 33, floats: bool = False) -> None:
    """`cells` a side of the colour table (0: no table at all), stored as half floats or as bytes."""
    def edit(steps: Any, text: str) -> str:
        if steps.kind == "exact" or not steps.video:
            return text
        head, found, _ = text.rpartition("void main() {")
        if not found or "vec2 picture_point()" not in head or "uniform vec4 window;" not in head:
            raise DoesNotApply("the frame program's main, picture_point or window")
        table = "texture(floor_table, shaded*floor_fold.x+floor_fold.y).rgb" if cells else "shaded"
        return head + _FLOOR_MAIN.replace("FLOOR_TABLE", table)

    def binder(gl: Any, look: Any, request: Any, program: int) -> None:
        def shade() -> None:        # 256 x 256, smooth: brightest in the middle, a little warm
            data = array("f")
            for y in range(256):
                for x in range(256):
                    lit = 0.7 + 0.3 * math.sin(math.pi * x / 255) * math.sin(math.pi * y / 255)
                    data.extend((lit, lit * 0.97, lit * 0.9, 1.0))
            gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA16F, 256, 256, 0, gl.GL_RGBA, gl.GL_FLOAT, data.tobytes())

        def table() -> None:        # a mild tone curve per channel, red along x, green along y, blue along z
            curve = [(step / (cells - 1)) ** 1.1 for step in range(cells)]
            cellsof = [(curve[r], curve[g], curve[b], 1.0) for b in range(cells) for g in range(cells) for r in range(cells)]
            if floats:
                data, stored, kind = array("f", (v for cell in cellsof for v in cell)).tobytes(), gl.GL_RGBA16F, gl.GL_FLOAT
            else:
                data = bytes(round(v * 255) for cell in cellsof for v in cell)
                stored, kind = gl.GL_RGBA8, gl.GL_UNSIGNED_BYTE
            gl.glTexImage3D(gl.GL_TEXTURE_3D, 0, stored, cells, cells, cells, 0, gl.GL_RGBA, kind, data)

        def dither() -> None:       # the 4 x 4 ranks as a step of one level of 256, around zero
            data = array("f", (((rank + 0.5) / 16 - 0.5) / 255 for rank in _BAYER)).tobytes()
            gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_R16F, 4, 4, 0, gl.GL_RED, gl.GL_FLOAT, data)

        _floor_texture(gl, "floor_shade", "shade", gl.GL_TEXTURE_2D, gl.GL_LINEAR, shade)
        if cells:
            _floor_texture(gl, "floor_table", (cells, floats), gl.GL_TEXTURE_3D, gl.GL_LINEAR, table)
            _put(gl, program, "floor_fold", (cells - 1) / cells, 0.5 / cells)
        _floor_texture(gl, "floor_dither", "dither", gl.GL_TEXTURE_2D, gl.GL_NEAREST, dither)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        for name, unit in FLOOR_UNITS.items():
            if (place := gl.glGetUniformLocation(program, name)) >= 0:
                gl.glUniform1i(place, unit)
    EDITS.append(edit)
    BINDERS.append(binder)


FLOORS: dict[str, Callable[[], None]] = {
    "floor_none": lambda: floor(0), "floor17": lambda: floor(17), "floor33": floor,
    "floor33f": lambda: floor(33, floats=True)}
VARIANTS: dict[str, Callable[[], None]] = {
    "no_invalidate": no_invalidate, "video_uniform": video_uniform, "dither_computed": dither_computed,
    "roll_other": roll_other, "lean_uv": lean_uv, "lean_place": lean_place, "lean_map": lean_map,
    "lean_rest": lean_rest, "shape_map": shape_map, "shape_lean": shape_lean, "clear_instead": clear_instead,
    **FLOORS}
OTHER_PICTURE = {("roll_other", True)}     # (variant, the case's peak is above 1): a timing, not the same picture


def order(only: list[str] | None) -> list[str]:
    """as_built first, and again after every two variants."""
    names = [name for name in VARIANTS if only is None or name in only]
    out = ["as_built"]
    for index, name in enumerate(names):
        out.append(name)
        if index % 2 == 1 or index == len(names) - 1:
            out.append("as_built")
    return out


def fitter_for(name: str, gl: Any) -> Any:
    """A FitPass with `name`'s changes; DoesNotApply when the checkout lacks their text."""
    restore()
    if name != "as_built":
        VARIANTS[name]()
    return F.FitPass(Gl(gl))


def clock_mhz() -> float | None:
    try:
        text = subprocess.run(["vcgencmd", "measure_clock", "v3d"], capture_output=True, text=True, timeout=2).stdout
        return round(int(text.strip().split("=")[1]) / 1e6, 1)
    except Exception:       # noqa: BLE001 - no vcgencmd here
        return None


def noise(gpu: Any) -> Any:
    size = (1920, 1080)
    texture = gpu.texture(size)
    gpu.upload(texture, size, size[0] * 4, os.urandom(size[0] * size[1] * 4), (0, size[1]))
    return F.FitSource(texture, False, size, "bt709", False)


def pixels(gl: Any, target: Any) -> bytes:
    import ctypes
    width, height = target.size
    gl.glFinish()
    gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, target.framebuffer)
    data = (ctypes.c_ubyte * (width * height * 4))()
    gl.glPixelStorei(gl.GL_PACK_ALIGNMENT, 4)
    gl.glReadPixels(0, 0, width, height, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)
    return bytes(data)


def drawn(gl: Any, fitter: Any, case: Any, source: Any, target: Any) -> bytes:
    """One baked frame of `case` from `source`, as its bytes; RuntimeError when the look did not bake."""
    fit = L.request(case, source)
    look = B.BakedLook()
    try:
        fitter.bake(look, fit)
        if look.refused or not look.curve_entries:
            raise RuntimeError("look_not_baked")
        fitter.draw(fit, target, look)
        if gl.glGetError() != gl.GL_NO_ERROR:
            raise RuntimeError("gl_error")
        return pixels(gl, target)
    finally:
        fitter.forget(look)


def bake_ms(gl: Any, fitter: Any, case: Any, source: Any) -> float:
    """One whole bake of `case`'s look, finished, in ms (the second of two: the first also links)."""
    import time
    fit = L.request(case, source)
    spent = 0.0
    for _ in range(2):
        look = B.BakedLook()
        try:
            gl.glFinish()
            began = time.perf_counter()
            fitter.bake(look, fit)
            gl.glFinish()
            spent = time.perf_counter() - began
            if look.refused or not look.curve_entries:
                raise RuntimeError("look_not_baked")
        finally:
            fitter.forget(look)
    return round(spent * 1000, 2)


def difference(a: bytes, b: bytes) -> dict[str, Any]:
    """How far two pictures are apart, in levels of 256 (alpha left out)."""
    try:
        import numpy
        x = numpy.frombuffer(a, numpy.uint8).reshape(-1, 4)[:, :3].astype(numpy.int16)
        y = numpy.frombuffer(b, numpy.uint8).reshape(-1, 4)[:, :3].astype(numpy.int16)
        apart = numpy.abs(x - y)
        return {"max_levels": int(apart.max()), "share_over_1": round(float((apart.max(axis=1) > 1).mean()), 6),
                "share_differing": round(float((apart.max(axis=1) > 0).mean()), 4), "pixels": len(x)}
    except ImportError:
        step = max(1, len(a) // 4 // 200_000) * 4
        apart = [abs(a[i + c] - b[i + c]) for i in range(0, len(a), step) for c in range(3)]
        return {"max_levels": max(apart), "sampled_pixels": len(apart) // 3}


def peak(case: Any, source: Any) -> float:
    return round(L.request(case, source).lights.peak, 3)


def time_all(args: argparse.Namespace) -> int:
    from appliance.host.host_linux import LinuxHostSampler
    if args.dry:
        gpu: Any = _SoftGpu()
        video, close = L._plain(gpu), lambda: None
    else:
        from player.gpu import Gpu
        gpu = Gpu()
        video, close = L._decoded(gpu, args.video)
    host = LinuxHostSampler()
    try:
        gl = gpu.gl
        sources = {"video": video, "plain": L._plain(gpu), "noise": noise(gpu)}
        if args.sources:
            sources = {name: sources[name] for name in args.sources.split(",")}
        targets = [gpu.target(args.size, opaque=True) for _ in range(3)]
        spare = gpu.target(args.size, opaque=True) if args.parity else None
        print(json.dumps({"gpu": gpu.renderer, "size": list(args.size), "video": list(video.size),
                          "clock_mhz": clock_mhz(), **L._heat(host)}), flush=True)
        reference: dict[tuple[str, int], bytes] = {}
        for name in order(args.only.split(",") if args.only else None):
            try:
                fitter = fitter_for(name, gl)
            except DoesNotApply as missing:
                print(json.dumps({"variant": name, "does_not_apply": str(missing)}), flush=True)
                continue
            try:
                for source_name, source in sources.items():
                    for lights in (2, 3):
                        case = L.Case(args.size, lights, True, True, args.videos)
                        line: dict[str, Any] = {"variant": name, "source": source_name, "lights": lights,
                                                "videos": args.videos, "peak": peak(case, source)}
                        try:
                            if spare is not None and source_name == "video":
                                shown = drawn(gl, fitter, case, source, spare)
                                if name == "as_built":
                                    reference[source_name, lights] = shown
                                elif (source_name, lights) in reference:
                                    line["against_as_built"] = difference(reference[source_name, lights], shown)
                            if source_name == "video":
                                line["bake_ms"] = bake_ms(gl, fitter, case, source)
                            times = sorted(L.measure(case, source, fitter, gl, targets, args.frames))
                            line.update(median_ms=round(statistics.median(times) * 1000, 2),
                                        p10_ms=round(times[len(times) // 10] * 1000, 2),
                                        p90_ms=round(times[len(times) * 9 // 10] * 1000, 2),
                                        clock_mhz=clock_mhz(), **L._heat(host))
                        except DoesNotApply as missing:
                            line["does_not_apply"] = str(missing)
                        except Exception as error:      # noqa: BLE001 - one line per failure, then go on
                            line["error"] = repr(error)[:300]
                        print(json.dumps(line), flush=True)
            finally:
                fitter.close()
    finally:
        restore()
        close()
        gpu.close()
    return 0


@dataclass
class _Target:
    framebuffer: int
    size: tuple[int, int]


class _SoftGpu:
    """player/gpu.py's device on software GL, for `--dry`: the timing loop without a Pi."""
    renderer = "software GL (dry run: the times mean nothing)"

    def __init__(self) -> None:
        import harness_device
        self._device, self.gl = harness_device, harness_device.context()

    def texture(self, size: tuple[int, int]) -> int:
        gl = self.gl
        texture = int(gl.glGenTextures(1))
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        for parameter in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
            gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, gl.GL_LINEAR)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA8, *size, 0, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, None)
        return texture

    def upload(self, texture: int, size: tuple[int, int], stride: int, data: bytes, rows: tuple[int, int]) -> None:
        gl = self.gl
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glTexSubImage2D(gl.GL_TEXTURE_2D, 0, 0, rows[0], size[0], rows[1], gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)

    def target(self, size: tuple[int, int], *, opaque: bool) -> _Target:
        return _Target(self._device.texture_framebuffer(self.gl, size)[1], size)

    def close(self) -> None:
        pass


def check(args: argparse.Namespace) -> int:
    """Software GL: each variant's picture against as-built's, for a plain and a noise picture."""
    import harness_device
    gl = harness_device.context()
    size = (640, 456)

    def source(data: bytes) -> Any:
        texture = int(gl.glGenTextures(1))
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        for parameter in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
            gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, gl.GL_LINEAR)
        for parameter in (gl.GL_TEXTURE_WRAP_S, gl.GL_TEXTURE_WRAP_T):
            gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, gl.GL_CLAMP_TO_EDGE)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA8, 320, 180, 0, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)
        return F.FitSource(texture, False, (320, 180), "bt709", False)

    ramp = b"".join(bytes((x * 255 // 319, y * 255 // 179, (x + y) % 256, 255)) for y in range(180) for x in range(320))
    sources = {"ramp": source(ramp), "noise": source(os.urandom(320 * 180 * 4))}
    target = _Target(harness_device.texture_framebuffer(gl, size)[1], size)
    failed = 0
    reference: dict[tuple[str, int], bytes] = {}
    for name in ["as_built", *VARIANTS]:
        try:
            fitter = fitter_for(name, gl)
        except DoesNotApply as missing:
            print(json.dumps({"variant": name, "does_not_apply": str(missing)}), flush=True)
            failed += 1
            continue
        for source_name, picture in sources.items():
            for lights in (1, 2, 3, 4):
                case = L.Case(size, lights, True, True, 1)
                line: dict[str, Any] = {"variant": name, "source": source_name, "lights": lights,
                                        "peak": peak(case, picture)}
                try:
                    shown = drawn(gl, fitter, case, picture, target)
                    if name == "as_built":
                        reference[source_name, lights] = shown
                        line["drawn"] = len(set(shown[0::4])) > 4       # not one flat colour
                    else:
                        line["against_as_built"] = apart = difference(reference[source_name, lights], shown)
                        other = (name, line["peak"] > 1) in OTHER_PICTURE or name in FLOORS
                        line["drawn"] = len(set(shown[0::4])) > 4
                        line["verdict"] = "other picture, by design" if other else (
                            "same" if apart["max_levels"] <= 1 else "DIFFERS")
                        failed += line["verdict"] == "DIFFERS"
                except Exception as error:      # noqa: BLE001
                    line["error"] = repr(error)[:300]
                    failed += 1
                print(json.dumps(line), flush=True)
        fitter.close()
    restore()
    print(json.dumps({"check": "failed" if failed else "passed", "failures": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--video", type=Path)
    parser.add_argument("--size", type=L._size, default=(2995, 2140))
    parser.add_argument("--frames", type=int, default=90)
    parser.add_argument("--videos", type=int, default=1, help="videos finished per frame time")
    parser.add_argument("--only", help="variants to run, comma separated")
    parser.add_argument("--sources", help="of video,plain,noise; all three when left out")
    parser.add_argument("--parity", action="store_true", help="also compare each variant's video picture with as-built's")
    parser.add_argument("--check", action="store_true", help="software GL: pictures only, no times")
    parser.add_argument("--dry", action="store_true", help="software GL: the timing loop itself, to prove it runs")
    arguments = parser.parse_args()
    if not hasattr(F, "_Steps"):
        sys.exit("this bench needs PR 187 at 4aa10d86 or later (player.fit_pass._Steps)")
    install()
    if arguments.check:
        sys.exit(check(arguments))
    if arguments.video is None and not arguments.dry:
        parser.error("--video is needed on the Pi")
    sys.exit(time_all(arguments))
