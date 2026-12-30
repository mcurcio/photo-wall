"""Throwaway: times the proposed simple look beside the baked look and the exact one. It patches
nothing and leaves nothing. A frame reads the picture, multiplies it by one small light map, looks
the result up in one small colour table and dithers. Works on PR 187 at 4aa10d86 and later.

On the Pi, Player and display software stopped, in the same overlay as look_cost:
    PYTHONPATH=<repo> python3 simple_look.py --video CLIP [--size 2995x2140] [--frames 90]
Here, on software GL (pictures only):
    PYTHONPATH=<repo>:<repo>/tests python3 simple_look.py --check
One JSON line per case: 1080p and --size, three lights, one video and two; `baked` is the checkout's
own look before and after `simple`."""
from __future__ import annotations

import argparse
import json
import statistics
import struct
import sys
from pathlib import Path
from typing import Any

import player.fit_pass as F
from player.geometry import (
    BAYER_4,
    display_steps,
    fit_source_uv,
    highlight_rolled,
    irradiance,
    paper_signal,
)
from scripts.render_bench import look_cost as L

SHADE, GRID, POWER = 128, 17, 0.42

FRAGMENT = """#version 300 es
EXTENSION
precision highp float;
precision highp sampler3D;
out vec4 color;
uniform SAMPLER media;
uniform sampler2D light_map;
uniform sampler3D colour_table;
uniform sampler2D dither_table;
uniform vec2 source_origin, source_per_x, source_per_y, place_origin, place_per_x, place_per_y;
uniform float paper_start, paper_scale;
void main() {
    vec3 picture = texture(media, source_origin+gl_FragCoord.x*source_per_x+gl_FragCoord.y*source_per_y).rgb;
    vec3 light = texture(light_map, place_origin+gl_FragCoord.x*place_per_x+gl_FragCoord.y*place_per_y).rgb;
    vec3 lit = (picture*paper_scale+paper_start)*light;
    color = vec4(texture(colour_table, lit*GRID_SCALE+GRID_START).rgb
                 +texelFetch(dither_table, ivec2(gl_FragCoord.xy)&3, 0).r, 1.0);
}
"""


def video_linear(value: float) -> float:
    return value / 4.5 if value < 0.081 else ((value + 0.099) / 1.099) ** (1 / 0.45)


def packed(rgb: Any) -> bytes:
    r, g, b = (round(min(1.0, max(0.0, value)) * 1023) for value in rgb)
    return struct.pack("<I", r | g << 10 | b << 20 | 3 << 30)


def light_map(lights: Any) -> tuple[bytes, tuple[float, ...]]:
    """The lights' sum over the picture against its brightest, to POWER, and that brightest."""
    points = [irradiance(lights, (x + .5) / SHADE, (y + .5) / SHADE) for y in range(SHADE) for x in range(SHADE)]
    top = tuple(max(1e-9, max(point[c] for point in points)) for c in range(3))
    return b"".join(packed((value / most) ** POWER for value, most in zip(point, top, strict=True))
                    for point in points), top


def colour_table(fit: Any, top: tuple[float, ...], start: float) -> bytes:
    """Paper under the brightest light, the roll-off and the Display's steps, for each lit colour."""
    paper, ink = fit.lights.paper, 10 ** -fit.lights.paper.ink_density
    levels = []
    for k in range(GRID):
        t = k / (GRID - 1)
        share = ink + (1 - ink) * video_linear((t - start) / (1 - start)) if t >= start else ink * (t / start) ** (1 / POWER)
        levels.append(paper.whiteness * share)
    return b"".join(packed(display_steps(highlight_rolled(paper_signal((r, g, b), top, fit.operations.light), fit.lights.peak),
                                         fit.operations)) for b in levels for g in levels for r in levels)


