"""The fit pass: one picture finished once, at its finish size (player/planes.py `finish_size`: the
smaller of its cropped source and its Frame's placement), for the display controller to show 1:1 or
enlarged to the placement, never shrunk (render redesign, run ledger .claude/runs/render-planes/
s1-page.md; owner, 2026-10-18: "the look-and-feel should be applied at the minimum of the asset size
and the frame size"). Photos once; a video once per decoded frame (owner, gate answer Q1,
2026-10-17: video carries the same look as photos).

One GPU draw from the source to the target: Central's crop window (for a still, the source is
already that window at the finish size, player/planes.py `still_region`, so its request's crop is
CENTRED and the draw cuts nothing more; a video's frame is cut here), scaled to the finish size,
turned for the screen, then the look (player/look_shader.py `LOOK_GLSL`: the Frame's paper under the
room's light and its mat shadow, the paper profile, the Display's software settings, dither), written
as stored 8-bit sRGB values; a picture with transparency (a PNG) pre-multiplied. GL on the current
context only: no EGL, GBM, window system or decoder here, so the harness draws it on software GL.

Rules this module owns (one home each):
- **The target's layout** (`target_size`): the picture's pixels as it hangs, turned for the screen,
  so 90 and 270 swap width and height; the screen shows the buffer with a matching buffer transform
  and never copies it (bench T5).
- **What a draw computes**: per target pixel, player/geometry.py's map (`buffer_to_picture`,
  `fit_source_uv`), then the look at that place in the picture. The picture is sampled at full
  resolution; the look is close to `final_pixel`, not equal to it (decision 0047, "How close is close
  enough"). The look works in the picture's own coordinates (0..1) and the Frame's physical size, so
  a picture finished smaller looks the same, enlarged.
- **One look for photos and video**: the same program but for the source's sampler, and the same
  textures (player/look_textures.py), drawn again by the draw that finds one out of date.
- **One set of uniforms while nothing moves** (`_place`, and the look's in player/look_textures.py
  `bind`): a program keeps its uniforms, so a draw sets only those the program's last draw set
  otherwise, none for the next frame of the only video playing. Two videos placed otherwise, drawn in
  turn, set them each time. A failed draw forgets what was set.

Rules it does NOT own: the size a picture is finished at (player/planes.py `finish_size`); the look
(player/look_shader.py, player/look_textures.py); where the target's memory comes from (player/gpu.py
`Targets`); when a picture is drawn again (player/plane_renderer.py).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final, Literal, Protocol

from contracts.display_turn import DisplayTurn, hanging
from contracts.models import PhotoCrop
from contracts.node_frame import PictureOperations
from player.geometry import FrameLights, buffer_to_picture, fit_source_uv
from player.look_shader import LOOK_GLSL, WHOLE_TARGET
from player.look_textures import Look, LookTextures

SourceEncoding = Literal["srgb", "bt709"]


class FitFailed(RuntimeError):
    """A draw the GPU did not finish: args[0] is "gpu_error". The Frame keeps its last picture."""


@dataclass(frozen=True)
class FitSource:
    """What the fit pass samples: a GL texture (`external`: GL_TEXTURE_EXTERNAL_OES, a decoder frame
    from player/gpu.py `import_frame`; else GL_TEXTURE_2D RGBA8, a still from `upload`), its `size`
    in pixels, its `encoding`, and whether it may carry transparency (`alpha`: a PNG)."""
    texture: int
    external: bool
    size: tuple[int, int]
    encoding: SourceEncoding
    alpha: bool


@dataclass(frozen=True)
class FitRequest:
    """One picture to finish: its `source`; Central's `crop` (contracts/photo_crop.py; None only for
    a source with exactly the Frame's aspect); the Frame's `aspect` (its placement's); the picture's `size`
    (width, height) as it hangs (player/planes.py `finish_size`); the screen's
    `turn`; the Output's picture `operations`; the Frame's `lights` (player/geometry.py
    `picture_lights`); the paper profile's `lut` body (None: no LUT step)."""
    source: FitSource
    crop: PhotoCrop | None
    aspect: float
    size: tuple[int, int]
    turn: DisplayTurn
    operations: PictureOperations
    lights: FrameLights
    lut: bytes | None


class DrawTarget(Protocol):
    """Where a draw lands: a complete GL framebuffer of `size` (width, height) as laid out
    (player/gpu.py `Target` in production; a plain texture's framebuffer in the harness)."""

    @property
    def framebuffer(self) -> int: ...

    @property
    def size(self) -> tuple[int, int]: ...


def target_size(size: tuple[int, int], turn: DisplayTurn) -> tuple[int, int]:
    """The target's (width, height) for a picture `size` = (width, height) as it hangs on a screen
    turned `turn` (module rule). ValueError("display_turn") for any other turn. Pure.

    The swap is the screen's own (contracts/display_turn.py `hanging`): a picture as it hangs is
    laid out the other way round on a screen hung a quarter turned, as the screen's mode is."""
    return hanging(size, turn)


GL_TEXTURE_EXTERNAL_OES: Final = 0x8D65     # OES_EGL_image_external, not in every PyOpenGL module

_EXTENSION = "// The source's sampler extension: _fragment writes it here.\n"
_SAMPLER = "SOURCE_SAMPLER"
# A target's memory rows run top-down from GL's row 0 (a framebuffer object, unlike a window), so
# gl_FragCoord is the target pixel as laid out (y down, centres at +0.5): `buffer_to_picture`'s
# point and the dither's pixel.
_FRAGMENT = """#version 300 es
""" + _EXTENSION + """precision highp float;
precision highp int;
out vec4 color;
""" + LOOK_GLSL + """
uniform SOURCE_SAMPLER media;
uniform int source_alpha;
// geometry.py `buffer_to_picture`, affine in the target's pixels: the picture's (u, v) at the
// target's origin and per pixel along x and y (the turn is in these three); and `fit_source_uv` of
// it, likewise.
uniform vec2 picture_origin;
uniform vec2 picture_per_x;
uniform vec2 picture_per_y;
uniform vec2 source_origin;
uniform vec2 source_per_x;
uniform vec2 source_per_y;
void main() {
    vec4 sampled = texture(media, source_origin+gl_FragCoord.x*source_per_x+gl_FragCoord.y*source_per_y);
    vec3 stored = look(sampled.rgb, picture_origin+gl_FragCoord.x*picture_per_x+gl_FragCoord.y*picture_per_y,
                       ivec2(gl_FragCoord.xy));
    // A picture that carries transparency is stored pre-multiplied (AR24); an opaque one at alpha 1.
    color = source_alpha == 1 ? vec4(clamp(stored, 0.0, 1.0)*sampled.a, sampled.a) : vec4(stored, 1.0);
}
"""


def _fragment(external: bool) -> str:
    """The fit pass's fragment shader for a decoder's frame (`external`) or a still."""
    return (_FRAGMENT
            .replace(_EXTENSION, "#extension GL_OES_EGL_image_external_essl3 : require\n"
                     "precision highp samplerExternalOES;\n" if external else "")
            .replace(_SAMPLER, "samplerExternalOES" if external else "sampler2D"))


def link_program(gl: Any, fragment: str) -> int:
    """One program of the whole-target triangle and `fragment`; FitFailed("gpu_error", log) when
    either does not compile or they do not link."""
    shaders: list[int] = []
    program = 0
    try:
        for source, kind in ((WHOLE_TARGET, gl.GL_VERTEX_SHADER), (fragment, gl.GL_FRAGMENT_SHADER)):
            shader = int(gl.glCreateShader(kind))
            shaders.append(shader)
            gl.glShaderSource(shader, source)
            gl.glCompileShader(shader)
            if not gl.glGetShaderiv(shader, gl.GL_COMPILE_STATUS):
                raise FitFailed("gpu_error", gl.glGetShaderInfoLog(shader))
        program = int(gl.glCreateProgram())
        for shader in shaders:
            gl.glAttachShader(program, shader)
        gl.glLinkProgram(program)
        if not gl.glGetProgramiv(program, gl.GL_LINK_STATUS):
            raise FitFailed("gpu_error", gl.glGetProgramInfoLog(program))
    except Exception as error:
        if program:
            gl.glDeleteProgram(program)
        if isinstance(error, FitFailed):
            raise
        raise FitFailed("gpu_error") from error
    finally:
        for shader in shaders:
            gl.glDeleteShader(shader)
    return program


def _picture_axes(size: tuple[int, int], turn: DisplayTurn) -> tuple[tuple[float, float], ...]:
    """`buffer_to_picture` on a `size` target as its origin and its steps per pixel along x and y:
    the map is affine (a quarter turn and a stretch), so three points state it."""
    width, height = size
    origin = buffer_to_picture(0, 0, size, turn)
    along_x, along_y = buffer_to_picture(width, 0, size, turn), buffer_to_picture(0, height, size, turn)
    return (origin, tuple((a - o) / width for a, o in zip(along_x, origin, strict=True)),
            tuple((a - o) / height for a, o in zip(along_y, origin, strict=True)))


@lru_cache(maxsize=16)
def _placing(size: tuple[int, int], turn: DisplayTurn, aspect: float, source_size: tuple[int, int],
             crop: PhotoCrop | None) -> tuple[tuple[str, tuple[float, float]], ...]:
    """`_FRAGMENT`'s vec2 uniforms by name: where a `size` target's pixels lie in the picture and in
    its source. Pure."""
    left, top = fit_source_uv(0, 0, aspect, source_size, crop)
    right, bottom = fit_source_uv(1, 1, aspect, source_size, crop)
    spans = right - left, bottom - top
    placed: list[tuple[str, tuple[float, float]]] = []
    for name, point, start in zip(("origin", "per_x", "per_y"), _picture_axes(size, turn),
                                  ((left, top), (0.0, 0.0), (0.0, 0.0)), strict=True):
        placed.append((f"picture_{name}", (point[0], point[1])))
        placed.append((f"source_{name}", (start[0] + point[0] * spans[0], start[1] + point[1] * spans[1])))
    return tuple(placed)


class FitPass:
    """The fit pass's programs on the current GL context (module rules)."""

    def __init__(self, gl: Any) -> None:
        """Link the still sources' program and the look's (player/look_textures.py) with `gl`,
        PyOpenGL's GLES 3 module or one like it. FitFailed("gpu_error") when one does not link.

        An external source's program is linked on its first draw (it needs
        OES_EGL_image_external_essl3, which a context without a decoder may lack)."""
        self._gl = gl
        self._programs: dict[bool, int] = {}
        self._placed: dict[int, tuple] = {}     # each program's placing uniforms as last set
        try:
            self._vertex_array = int(gl.glGenVertexArrays(1))
            self._looks = LookTextures(gl, lambda fragment: link_program(gl, fragment))
        except FitFailed:
            raise
        except Exception as error:
            raise FitFailed("gpu_error") from error
        self._program(False)

    def _program(self, external: bool) -> int:
        if external not in self._programs:
            self._programs[external] = link_program(self._gl, _fragment(external))
        return self._programs[external]

    def draw(self, request: FitRequest, target: DrawTarget) -> None:
        """Finish `request`'s picture into `target`, whose size must be `target_size(request.size,
        request.turn)` (ValueError("fit_target_size") otherwise), its look's textures first where one
        is out of date. Submits the draw; the caller flushes before the target goes to the screen.
        FitFailed("gpu_error") when GL reports an error."""
        size = target.size
        if tuple(size) != target_size(request.size, request.turn):
            raise ValueError("fit_target_size")
        source = request.source
        gl = self._gl
        try:
            look = self._looks.ready(Look(request.operations, request.lights, request.lut, source.encoding == "bt709"))
            program = self._program(source.external)
            self._bind(target, program)
            self._looks.bind(look, program)
            gl.glBindTexture(GL_TEXTURE_EXTERNAL_OES if source.external else gl.GL_TEXTURE_2D, source.texture)

            self._place(program, request, tuple(size))
            gl.glDrawArrays(gl.GL_TRIANGLES, 0, 3)
            if gl.glGetError() != gl.GL_NO_ERROR:
                raise FitFailed("gpu_error")
        except Exception as error:
            self._placed.clear()        # what was set is not known (module rule)
            self._looks.forget()
            if isinstance(error, FitFailed):
                raise
            raise FitFailed("gpu_error") from error

    def _place(self, program: int, request: FitRequest, size: tuple[int, int]) -> None:
        """The uniforms that place `request`'s picture on a `size` target in `program` (current), set
        when they are not what it holds (module rule)."""
        source = request.source
        placed = source.alpha, _placing(size, request.turn, request.aspect, source.size, request.crop)
        if self._placed.get(program) == placed:
            return
        gl = self._gl
        gl.glUniform1i(gl.glGetUniformLocation(program, "media"), 0)
        gl.glUniform1i(gl.glGetUniformLocation(program, "source_alpha"), int(source.alpha))
        for name, point in placed[1]:
            gl.glUniform2f(gl.glGetUniformLocation(program, name), *point)
        self._placed[program] = placed

    def _bind(self, target: DrawTarget, program: int) -> None:
        gl = self._gl
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, target.framebuffer)
        # Every pixel is drawn over: without this the GPU first loads the target's old picture.
        gl.glInvalidateFramebuffer(gl.GL_FRAMEBUFFER, 1, [gl.GL_COLOR_ATTACHMENT0])
        gl.glViewport(0, 0, *target.size)
        gl.glDisable(gl.GL_BLEND)
        gl.glBindVertexArray(self._vertex_array)
        gl.glUseProgram(program)

    def black(self, target: DrawTarget) -> None:
        """Fill `target` with opaque black: a black layer's picture."""
        gl = self._gl
        try:
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, target.framebuffer)
            gl.glViewport(0, 0, *target.size)
            gl.glClearColor(0.0, 0.0, 0.0, 1.0)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            failed = gl.glGetError() != gl.GL_NO_ERROR
        except Exception as error:
            raise FitFailed("gpu_error") from error
        if failed:
            raise FitFailed("gpu_error")

    def close(self) -> None:
        """Delete the programs and the look's textures."""
        gl = self._gl
        for program in self._programs.values():
            gl.glDeleteProgram(program)
        self._programs.clear()
        self._placed.clear()
        self._looks.close()
        if self._vertex_array:
            gl.glDeleteVertexArrays(1, [self._vertex_array])
            self._vertex_array = 0


__all__ = ["DrawTarget", "FitFailed", "FitPass", "FitRequest", "FitSource", "SourceEncoding", "link_program",
           "target_size"]
