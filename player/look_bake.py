"""The look's parts that do not depend on the picture, drawn once into textures the GPU reads back
for every frame of a video (decision 0047): where the Frame's lights fall as a **light map**, and
the Display's own steps as a **curve table**. A video's frame is then finished by a short program whose
cost does not grow with the Frame's lights (player/fit_pass.py).

A still is finished once, so it never bakes: only a video has a `BakedLook`.

Rules this module owns (one home each):
- **What is baked.** The light map holds, for each pixel of the target as it is laid out, the share
  of each placed light that reaches it (`light_reach`: its beam, its fall-off, the mat's shadow), a
  channel per light of `FrameLights.placed`, lit or not; with three lights or fewer, its alpha holds
  what the dither adds there. The curve table holds `display_curve` (encode, contrast, gamma, clamp, tone), one row per channel.
  Both are drawn with player/look_shader.py's own functions, so the formulas keep one home.
- **A room light that changes needs no new map.** How bright each light is, and its colour, are
  numbers the program is given with each frame (`light_shares`), so a lamp switched, dimmed or
  fading shows on the next frame at the cost of any other frame (owner, 2026-12-30: "Reacting to
  lighting changes shouldn't hold up frame rendering"). Only what a person sets up moves the map:
  where a light is, its beam, the mat, the Frame's size or turn.
- **How it is stored**: half floats. The table's place is the square root of its signal, which
  spreads the entries as the eye does.
- **The map is one texel per finished pixel**, read unfiltered: a mat shadow's edge is as sharp as
  the exact look draws it. A smaller map was up to 74 levels of 256 out at a hard edge.
- **Even light reads no map** (`is_even`): while only washes are lit, the share is one colour. The map
  of the lights that are off is baked all the same, ready for when one comes on.
- **A look is baked for exactly what it is read for** (`ready`): the map for its placed lights,
  mat, size and turn; the table for its contrast, gamma and tone. A look not baked for a request
  is never read for it: the caller draws the exact look meanwhile, so no frame shows a light
  where it no longer is.
- **The map is drawn in BANDS** (`step`), one per frame, so a light that is moved while a video
  plays spreads the work over a few frames; `whole` draws what is left at once, for a video that is
  not playing yet. **A band is drawn only for lights that stayed put since the last frame**: while
  one is being dragged a map would be thrown away unread, so none is begun and a frame costs the
  exact look alone.
- **A GPU that refuses** a texture or a program of the baked look (`refuse`) leaves its video the
  exact look; nothing fails.
- **The table is the smallest that is good enough** (`curve_size`, `curve_error`): a real picture reads
  it all over, so one larger than the GPU's texture cache costs more than the rest of the look (on
  the fireplace Pi, 2995 x 2140, three lights: 35 ms a frame with 4096 entries of four halves, 25
  with 256 of one). Its three rows share one tile of texels. A steep contrast, a low gamma or a sharp
  tone correction takes a larger one; when even the largest bends more within a step than
  CURVE_TOLERANCE allows, no table is used.

Rules it does NOT own: the formulas (player/geometry.py, mirrored by player/look_shader.py), the
target's layout and its map to the picture (player/fit_pass.py), when a video is drawn
(player/plane_renderer.py). GL on the current context only, as player/fit_pass.py.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Protocol

from contracts.colour import srgb_to_linear
from contracts.display_correction import TONE_KNOTS
from contracts.display_turn import DisplayTurn
from contracts.frame_lighting import SHEET_WHITENESS
from contracts.node_frame import PictureOperations
from player.geometry import NO_LIGHT, FrameLights, Linear, display_curve
from player.look_shader import LOOK_GLSL, look_uniforms

CURVE_SIZES: Final = (256, 1024, 4096)      # the curve table's entries, over 0..1 of the signal's root
CURVE_TOLERANCE: Final = 0.3    # levels of 256 the table may be out by between two entries
BANDS: Final = 4                # the frames a light map is drawn over while its video plays
BAND_ROWS: Final = 64           # a band starts on a tile's edge (V3D's largest), so none is read back
LIGHT_UNIT: Final = 2           # the light map's texture unit (0 the picture, 1 the paper's LUT)
CURVE_UNIT: Final = 3           # the curve table's

SRGB_FOOT: Final = 0.0031308    # the linear signal where sRGB's straight foot ends

# A light a hair's breadth from the wall is past a half float's range right beside it: held in range,
# since an infinite share of a lamp that is off would be no number.
_MAP_MAIN = """
float reach_of(int j, vec2 m) {
    return j < light_count ? min(light_reach(j, m), 65000.0) : 0.0;
}
void main() {
    vec2 m = picture_point()*mat_size;
    color = vec4(reach_of(0, m), reach_of(1, m), reach_of(2, m),
                 light_count > 3 ? reach_of(3, m) : dither_step(ivec2(gl_FragCoord.xy)));
}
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
    def turn(self) -> DisplayTurn: ...

    @property
    def operations(self) -> PictureOperations: ...

    @property
    def lights(self) -> FrameLights: ...