class Simple:
    """Draws like player/fit_pass.py `FitPass` for look_cost's `measure` (bake, draw, forget, close)."""

    def __init__(self, gl: Any) -> None:
        self.gl, self.programs, self.textures = gl, {}, []
        self.link = F.FitPass(gl)
        self.vertex_array = int(gl.glGenVertexArrays(1))
        self.start = 0.0

    def _texture(self, unit: int, kind: int, linear: bool) -> None:
        gl = self.gl
        texture = int(gl.glGenTextures(1))
        self.textures.append((unit, kind, texture))
        gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
        gl.glBindTexture(kind, texture)
        for name in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
            gl.glTexParameteri(kind, name, gl.GL_LINEAR if linear else gl.GL_NEAREST)
        for name in (gl.GL_TEXTURE_WRAP_S, gl.GL_TEXTURE_WRAP_T, gl.GL_TEXTURE_WRAP_R):
            gl.glTexParameteri(kind, name, gl.GL_CLAMP_TO_EDGE)

    def bake(self, look: Any, fit: Any) -> None:
        gl = self.gl
        if hasattr(look, "curve_entries"):
            look.curve_entries = 1          # what look_cost asks: the look is ready
        if self.textures:
            return
        self.start = (10 ** -fit.lights.paper.ink_density) ** POWER
        shade, top = light_map(fit.lights)
        table = colour_table(fit, top, self.start)
        ten = gl.GL_UNSIGNED_INT_2_10_10_10_REV
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 4)
        self._texture(1, gl.GL_TEXTURE_2D, True)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGB10_A2, SHADE, SHADE, 0, gl.GL_RGBA, ten, shade)
        self._texture(2, gl.GL_TEXTURE_3D, True)
        gl.glTexImage3D(gl.GL_TEXTURE_3D, 0, gl.GL_RGB10_A2, GRID, GRID, GRID, 0, gl.GL_RGBA, ten, table)
        self._texture(3, gl.GL_TEXTURE_2D, False)
        dither = struct.pack("<16f", *(((rank + .5) / 16 - .5) / 255 for rank in BAYER_4))
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_R32F, 4, 4, 0, gl.GL_RED, gl.GL_FLOAT, dither)
        if gl.glGetError() != gl.GL_NO_ERROR:
            raise RuntimeError("simple_look_textures")

    def _program(self, external: bool) -> int:
        if external not in self.programs:
            self.programs[external] = self.link._link(
                FRAGMENT.replace("EXTENSION", "#extension GL_OES_EGL_image_external_essl3 : require\n"
                                 "precision highp samplerExternalOES;" if external else "")
                .replace("SAMPLER", "samplerExternalOES" if external else "sampler2D")
                .replace("GRID_SCALE", repr((GRID - 1) / GRID)).replace("GRID_START", repr(.5 / GRID)))
        return self.programs[external]

    def draw(self, fit: Any, target: Any, look: Any = None) -> None:
        gl, source, size = self.gl, fit.source, target.size
        origin, per_x, per_y = F._picture_axes(size, fit.turn)
        left, top = fit_source_uv(0, 0, fit.aspect, source.size, fit.crop)
        right, bottom = fit_source_uv(1, 1, fit.aspect, source.size, fit.crop)
        spans = right - left, bottom - top
        program = self._program(source.external)
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, target.framebuffer)
        gl.glInvalidateFramebuffer(gl.GL_FRAMEBUFFER, 1, [gl.GL_COLOR_ATTACHMENT0])
        gl.glViewport(0, 0, *size)
        gl.glDisable(gl.GL_BLEND)
        gl.glBindVertexArray(self.vertex_array)
        gl.glUseProgram(program)
        for unit, kind, texture in self.textures:
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            gl.glBindTexture(kind, texture)
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glBindTexture(F.GL_TEXTURE_EXTERNAL_OES if source.external else gl.GL_TEXTURE_2D, source.texture)
        at = lambda name: gl.glGetUniformLocation(program, name)     # noqa: E731
        for unit, name in enumerate(("media", "light_map", "colour_table", "dither_table")):
            gl.glUniform1i(at(name), unit)
        for name, point, start in (("origin", origin, (left, top)), ("per_x", per_x, (0, 0)), ("per_y", per_y, (0, 0))):
            gl.glUniform2f(at("place_" + name), *point)
            gl.glUniform2f(at("source_" + name), *(s + p * span for s, p, span in zip(start, point, spans, strict=True)))
        gl.glUniform1f(at("paper_start"), self.start)
        gl.glUniform1f(at("paper_scale"), 1 - self.start)
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)
        if gl.glGetError() != gl.GL_NO_ERROR:
            raise RuntimeError("simple_look_draw")

    def forget(self, look: Any) -> None:
        pass

    def close(self) -> None:
        gl = self.gl
        gl.glDeleteTextures(len(self.textures), [texture for _, _, texture in self.textures])
        for program in self.programs.values():
            gl.glDeleteProgram(program)
        gl.glDeleteVertexArrays(1, [self.vertex_array])
        self.link.close()


