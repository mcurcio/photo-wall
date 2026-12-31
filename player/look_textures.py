"""A look's three small textures (decision 0047), each drawn on the GPU when what it shows changes and
kept while it doesn't: how each far or close light falls on the picture, their sum with the room as it
is now, and the colour table. player/look_shader.py `LOOK_GLSL` reads them, for photos, videos and
the commissioning grid alike.

| Texture | Drawn again when | Texels |
|---|---|---|
| a light map, one for each MAP_LIGHTS lights | one of them is moved, or the mat or the Frame's size changes | 256 x 256 |
| the lights' sum | any light changes: switched, dimmed, coloured, moved; or the ink or the encoding | 256 x 256 |
| the colour table | the brightest light, the paper, the Display's settings or the source's encoding changes | 17 x 17 x 17 |

Together about 1% of the pixels of a large picture, so a light that fades with every frame is drawn
with the frame that shows it (owner, 2026-12-30: "Reacting to lighting changes shouldn't hold up
frame rendering"), and a video frame costs the same for one light as for FRAME_LIGHTS_MAX.

Rules this module owns: what each texture depends on (its key), how many are kept, their units and
formats. Not the formulas (player/geometry.py, player/look_shader.py). GL on the current context only.
"""
from __future__ import annotations

import struct
from collections import OrderedDict
from collections.abc import Callable, Hashable
from dataclasses import dataclass, replace
from typing import Any, Final

from contracts.display_correction import DisplayCorrection
from contracts.frame_lighting import FRAME_LIGHTS_MAX, SHEET_WHITENESS
from contracts.lut import LUT_GRID
from contracts.node_frame import PictureOperations
from contracts.node_picture import DisplayLight
from player.geometry import LIGHT_KINDS, NO_LIGHT, FrameLights, Linear, LitLight, dithered
from player.look_shader import (
    LIGHTS_FRAGMENT,
    MAP_LIGHTS,
    MAP_SIZE,
    SUM_FRAGMENT,
    SUM_MAPS,
    TABLE_FRAGMENT,
    TABLE_SIZE,
    PrintCurve,
    display_uniforms,
    print_curve,
)

LIGHT_UNIT: Final = 4           # the texture units a look is read on; units 0 to 3 are the pass's own
TABLE_UNIT: Final = 5
DITHER_UNIT: Final = 6
_LUT_UNIT: Final = 7            # only while a colour table is drawn
MAPS_KEPT: Final = 16           # two Outputs' Frames at FRAME_LIGHTS_MAX, and their trials: 512 KB each
SUMS_KEPT: Final = 8            # two Outputs' Frames and their trials, each for photos and for video
TABLES_KEPT: Final = 8          # each for photos and for video
DARK: Final = 1e-6              # the least brightest light, lux: a dark room's map divides by it
BRIGHTEST_SHOWN: Final = 8      # the most light a look tells apart, over what makes paper the Display's white


@dataclass(frozen=True)
class Look:
    """What a picture's look depends on: the Display's `operations`, the Frame's `lights`, the paper
    profile's `lut` body (None: none) and whether the picture is BT.709 `video` or sRGB."""
    operations: PictureOperations
    lights: FrameLights
    lut: bytes | None
    video: bool


@dataclass(frozen=True)
class _MapKey:
    """Up to MAP_LIGHTS far or close lights, where they are and never how bright (rgb NO_LIGHT)."""
    lights: tuple[LitLight, ...]
    mat_size: tuple[float, float]
    depth_mm: float


@dataclass(frozen=True)
class _TableKey:
    video: bool
    brightest: Linear
    peak: float
    whiteness: float
    ink_density: float
    light: DisplayLight
    multipliers: Linear
    contrast_slope: float
    gamma_exponent: float
    correction: DisplayCorrection
    lut: bytes | None


@dataclass
class _Drawn:
    """One texture and what draws into it: a framebuffer for each layer."""
    texture: int
    framebuffers: tuple[int, ...]


class _Kept:
    """The last `limit` textures of one kind by what they show; the oldest is drawn over."""

    def __init__(self, limit: int, make: Callable[[], _Drawn]) -> None:
        self._limit, self._make = limit, make
        self._drawn: OrderedDict[Hashable, _Drawn] = OrderedDict()
        self._spare: list[_Drawn] = []

    def get(self, key: Hashable, draw: Callable[[_Drawn], None]) -> int:
        """The texture that shows `key`, drawn now by `draw` when none does."""
        kept = self._drawn.pop(key, None)
        if kept is None:
            full = len(self._drawn) + len(self._spare) >= self._limit
            kept = self._spare.pop() if self._spare else (
                self._drawn.popitem(last=False)[1] if full else self._make())
            try:
                draw(kept)
            except Exception:
                self._spare.append(kept)        # drawn over next: it shows no key
                raise
        self._drawn[key] = kept
        return kept.texture

    def make_one(self) -> None:
        """Make the first texture before it is asked for."""
        self._spare.append(self._make())

    def all(self) -> list[_Drawn]:
        return [*self._drawn.values(), *self._spare]