Axes = Sequence[tuple[float, ...]]
"""player/fit_pass.py `_picture_axes`: the picture's point at a target's origin and per pixel."""


@dataclass
class BakedLook:
    """One video's baked look: `asked`, what the last frame wanted a map for; its light map
    (`map_key` what it is drawn for, `rows` of it drawn so far) and its curve table (`curve_key`; `curve_entries` its size, 0 when no size is close enough).
    `refused` once the GPU would not make one: the video keeps the exact look."""
    asked: tuple | None = None
    map_key: tuple | None = None
    map_size: tuple[int, int] = (0, 0)
    map_texture: int = 0
    map_framebuffer: int = 0
    rows: int = 0
    curve_key: tuple | None = None
    curve_texture: int = 0
    curve_framebuffer: int = 0
    curve_entries: int = 0
    refused: bool = False


def is_even(lights: FrameLights) -> bool:
    """Whether the light is one colour over the whole Frame: only washes are lit, or nothing. Pure."""
    return all(light.kind == "wash" for light in lights.lights)


def light_shares(request: BakeRequest) -> tuple[Linear, tuple[Linear, ...]]:
    """player/look_shader.py `light_share`, taken apart: what every pixel gets of the washes, and what
    a pixel that a placed light reaches in full gets of it, one for each of `FrameLights.placed` (0
    for one that is off), so that share = washes + the sum of placed x `light_reach`. Pure."""
    lights = request.lights
    scale = lights.paper.whiteness / (SHEET_WHITENESS * request.operations.light.matched_lux)
    washes, placed = [0.0] * 3, [[0.0] * 3 for _ in lights.placed]
    for light in lights.lights:
        share = washes if light.kind == "wash" else placed[lights.placed.index(replace(light, rgb=NO_LIGHT))]
        for channel in range(3):
            share[channel] += scale * light.rgb[channel]
    return tuple(washes), tuple(tuple(share) for share in placed)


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


def _map_key(request: BakeRequest, size: tuple[int, int]) -> tuple:
    lights = request.lights
    return lights.placed, lights.mat_size, lights.depth_mm, request.turn, size


def _curve_key(operations: PictureOperations) -> tuple:
    return operations.contrast_slope, operations.gamma_exponent, operations.correction.tone