def timed(name: str, case: Any, source: Any, gl: Any, targets: list[Any], frames: int, host: Any) -> None:
    line: dict[str, Any] = {"look": name, "size": list(case.size), "lights": case.lights, "videos": case.videos}
    fitter = Simple(gl) if name == "simple" else F.FitPass(gl)
    try:
        times = sorted(L.measure(case, source, fitter, gl, targets, frames))
        line.update(median_ms=round(statistics.median(times) * 1000, 2), p10_ms=round(times[len(times) // 10] * 1000, 2),
                    p90_ms=round(times[len(times) * 9 // 10] * 1000, 2), **L._heat(host))
    except Exception as error:      # noqa: BLE001 - one line per failure, then go on
        line["error"] = repr(error)[:300]
    finally:
        fitter.close()
    print(json.dumps(line), flush=True)


def on_the_pi(args: argparse.Namespace) -> None:
    from appliance.host.host_linux import LinuxHostSampler
    from player.gpu import Gpu
    gpu, host = Gpu(), LinuxHostSampler()
    video, close = L._decoded(gpu, args.video)
    try:
        for size in ((1920, 1080), args.size):
            targets = [gpu.target(size, opaque=True) for _ in range(3)]
            for videos in (1, 2):
                for name in ("baked", "simple", "baked"):
                    timed(name, L.Case(size, 3, True, True, videos), video, gpu.gl, targets, args.frames, host)
    finally:
        close()
        gpu.close()


def check() -> int:
    import harness_device
    import numpy
    gl, size = harness_device.context(), (640, 456)
    texture = int(gl.glGenTextures(1))
    gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
    for name in (gl.GL_TEXTURE_MIN_FILTER, gl.GL_TEXTURE_MAG_FILTER):
        gl.glTexParameteri(gl.GL_TEXTURE_2D, name, gl.GL_LINEAR)
    ramp = b"".join(bytes((x * 255 // 319, y * 255 // 179, (x + y) % 256, 255)) for y in range(180) for x in range(320))
    gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA8, 320, 180, 0, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, ramp)
    source = F.FitSource(texture, False, (320, 180), "bt709", False)

    class Target:
        framebuffer = harness_device.texture_framebuffer(gl, size)[1]
    Target.size = size
    worst = 0.0
    for lights in (1, 2, 3):
        fit = L.request(L.Case(size, lights, True, True, 1), source)
        shown = []
        for fitter in (F.FitPass(gl), Simple(gl)):
            if isinstance(fitter, Simple):
                fitter.bake(None, fit)
            fitter.draw(fit, Target)
            shown.append(numpy.frombuffer(gl.glReadPixels(0, 0, *size, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE), numpy.uint8)
                         .reshape(-1, 4)[:, :3].astype(int))
            fitter.close()
        apart = numpy.abs(shown[0] - shown[1]).max(axis=1)
        worst = max(worst, float(apart.mean()))
        print(json.dumps({"lights": lights, "mean_levels": round(float(apart.mean()), 2),
                          "p95_levels": float(numpy.percentile(apart, 95)), "max_levels": int(apart.max())}))
    return int(worst > 5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--video", type=Path)
    parser.add_argument("--size", type=L._size, default=(2995, 2140))
    parser.add_argument("--frames", type=int, default=90)
    parser.add_argument("--check", action="store_true")
    arguments = parser.parse_args()
    if arguments.check:
        sys.exit(check())
    if arguments.video is None:
        parser.error("--video is needed on the Pi")
    on_the_pi(arguments)