@dataclass(frozen=True)
class LookTexture:
    """A look ready to be read (`LookTextures.ready`)."""
    light_map: int
    colour_table: int
    curve: PrintCurve


class LookTextures:
    """The looks one pass reads, on the current GL context (module rules)."""

    def __init__(self, gl: Any, link: Callable[[str], int]) -> None:
        """`link` makes a program of a whole-target triangle and a fragment shader, or raises."""
        self._gl = gl
        self._vertex_array = int(gl.glGenVertexArrays(1))
        self._lights_program, self._sum_program, self._table_program = (
            link(fragment) for fragment in (LIGHTS_FRAGMENT, SUM_FRAGMENT, TABLE_FRAGMENT))
        self._maps = _Kept(MAPS_KEPT, lambda: self._flat(gl.GL_RGBA16F, gl.GL_HALF_FLOAT, gl.GL_NEAREST))
        self._sums = _Kept(SUMS_KEPT, lambda: self._flat(gl.GL_RGB10_A2, gl.GL_UNSIGNED_INT_2_10_10_10_REV, gl.GL_LINEAR))
        self._tables = _Kept(TABLES_KEPT, self._cube)
        self._dither = self._dither_table()
        self._lut_texture, self._lut_table = 0, b""
        self._last: tuple[Look, LookTexture] | None = None      # the last look asked for, its textures as drawn
        self._curves: dict[int, PrintCurve | None] = {}         # each program's uniforms, by the curve they hold
        self._maps.make_one()       # so a GPU that cannot draw half floats fails here, not at a picture

    def ready(self, look: Look) -> LookTexture:
        """`look`'s textures, each drawn now when none kept shows it. Leaves another framebuffer and
        program bound when it draws one: a pass calls it before it binds its own. The look asked for last
        is answered as it was: nothing has been drawn over it since."""
        if self._last is not None and self._last[0] == look:
            return self._last[1]
        self._last = None
        ready = self._drawn_for(look)
        self._last = look, ready
        return ready

    def forget(self) -> None:
        """What `bind` set is no longer known (a draw failed): the next sets every uniform."""
        self._curves.clear()

    def _drawn_for(self, look: Look) -> LookTexture:
        lights = look.lights
        placed = [light for light in lights.lights if light.kind != "wash"]
        groups = [tuple(placed[at:at + MAP_LIGHTS]) for at in range(0, len(placed), MAP_LIGHTS)]
        operations, paper = look.operations, lights.paper
        curve = print_curve(10 ** -paper.ink_density, look.video)
        # A spot far brighter than the rest would leave the rest a corner of the table: past
        # BRIGHTEST_SHOWN it is drawn as that bright, which is the Display's white for all but the darkest.
        shown = min(1.0, BRIGHTEST_SHOWN / max(lights.peak, 1.0))
        brightest = tuple(value * shown for value in lights.brightest)
        light_map = self._sums.get((lights.lights, lights.mat_size, lights.depth_mm, brightest, curve.power),
                                   lambda drawn: self._draw_sum(drawn, lights, groups, brightest, curve.power))
        table = _TableKey(look.video, brightest, lights.peak, paper.whiteness, paper.ink_density, operations.light,
                          operations.rgb_multipliers, operations.contrast_slope, operations.gamma_exponent,
                          operations.correction, look.lut)
        return LookTexture(light_map, self._tables.get(table, lambda drawn: self._draw_table(drawn, table, operations, curve)),
                           curve)

    def bind(self, look: LookTexture | None, program: int) -> None:
        """Set `LOOK_GLSL`'s uniforms in `program` (current) to read `look`, or with None for a draw
        that reads its dither alone. Unit 0 is active after. A program keeps its uniforms, so they are
        set again only for another curve."""
        gl = self._gl
        for name, unit, kind, texture in (("light_map", LIGHT_UNIT, gl.GL_TEXTURE_2D, look.light_map if look else 0),
                                          ("colour_table", TABLE_UNIT, gl.GL_TEXTURE_3D, look.colour_table if look else 0),
                                          ("dither_table", DITHER_UNIT, gl.GL_TEXTURE_2D, self._dither)):
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            gl.glBindTexture(kind, texture)
            if program not in self._curves:
                gl.glUniform1i(gl.glGetUniformLocation(program, name), unit)
        self._curves.setdefault(program, None)
        if look is not None and look.curve != self._curves[program]:
            gl.glUniform1f(gl.glGetUniformLocation(program, "ink_start"), look.curve.start)
            gl.glUniform2f(gl.glGetUniformLocation(program, "table_place"), *look.curve.place)
            self._curves[program] = look.curve
        gl.glActiveTexture(gl.GL_TEXTURE0)

    def close(self) -> None:
        """Delete the textures, their framebuffers and the programs."""
        gl = self._gl
        for kept in (self._maps, self._sums, self._tables):
            for drawn in kept.all():
                gl.glDeleteFramebuffers(len(drawn.framebuffers), list(drawn.framebuffers))
                gl.glDeleteTextures(1, [drawn.texture])
        for texture in (self._dither, self._lut_texture):
            if texture:
                gl.glDeleteTextures(1, [texture])
        for program in (self._lights_program, self._sum_program, self._table_program):
            gl.glDeleteProgram(program)
        gl.glDeleteVertexArrays(1, [self._vertex_array])

    def _draw_map(self, drawn: _Drawn, key: _MapKey) -> None:
        gl = self._gl
        uniform = self._start(self._lights_program, drawn.framebuffers[0], MAP_SIZE)
        spare = (LitLight("far", NO_LIGHT),) * (MAP_LIGHTS - len(key.lights))
        lights = key.lights + spare
        gl.glUniform2f(uniform("mat_size"), *key.mat_size)
        gl.glUniform1f(uniform("mat_depth"), key.depth_mm)
        gl.glUniform1i(uniform("light_count"), len(key.lights))
        gl.glUniform1iv(uniform("light_kind"), MAP_LIGHTS, [LIGHT_KINDS.index(light.kind) for light in lights])
        gl.glUniform2fv(uniform("light_toward"), MAP_LIGHTS, [v for light in lights for v in light.toward])
        gl.glUniform2fv(uniform("light_band"), MAP_LIGHTS, [v for light in lights for v in light.band_mm])
        gl.glUniform3fv(uniform("light_position"), MAP_LIGHTS, [v for light in lights for v in light.position_mm])
        gl.glUniform2fv(uniform("light_beam"), MAP_LIGHTS, [v for light in lights for v in light.beam])
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _draw_sum(self, drawn: _Drawn, lights: FrameLights, groups: list[tuple[LitLight, ...]],
                  brightest: Linear, power: float) -> None:
        gl = self._gl
        keys = [_MapKey(tuple(replace(light, rgb=NO_LIGHT) for light in group), lights.mat_size, lights.depth_mm)
                for group in groups]
        maps = [self._maps.get(key, lambda empty, key=key: self._draw_map(empty, key)) for key in keys]
        uniform = self._start(self._sum_program, drawn.framebuffers[0], MAP_SIZE)

        def share(rgb: Linear) -> list[float]:
            return [value / max(most, DARK) for value, most in zip(rgb, brightest, strict=True)]

        spare = [0.0] * 3
        colours = [value for group in groups for light in group for value in share(light.rgb)]
        colours += spare * (FRAME_LIGHTS_MAX - len(colours) // 3)
        gl.glUniformMatrix4x3fv(uniform("map_rgb"), SUM_MAPS, gl.GL_FALSE, colours)
        gl.glUniform3f(uniform("even_rgb"), *share(tuple(
            sum(light.rgb[channel] for light in lights.lights if light.kind == "wash") for channel in range(3))))
        gl.glUniform1f(uniform("light_power"), power)
        gl.glUniform1i(uniform("map_count"), len(maps))
        gl.glUniform1iv(uniform("maps"), SUM_MAPS, list(range(SUM_MAPS)))
        for unit, texture in enumerate(maps):
            gl.glActiveTexture(gl.GL_TEXTURE0 + unit)
            gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _draw_table(self, drawn: _Drawn, key: _TableKey, operations: PictureOperations, curve: PrintCurve) -> None:
        gl = self._gl
        if key.lut is not None:
            self._bind_lut(key.lut)
        uniform = self._start(self._table_program, drawn.framebuffers[0], TABLE_SIZE)
        display_uniforms(gl, self._table_program, operations)
        gl.glUniform1i(uniform("video"), int(key.video))
        gl.glUniform1f(uniform("ink"), 10 ** -key.ink_density)
        gl.glUniform1f(uniform("light_power"), curve.power)
        gl.glUniform1f(uniform("ink_start"), curve.start)
        gl.glUniform1f(uniform("ink_point"), curve.point)
        gl.glUniform3f(uniform("paper_white"), *(
            key.whiteness * lux / (SHEET_WHITENESS * key.light.matched_lux) for lux in key.brightest))
        gl.glUniform1f(uniform("panel_black"), key.light.black)
        gl.glUniform1f(uniform("peak"), key.peak)
        gl.glUniform1i(uniform("lut_on"), int(key.lut is not None))
        gl.glUniform1i(uniform("lut"), _LUT_UNIT)
        for layer, framebuffer in enumerate(drawn.framebuffers):
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
            gl.glUniform1i(uniform("layer"), layer)
            gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)

    def _start(self, program: int, framebuffer: int, size: int) -> Callable[[str], int]:
        gl = self._gl
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffer)
        gl.glViewport(0, 0, size, size)
        gl.glDisable(gl.GL_BLEND)
        gl.glBindVertexArray(self._vertex_array)
        gl.glUseProgram(program)
        return lambda name: gl.glGetUniformLocation(program, name)

    def _texture(self, kind: int, filtering: int) -> int:
        gl = self._gl
        texture = int(gl.glGenTextures(1))
        gl.glActiveTexture(gl.GL_TEXTURE0 + LIGHT_UNIT)
        gl.glBindTexture(kind, texture)
        for parameter, value in ((gl.GL_TEXTURE_MIN_FILTER, filtering), (gl.GL_TEXTURE_MAG_FILTER, filtering),
                                 (gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE), (gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE),
                                 (gl.GL_TEXTURE_WRAP_R, gl.GL_CLAMP_TO_EDGE)):
            gl.glTexParameteri(kind, parameter, value)
        return texture

    def _drawable(self, texture: int, attach: Callable[[int], None], layers: int = 1) -> _Drawn:
        """`texture` with a framebuffer for each of its `layers` (`attach(layer)`); RuntimeError
        ("look_framebuffer"), all of it deleted, when the GPU cannot draw into one."""
        gl = self._gl
        framebuffers: list[int] = []
        for layer in range(layers):
            framebuffers.append(int(gl.glGenFramebuffers(1)))
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, framebuffers[-1])
            attach(layer)
            if gl.glCheckFramebufferStatus(gl.GL_FRAMEBUFFER) != gl.GL_FRAMEBUFFER_COMPLETE:
                gl.glDeleteFramebuffers(len(framebuffers), framebuffers)
                gl.glDeleteTextures(1, [texture])
                raise RuntimeError("look_framebuffer")
        return _Drawn(texture, tuple(framebuffers))

    def _flat(self, internal: int, kind: int, filtering: int) -> _Drawn:
        gl = self._gl
        texture = self._texture(gl.GL_TEXTURE_2D, filtering)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, internal, MAP_SIZE, MAP_SIZE, 0, gl.GL_RGBA, kind, None)
        return self._drawable(texture, lambda _layer: gl.glFramebufferTexture2D(
            gl.GL_FRAMEBUFFER, gl.GL_COLOR_ATTACHMENT0, gl.GL_TEXTURE_2D, texture, 0))

    def _cube(self) -> _Drawn:
        gl = self._gl
        texture = self._texture(gl.GL_TEXTURE_3D, gl.GL_LINEAR)
        gl.glTexImage3D(gl.GL_TEXTURE_3D, 0, gl.GL_RGB10_A2, TABLE_SIZE, TABLE_SIZE, TABLE_SIZE, 0, gl.GL_RGBA,
                        gl.GL_UNSIGNED_INT_2_10_10_10_REV, None)
        return self._drawable(texture, lambda layer: gl.glFramebufferTextureLayer(
            gl.GL_FRAMEBUFFER, gl.GL_COLOR_ATTACHMENT0, texture, 0, layer), TABLE_SIZE)

    def _dither_table(self) -> int:
        """player/geometry.py `dithered`'s steps, a texel per pixel of its 4 x 4 pattern."""
        gl = self._gl
        texture = self._texture(gl.GL_TEXTURE_2D, gl.GL_NEAREST)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 4)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_R32F, 4, 4, 0, gl.GL_RED, gl.GL_FLOAT,
                        struct.pack("16f", *(dithered(0.0, x, y) for y in range(4) for x in range(4))))
        return texture

    def _bind_lut(self, table: bytes) -> None:
        """The paper profile's LUT (contracts/lut.py's layout as served: red fastest, then green, then
        blue) on _LUT_UNIT, uploaded when it is another than the last."""
        gl = self._gl
        if not self._lut_texture:
            self._lut_texture = self._texture(gl.GL_TEXTURE_3D, gl.GL_LINEAR)
        gl.glActiveTexture(gl.GL_TEXTURE0 + _LUT_UNIT)
        gl.glBindTexture(gl.GL_TEXTURE_3D, self._lut_texture)
        if self._lut_table != table:
            gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)      # a row is 33 * 3 bytes
            gl.glTexImage3D(gl.GL_TEXTURE_3D, 0, gl.GL_RGB8, LUT_GRID, LUT_GRID, LUT_GRID, 0,
                            gl.GL_RGB, gl.GL_UNSIGNED_BYTE, table)
            self._lut_table = table


__all__ = ["DITHER_UNIT", "LIGHT_UNIT", "TABLE_UNIT", "Look", "LookTexture", "LookTextures"]