class LookBake:
    """Bakes looks on the current GL context (module rules). Its two programs are linked by the
    first `prepare`: a Player that shows no video needs neither. `picture_point` is the GLSL of
    player/fit_pass.py's map from a target's pixel to the picture, which owns it."""

    def __init__(self, gl: Any, link: Linker, vertex_array: int, picture_point: str) -> None:
        self._gl = gl
        self._link = link
        self._vertex_array = vertex_array
        self._picture_point = picture_point
        self._map_program = 0
        self._curve_program = 0

    def prepare(self, look: BakedLook) -> None:
        """Link both bake programs now, so that a light which changes while `look`'s video plays
        links none."""
        self._attempt(look, self._link_both)

    def refuse(self, look: BakedLook) -> None:
        """`look`'s video keeps the exact look from now on; its textures are given back."""
        self.forget(look)
        look.refused = True

    def ready(self, look: BakedLook, request: BakeRequest, size: tuple[int, int]) -> bool:
        """Whether `look` can be read for `request` on a target of `size` now; its curve table is
        drawn here when the picture settings changed (a few thousand pixels: no need to spread
        it)."""
        if look.refused:
            return False
        if look.curve_key != (key := _curve_key(request.operations)):
            entries = curve_size(request.operations) or 0
            if entries and not self._attempt(look, lambda: self._draw_curve(look, request, entries)):
                return False
            look.curve_key, look.curve_entries = key, entries
        if not look.curve_entries:
            return False
        return is_even(request.lights) or (look.map_key == _map_key(request, size) and look.rows >= size[1])

    def step(self, look: BakedLook, request: BakeRequest, size: tuple[int, int], axes: Axes, *,
             whole: bool = False) -> None:
        """Draw the next band of `look`'s light map for `request` (`whole`: all that is left),
        starting again when it was for something else; nothing when the Frame has no placed light, or on
        the first frame that asks for a new one (module rule, lights that stayed put)."""
        if look.refused or not look.curve_entries or not request.lights.placed:
            return
        key = _map_key(request, size)
        held, look.asked = look.asked == key, key
        if not (whole or held):
            return
        if look.map_key != key:
            look.map_key, look.rows = key, 0
        height = size[1]
        if look.rows >= height:
            return
        band = -(-height // BANDS)
        end = height if whole else min(height, look.rows - (-band // BAND_ROWS) * BAND_ROWS)
        if self._attempt(look, lambda: self._draw_map(look, request, size, axes, look.rows, end)):
            look.rows = end

    def bind(self, look: BakedLook, request: BakeRequest, program: int) -> None:
        """Point `program` (current; the one for even light when the light `is_even`) at `look`
        (`ready` for `request`), and give it the lights' colours."""
        gl = self._gl
        gl.glUniform1f(gl.glGetUniformLocation(program, "curve_size"), look.curve_entries)
        textures = [(CURVE_UNIT, "curve_table", look.curve_texture)]
        washes, placed = light_shares(request)
        gl.glUniform3f(gl.glGetUniformLocation(program, "wash_share"), *washes)
        if not is_even(request.lights):
            textures.append((LIGHT_UNIT, "light_map", look.map_texture))
            gl.glUniform3fv(gl.glGetUniformLocation(program, "placed_share"), len(placed),
                            [value for share in placed for value in share])
        for unit, name, texture in textures:
            gl.glUniform1i(gl.glGetUniformLocation(program, name), unit)
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glActiveTexture(gl.GL_TEXTURE0)

    def forget(self, look: BakedLook) -> None:
        """Delete `look`'s textures; it is as new."""
        self._forget_map(look)
        self._delete(look.curve_texture, look.curve_framebuffer)
        look.curve_key, look.curve_texture, look.curve_framebuffer, look.curve_entries = None, 0, 0, 0
        look.refused = False

    def close(self) -> None:
        for program in (self._map_program, self._curve_program):
            if program:
                self._gl.glDeleteProgram(program)
        self._map_program = self._curve_program = 0

    def _attempt(self, look: BakedLook, draw: Any) -> bool:
        """`draw`, whether the GPU took it; when not, `look` is refused, its textures are given back
        and no error is left for the caller's draw to find."""
        gl = self._gl
        try:
            draw()
            failed = gl.glGetError() != gl.GL_NO_ERROR
        except Exception:       # noqa: BLE001 - PyOpenGL raises its own types; the exact look is always there
            failed = True
        gl.glDisable(gl.GL_SCISSOR_TEST)
        if failed:
            self.refuse(look)
        return not failed

    def _program(self, main: str) -> int:
        return self._link("#version 300 es\nprecision highp float;\nprecision highp int;\nout vec4 color;\n"
                          "const int lut_on = 0;\nconst int roll_on = 1;\n" + LOOK_GLSL + self._picture_point + main)

    def _link_both(self) -> None:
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

    def _draw_map(self, look: BakedLook, request: BakeRequest, size: tuple[int, int], axes: Axes,
                  first: int, end: int) -> None:
        gl = self._gl
        self._link_both()
        if look.map_size != size:
            self._delete(look.map_texture, look.map_framebuffer)
            look.map_size, look.map_texture, look.map_framebuffer = size, 0, 0
        if not look.map_texture:
            look.map_texture, look.map_framebuffer = self._texture(size, gl.GL_RGBA16F, gl.GL_NEAREST)
        self._start(look.map_framebuffer, size, self._map_program, request.operations,
                    replace(request.lights, lights=request.lights.placed), keep=first > 0)
        for name, value in zip(("picture_origin", "picture_per_x", "picture_per_y"), axes, strict=True):
            gl.glUniform2f(gl.glGetUniformLocation(self._map_program, name), *value)
        gl.glEnable(gl.GL_SCISSOR_TEST)
        gl.glScissor(0, first, size[0], end - first)
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _start(self, framebuffer: int, size: tuple[int, int], program: int,
               operations: PictureOperations, lights: FrameLights, *, keep: bool = False) -> None:
        """`keep`: what the texture already holds is still wanted (a light map's earlier bands)."""
        gl = self._gl
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
        if not keep:
            gl.glInvalidateFramebuffer(gl.GL_FRAMEBUFFER, 1, [gl.GL_COLOR_ATTACHMENT0])
        gl.glViewport(0, 0, *size)
        gl.glDisable(gl.GL_BLEND)
        gl.glBindVertexArray(self._vertex_array)
        gl.glUseProgram(program)
        look_uniforms(gl, program, operations, lights, dither_height=size[1], lut_bound=False)

    def _texture(self, size: tuple[int, int], stored: int, sampling: int) -> tuple[int, int]:
        """A texture of `size` in the `stored` format behind a complete framebuffer. RuntimeError when the GPU
        cannot draw into one."""
        gl = self._gl
        texture = int(gl.glGenTextures(1))
        framebuffer = int(gl.glGenFramebuffers(1))
        try:
            gl.glActiveTexture(gl.GL_TEXTURE0)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
            for parameter, value in ((gl.GL_TEXTURE_MIN_FILTER, sampling), (gl.GL_TEXTURE_MAG_FILTER, sampling),
                                     (gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE),
                                     (gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)):
                gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, value)
            gl.glTexStorage2D(gl.GL_TEXTURE_2D, 1, stored, *size)
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
            gl.glFramebufferTexture2D(gl.GL_FRAMEBUFFER, gl.GL_COLOR_ATTACHMENT0, gl.GL_TEXTURE_2D, texture, 0)
            if gl.glCheckFramebufferStatus(gl.GL_FRAMEBUFFER) != gl.GL_FRAMEBUFFER_COMPLETE:
                raise RuntimeError("look_bake")
        except Exception:
            self._delete(texture, framebuffer)
            raise
        return texture, framebuffer

    def _forget_map(self, look: BakedLook) -> None:
        self._delete(look.map_texture, look.map_framebuffer)
        look.map_key, look.map_size, look.map_texture, look.map_framebuffer, look.rows = None, (0, 0), 0, 0, 0
        look.asked = None

    def _delete(self, texture: int, framebuffer: int) -> None:
        if framebuffer:
            self._gl.glDeleteFramebuffers(1, [framebuffer])
        if texture:
            self._gl.glDeleteTextures(1, [texture])


__all__ = ["BANDS", "BakedLook", "CURVE_SIZES", "CURVE_TOLERANCE", "LookBake", "curve_error", "curve_size",
           "is_even", "light_shares"]
