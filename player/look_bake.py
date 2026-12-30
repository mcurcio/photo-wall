"""The look's parts that do not depend on the picture, drawn once into small textures the GPU reads
back for every frame of a video (decision 0047): how each close light falls off as a **light map**,
and the Display's own steps as a **curve table**. The mat's shadow is a few sums per pixel, whose
numbers are worked out here (`shadow_edges`). A video's frame is then finished by a short program
(player/fit_pass.py).

A still is finished once, so it never bakes: only a video has a `BakedLook`.

Rules this module owns (one home each):
- **What is baked.** The light map holds `close_parts` of each close light the Frame has, lit or not:
  two values that are smooth over the wall, read between texels by the GPU. It covers the picture as
  it hangs, whatever size and turn it is finished at. The curve table holds `display_curve` (encode,
  contrast, gamma, clamp, tone), one row per channel. Both are drawn with player/look_shader.py's own
  functions, so the formulas keep one home.
- **What is not: anything sharp.** A mat's shadow ends within a pixel, so it is never in the map
  (`shadow_edges`), nor is the cone, which would need a finer map the narrower its feather: the map
  keeps the cone's place, a slope, and the frame bends it.
- **MAP_SIZE is enough**: light read from the map is within half a level of 256 of the exact look, or its cone's
  edge within a tenth of a pixel, for the lights tried (decision 0047, Proof).
- **No change of light holds up a frame** (owner, 2026-12-30: "Reacting to lighting changes shouldn't
  hold up frame rendering"). How bright each light is, and its colour, are numbers given with each
  frame (`light_shares`). A light a person moves needs a new map, drawn by the frame that needs it: it
  is so small that this costs a small part of a frame.
- **A look is read only for what it was baked for** (`ready`): the map for its close lights and the
  Frame's size, the table for its contrast, gamma and tone. Neither is ever read for another.
- **A GPU that refuses** a texture or a program of the baked look (`refuse`) leaves its video the
  exact look; nothing fails. So does a lamp nearer the wall than the mat is deep (`shadow_edges`).
- **The table is the smallest that is good enough** (`curve_size`, `curve_error`): a real picture reads
  it all over, so one larger than the GPU's texture cache costs more than the rest of the look (on
  the fireplace Pi, 2995 x 2140, three lights: 35 ms a frame with 4096 entries of four halves, 25
  with 256 of one). Its place is the square root of the signal, which spreads the entries as the eye
  does. Its three rows share one tile of texels. A steep contrast, a low gamma or a sharp
  tone correction takes a larger one; when even the largest bends more within a step than
  CURVE_TOLERANCE allows, no table is used.
- **The dither is read from a table too**, one for every look: the GPU works out its 4 x 4 ranks slowly.

Rules it does NOT own: the formulas (player/geometry.py, mirrored by player/look_shader.py), the
target's layout and its map to the picture (player/fit_pass.py), when a video is drawn
(player/plane_renderer.py). GL on the current context only, as player/fit_pass.py.
"""
from __future__ import annotations

import math
from array import array
from dataclasses import dataclass, replace
from typing import Any, Final, Protocol

from contracts.colour import srgb_to_linear
from contracts.display_correction import TONE_KNOTS
from contracts.node_frame import PictureOperations
from player.geometry import BAYER_4, NO_LIGHT, FrameLights, Linear, LitLight, display_curve
from player.look_shader import LOOK_GLSL, look_uniforms, share_gain

CURVE_SIZES: Final = (256, 1024, 4096)      # the curve table's entries, over 0..1 of the signal's root
CURVE_TOLERANCE: Final = 0.3    # levels of 256 the table may be out by between two entries
MAP_SIZE: Final = 256           # the light map's texels across and down the picture, for two close lights
LIGHT_UNIT: Final = 2           # the light map's texture unit (0 the picture, 1 the paper's LUT)
CURVE_UNIT: Final = 3           # the curve table's
DITHER_UNIT: Final = 4          # the dither table's
HARD: Final = 1e4               # per mm: how fast an edge with no softness goes from dark to lit

SRGB_FOOT: Final = 0.0031308    # the linear signal where sRGB's straight foot ends

# Two close lights a square of texels, the next two in the square below. A texel's centre is on the
# picture's edge at either end. A light a hair's breadth from the wall is past a half float's range
# right beside it, and an infinite share of a lamp that is off would be no number: held in range.
_MAP_MAIN = f"""
vec2 parts_of(int j, vec2 m) {{
    return j < light_count ? clamp(close_parts(j, m), -65000.0, 65000.0) : vec2(0.0);
}}
void main() {{
    ivec2 at = ivec2(gl_FragCoord.xy);
    int pair = at.y/{MAP_SIZE};
    vec2 m = vec2(at.x, at.y-pair*{MAP_SIZE})/{MAP_SIZE - 1}.0*mat_size;
    color = vec4(parts_of(2*pair, m), parts_of(2*pair+1, m));
}}
"""
_CURVE_MAIN = """
uniform float curve_size;
void main() {
    float root = (gl_FragCoord.x-0.5)/(curve_size-1.0);
    color = vec4(display_curve(vec3(root*root))[int(gl_FragCoord.y)], 0.0, 0.0, 1.0);
}
"""


class Linker(Protocol):
    """player/fit_pass.py's link of one fragment shader with the whole-target triangle."""

    def __call__(self, fragment: str) -> int: ...


class BakeRequest(Protocol):
    """What a look is baked for (player/fit_pass.py `FitRequest`)."""

    @property
    def operations(self) -> PictureOperations: ...

    @property
    def lights(self) -> FrameLights: ...


@dataclass
class BakedLook:
    """One video's baked look: its light map (`map_key` what it is drawn for, `map_pairs` the squares of
    texels it has) and its curve table (`curve_key`; `curve_entries` its size, 0 when no size is close
    enough). `refused` once the GPU would not make one: the video keeps the exact look."""
    map_key: tuple | None = None
    map_pairs: int = 0
    map_texture: int = 0
    map_framebuffer: int = 0
    curve_key: tuple | None = None
    curve_texture: int = 0
    curve_framebuffer: int = 0
    curve_entries: int = 0
    refused: bool = False


def is_even(lights: FrameLights) -> bool:
    """Whether the light is one colour over the whole Frame: only washes are lit, or nothing. Pure."""
    return all(light.kind == "wash" for light in lights.lights)


def by_kind(placed: tuple[LitLight, ...]) -> tuple[LitLight, ...]:
    """`FrameLights.placed` in the order the baked program has them: the close lights, which the map is
    of, then the far ones. Pure."""
    return tuple(sorted(placed, key=lambda light: light.kind != "close"))


def light_shares(request: BakeRequest) -> tuple[Linear, tuple[Linear, ...]]:
    """player/look_shader.py `light_share`, taken apart: what every pixel gets of the washes, and what
    a pixel that a placed light reaches in full gets of it, one for each placed light (`by_kind`; 0
    for one that is off), so that share = washes + the sum of placed x its shape and shadow. Pure."""
    lights, order = request.lights, by_kind(request.lights.placed)
    scale = share_gain(request.operations, lights.paper)
    washes, placed = [0.0] * 3, [[0.0] * 3 for _ in order]
    for light in lights.lights:
        share = washes if light.kind == "wash" else placed[order.index(replace(light, rgb=NO_LIGHT))]
        for channel in range(3):
            share[channel] += scale * light.rgb[channel]
    return tuple(washes), tuple(tuple(share) for share in placed)


Line = tuple[float, float]
"""A place along one axis of the picture (0..1) -> slope x place + start."""


def shadow_edges(light: LitLight, size: tuple[float, float], depth: float) -> tuple[Line, Line] | None:
    """The mat's shadow of a placed light (player/geometry.py `_reached`) as one line across the
    picture and one down it: with t the lesser of the two at a point, held in 0..1, the light reaches
    it by smoothstep(t).

    A far light's distance to the opening's edge is a line along each axis, and its band stretches
    that to 0..1. A close light's shadow ends on straight lines too: along the wall toward the
    light's foot, `s >= depth x h / out` has h on both sides and it cancels, which leaves one bound
    on each axis whose edge the foot lies beyond. None when the light is no farther out than the mat
    is deep: its shadow is then no such box. Pure."""
    if light.kind == "far":
        dark, full = light.band_mm
        slope = 1 / (full - dark) if full > dark else HARD
        start = -dark * slope if full > dark else 1 - full * HARD
        return tuple(ALWAYS if toward == 0 else _line(
            (extent if toward > 0 else 0) / abs(toward) * slope + start, -extent / toward * slope)
            for toward, extent in zip(light.toward, size, strict=True))
    across, down, out = light.position_mm
    if out <= depth:
        return None
    lines = []
    for foot, extent in ((across, size[0]), (down, size[1])):
        if 0 <= foot <= extent:
            lines.append(ALWAYS)
        elif foot < 0:
            lines.append(_line(1 + foot * depth / (out - depth) * HARD, extent * HARD))
        else:
            lines.append(_line(1 + (extent * out - depth * foot) / (out - depth) * HARD, -extent * HARD))
    return lines[0], lines[1]


ALWAYS: Final[Line] = (0.0, 1.0)


def _line(start: float, slope: float) -> Line:
    """In a GPU float's range: a light all but square to an axis has a slope past it."""
    return max(-1e30, min(1e30, slope)), max(-1e30, min(1e30, start))


def curve_size(operations: PictureOperations) -> int | None:
    """The smallest of CURVE_SIZES that is close enough for `operations` (CURVE_TOLERANCE); None when
    none is. Pure."""
    return next((size for size in CURVE_SIZES if curve_error(operations, size) <= CURVE_TOLERANCE), None)


def curve_error(operations: PictureOperations, size: int) -> float:
    """The most a curve table of `size` entries can be out by for `operations`, in levels of 256.
    Between two entries it is read as a straight line, so it is out most where the curve bends
    within one step: at the end of sRGB's straight foot, at contrast's two clamps and at each knot
    of the tone correction, all judged exactly. A low gamma is steepest just past a clamp, so the
    steps beside a clamp's are judged too. The smooth curve between them is judged at the middle of
    steps spread over the table. Pure."""
    last = size - 1
    tone = operations.correction
    if operations.contrast_slope <= 0:
        return 0.0                              # one value throughout
    bends = {SRGB_FOOT: 1}                      # a signal where the curve bends -> steps beside it
    for knot in range(TONE_KNOTS):
        clamp = knot in (0, TONE_KNOTS - 1)
        contrasted = (knot / (TONE_KNOTS - 1)) ** (1 / operations.gamma_exponent)
        encoded = (contrasted - .5) / operations.contrast_slope + .5
        if 0 <= encoded <= 1 and (clamp or not tone.tone_is_identity):
            bends[srgb_to_linear(encoded)] = 1 if clamp else 0
    worst = 0.0
    for channel in (0,) if tone.tone_is_identity else (0, 1, 2):
        def exact(at: float, channel: int = channel) -> float:
            return display_curve((at / last) ** 2, channel, operations)

        for signal, beside in bends.items():
            place = math.sqrt(signal) * last
            bend = min(int(place), last - 1)
            for start in range(max(bend - beside, 0), min(bend + beside, last - 1) + 1):
                low, high = exact(start), exact(start + 1)
                nearest = min(max(place, start), start + 1)
                for share in (0.0, 1 / 16, 1 / 8, 1 / 4, 1 / 2):    # from the bend to either end
                    for end in (start, start + 1):
                        at = nearest + (end - nearest) * share
                        worst = max(worst, abs(exact(at) - (low + (high - low) * (at - start))))
        for start in range(0, last, max(1, size // CURVE_SIZES[0])):
            worst = max(worst, abs(exact(start + .5) - (exact(start) + exact(start + 1)) / 2))
    return worst * 255


def _close(lights: FrameLights) -> tuple[LitLight, ...]:
    return tuple(light for light in lights.placed if light.kind == "close")


def _curve_key(operations: PictureOperations) -> tuple:
    return operations.contrast_slope, operations.gamma_exponent, operations.correction.tone


class LookBake:
    """Bakes looks on the current GL context (module rules). Its two programs are linked by the
    first `prepare`: a Player that shows no video needs neither."""

    def __init__(self, gl: Any, link: Linker, vertex_array: int) -> None:
        self._gl = gl
        self._link = link
        self._vertex_array = vertex_array
        self._map_program = 0
        self._curve_program = 0
        self._dither_texture = 0

    def prepare(self, look: BakedLook) -> None:
        """Link both bake programs now, so that a light which changes while `look`'s video plays
        links none."""
        self._attempt(look, self._link_both)

    def refuse(self, look: BakedLook) -> None:
        """`look`'s video keeps the exact look from now on; its textures are given back."""
        self.forget(look)
        look.refused = True

    def ready(self, look: BakedLook, request: BakeRequest) -> bool:
        """Whether `look` can be read for `request`, its curve table and light map drawn here when what
        they are baked for changed: some tens of thousands of pixels, less than a hundredth of a
        large frame's (module rule, No change of light holds up a frame)."""
        lights = request.lights
        if look.refused or any(shadow_edges(light, lights.mat_size, lights.depth_mm) is None
                               for light in lights.placed):
            return False
        if look.curve_key != (key := _curve_key(request.operations)):
            entries = curve_size(request.operations) or 0
            if entries and not self._attempt(look, lambda: self._draw_curve(look, request, entries)):
                return False
            look.curve_key, look.curve_entries = key, entries
        if not look.curve_entries:
            return False
        close = _close(lights)
        if close and look.map_key != (key := (close, lights.mat_size)):
            if not self._attempt(look, lambda: self._draw_map(look, request, close)):
                return False
            look.map_key = key
        return True

    def bind(self, look: BakedLook, request: BakeRequest, program: int) -> None:
        """Point `program` (current; the one for even light when the light `is_even`) at `look`
        (`ready` for `request`), and give it the lights' colours and shadows."""
        gl, lights = self._gl, request.lights

        def uniform(name: str) -> int:
            return gl.glGetUniformLocation(program, name)

        gl.glUniform1f(uniform("curve_scale"), (look.curve_entries - 1) / look.curve_entries)
        gl.glUniform1f(uniform("curve_start"), 0.5 / look.curve_entries)
        textures = [(CURVE_UNIT, "curve_table", look.curve_texture), (DITHER_UNIT, "dither_table", self._dither_texture)]
        washes, placed = light_shares(request)
        gl.glUniform3f(uniform("wash_share"), *washes)
        if not is_even(lights):
            edges = [shadow_edges(light, lights.mat_size, lights.depth_mm) for light in by_kind(lights.placed)]
            for name, axis, part in (("across_slope", 0, 0), ("across_start", 0, 1), ("down_slope", 1, 0), ("down_start", 1, 1)):
                gl.glUniform1fv(uniform(name), len(edges), [lines[axis][part] for lines in edges])
            gl.glUniform3fv(uniform("placed_share"), len(placed), [value for share in placed for value in share])
            if _close(lights):
                textures.append((LIGHT_UNIT, "light_map", look.map_texture))
                gl.glUniform1f(uniform("map_pairs"), look.map_pairs)
        for unit, name, texture in textures:
            gl.glUniform1i(uniform(name), unit)
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glActiveTexture(gl.GL_TEXTURE0)

    def forget(self, look: BakedLook) -> None:
        """Delete `look`'s textures; it is as new."""
        self._delete(look.map_texture, look.map_framebuffer)
        look.map_key, look.map_pairs, look.map_texture, look.map_framebuffer = None, 0, 0, 0
        self._delete(look.curve_texture, look.curve_framebuffer)
        look.curve_key, look.curve_texture, look.curve_framebuffer, look.curve_entries = None, 0, 0, 0
        look.refused = False

    def close(self) -> None:
        for program in (self._map_program, self._curve_program):
            if program:
                self._gl.glDeleteProgram(program)
        self._map_program = self._curve_program = 0
        self._delete(self._dither_texture, 0)
        self._dither_texture = 0

    def _attempt(self, look: BakedLook, draw: Any) -> bool:
        """`draw`, whether the GPU took it; when not, `look` is refused, its textures are given back
        and no error is left for the caller's draw to find."""
        gl = self._gl
        try:
            draw()
            failed = gl.glGetError() != gl.GL_NO_ERROR
        except Exception:       # noqa: BLE001 - PyOpenGL raises its own types; the exact look is always there
            failed = True
        if failed:
            self.refuse(look)
        return not failed

    def _program(self, main: str) -> int:
        return self._link("#version 300 es\nprecision highp float;\nprecision highp int;\nout vec4 color;\n"
                          "const int lut_on = 0;\nconst int roll_on = 1;\n" + LOOK_GLSL + main)

    def _link_both(self) -> None:
        if not self._dither_texture:
            gl = self._gl
            self._dither_texture = self._new_texture((4, 4), gl.GL_R32F, gl.GL_NEAREST)
            gl.glTexSubImage2D(gl.GL_TEXTURE_2D, 0, 0, 0, 4, 4, gl.GL_RED, gl.GL_FLOAT,
                               array("f", [((rank + .5) / 16 - .5) / 255 for rank in BAYER_4]).tobytes())
        self._curve_program = self._curve_program or self._program(_CURVE_MAIN)
        self._map_program = self._map_program or self._program(_MAP_MAIN)

    def _draw_curve(self, look: BakedLook, request: BakeRequest, entries: int) -> None:
        gl = self._gl
        self._link_both()
        size = entries, 3                       # a row per channel
        if look.curve_entries != entries:
            self._delete(look.curve_texture, look.curve_framebuffer)
            look.curve_texture = look.curve_framebuffer = look.curve_entries = 0
        if not look.curve_texture:
            look.curve_texture, look.curve_framebuffer = self._texture(size, gl.GL_R16F, gl.GL_LINEAR)
        self._start(look.curve_framebuffer, size, self._curve_program, request.operations, request.lights)
        gl.glUniform1f(gl.glGetUniformLocation(self._curve_program, "curve_size"), entries)
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _draw_map(self, look: BakedLook, request: BakeRequest, close: tuple[LitLight, ...]) -> None:
        gl = self._gl
        self._link_both()
        pairs = (len(close) + 1) // 2
        size = MAP_SIZE, MAP_SIZE * pairs
        if look.map_pairs != pairs:
            self._delete(look.map_texture, look.map_framebuffer)
            look.map_key, look.map_pairs, look.map_texture, look.map_framebuffer = None, pairs, 0, 0
        if not look.map_texture:
            look.map_texture, look.map_framebuffer = self._texture(size, gl.GL_RGBA16F, gl.GL_LINEAR)
        self._start(look.map_framebuffer, size, self._map_program, request.operations,
                    replace(request.lights, lights=close))
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _start(self, framebuffer: int, size: tuple[int, int], program: int,
               operations: PictureOperations, lights: FrameLights) -> None:
        gl = self._gl
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
        gl.glInvalidateFramebuffer(gl.GL_FRAMEBUFFER, 1, [gl.GL_COLOR_ATTACHMENT0])
        gl.glViewport(0, 0, *size)
        gl.glDisable(gl.GL_BLEND)
        gl.glBindVertexArray(self._vertex_array)
        gl.glUseProgram(program)
        look_uniforms(gl, program, operations, lights, dither_height=size[1], lut_bound=False)

    def _new_texture(self, size: tuple[int, int], stored: int, sampling: int) -> int:
        """A texture of `size` in the `stored` format, bound on unit 0, its edges held."""
        gl = self._gl
        texture = int(gl.glGenTextures(1))
        gl.glActiveTexture(gl.GL_TEXTURE0)
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        for parameter, value in ((gl.GL_TEXTURE_MIN_FILTER, sampling), (gl.GL_TEXTURE_MAG_FILTER, sampling),
                                 (gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE),
                                 (gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)):
            gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, value)
        gl.glTexStorage2D(gl.GL_TEXTURE_2D, 1, stored, *size)
        return texture

    def _texture(self, size: tuple[int, int], stored: int, sampling: int) -> tuple[int, int]:
        """A texture of `size` in the `stored` format behind a complete framebuffer. RuntimeError when the GPU
        cannot draw into one."""
        gl = self._gl
        texture = self._new_texture(size, stored, sampling)
        framebuffer = int(gl.glGenFramebuffers(1))
        try:
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
            gl.glFramebufferTexture2D(gl.GL_FRAMEBUFFER, gl.GL_COLOR_ATTACHMENT0, gl.GL_TEXTURE_2D, texture, 0)
            if gl.glCheckFramebufferStatus(gl.GL_FRAMEBUFFER) != gl.GL_FRAMEBUFFER_COMPLETE:
                raise RuntimeError("look_bake")
        except Exception:
            self._delete(texture, framebuffer)
            raise
        return texture, framebuffer

    def _delete(self, texture: int, framebuffer: int) -> None:
        if framebuffer:
            self._gl.glDeleteFramebuffers(1, [framebuffer])
        if texture:
            self._gl.glDeleteTextures(1, [texture])


__all__ = ["CURVE_SIZES", "CURVE_TOLERANCE", "MAP_SIZE", "BakedLook", "LookBake", "by_kind", "curve_error", "curve_size",
           "is_even", "light_shares", "shadow_edges"]
