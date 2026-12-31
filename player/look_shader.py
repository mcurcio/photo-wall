"""The look in GLSL (decision 0047): the programs that draw a look's three small textures
(player/look_textures.py) and the one function that reads them, `LOOK_GLSL`, shared by the fit pass
(player/fit_pass.py) and the pattern pass (player/pattern_pass.py).

A pixel of the look is: the picture's own encoded value, times the light map at that place, looked up
in the colour table, plus the dither. The picture keeps its full resolution; the light is smooth, so
its map is small; everything that is the same all over the picture is in the table.

    lit    = (start + (1 - start) x encoded) x light_map(place)
    stored = colour_table(lit) + dither

The map holds the room's light over the brightest there is (`FrameLights.brightest`), as a power, so
that multiplying by it dims the picture as light does. That is exact for paper whose reflectance is
such a power of `start + (1 - start) x encoded`; `print_curve` picks the power and the start that come
closest for the print's ink and the picture's encoding. The ink's black (`start`) goes in first
because light falls on it too; adding it after the light would turn the shadows grey.

Rules this module owns (one home each): the GLSL of the light, the paper and the Display's steps, and
the sizes and formats their textures are read at. Rules it does NOT own: the formulas
(player/geometry.py, the scalar model these are written from); when a texture is drawn again
(player/look_textures.py); where a pixel sits in its picture and which pixel the dither reads (each
pass's own).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final

from contracts.display_correction import TONE_KNOTS, TONE_MAX
from contracts.display_curve import DISPLAY_GAMMA
from contracts.frame_lighting import FRAME_LIGHTS_MAX
from contracts.lut import LUT_GRID
from contracts.node_frame import PictureOperations
from player.geometry import HIGHLIGHT_KNEE, LIGHT_KINDS, decode_channel

MAP_SIZE: Final = 256           # a light map's texels a side, over the whole picture: about 3 mm on a 43" Display
MAP_LIGHTS: Final = 4           # the lights one map holds, one a channel
TABLE_SIZE: Final = 17          # the colour table's points a side
POWERS: Final = (0.25, 0.5)     # the powers of light `print_curve` picks from
MID_TONE: Final = 0.4           # the encoded value where `print_curve` meets the print exactly

WHOLE_TARGET: Final = """#version 300 es
void main() {
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p*2.0-1.0, 0.0, 1.0);
}
"""
"""A vertex shader: one triangle over the whole target; a fragment works from gl_FragCoord alone."""

_HEAD = """#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
precision highp sampler3D;
out vec4 color;
"""

LOOK_GLSL: Final[str] = """
precision highp sampler2D;
precision highp sampler3D;
uniform sampler2D light_map;
uniform sampler3D colour_table;
uniform sampler2D dither_table;
uniform float ink_start;            // `PrintCurve`'s
uniform vec2 table_place;           // what puts a lit value at its place in the table: its scale, its offset
vec3 look(vec3 encoded, vec2 picture, ivec2 at) {
    vec3 lit = (encoded*(1.0-ink_start)+ink_start)*texture(light_map, picture).rgb;
    return texture(colour_table, lit*table_place.x+table_place.y).rgb
        +texelFetch(dither_table, at & 3, 0).r;
}
"""
"""`vec3 look(vec3 encoded, vec2 picture, ivec2 at)`: the picture's `encoded` value at its place
`picture` (0..1 across and down it as it hangs), as the value to store at the target's pixel `at`.
Its uniforms are player/look_textures.py `LookTextures.bind`'s."""

DISPLAY_GLSL: Final[str] = f"""
#define TONE_KNOTS {TONE_KNOTS}
const float DISPLAY_GAMMA = {DISPLAY_GAMMA!r};
uniform mat3 balance;               // the correction's colour matrix, each row by its white balance
uniform int tone_on;
uniform vec3 tone_knots[TONE_KNOTS];
uniform float contrast_slope;
uniform float gamma_exponent;
""" + """
vec3 srgb_encoded(vec3 value) {
    value = clamp(value, 0.0, 1.0);
    return mix(1.055*pow(value, vec3(1.0/2.4))-0.055, 12.92*value, lessThanEqual(value, vec3(0.0031308)));
}
vec3 srgb_decoded(vec3 value) {
    value = clamp(value, 0.0, 1.0);
    return mix(pow((value+0.055)/1.055, vec3(2.4)), value/12.92, lessThanEqual(value, vec3(0.04045)));
}
// contracts/display_curve.py: the display's own curve, not a picture's.
vec3 display_encoded(vec3 value) {
    return pow(clamp(value, 0.0, 1.0), vec3(1.0/DISPLAY_GAMMA));
}
vec3 display_decoded(vec3 value) {
    return pow(clamp(value, 0.0, 1.0), vec3(DISPLAY_GAMMA));
}
// contracts/display_correction.py `tone_at` on each channel: linear between TONE_KNOTS knots.
vec3 toned(vec3 value) {
    vec3 x = clamp(value, 0.0, 1.0)*float(TONE_KNOTS-1);
    ivec3 i = min(ivec3(x), ivec3(TONE_KNOTS-2));
    vec3 t = x-vec3(i);
    return vec3(mix(tone_knots[i.r].r, tone_knots[i.r+1].r, t.r),
                mix(tone_knots[i.g].g, tone_knots[i.g+1].g, t.g),
                mix(tone_knots[i.b].b, tone_knots[i.b+1].b, t.b));
}
// geometry.py `display_steps`: the correction's matrix and white balance, encode, contrast, gamma,
// clamp, tone.
vec3 display_steps(vec3 signal) {
    vec3 contrasted = (display_encoded(balance*signal)-0.5)*contrast_slope+0.5;
    vec3 adjusted = clamp(pow(max(contrasted, 0.0), vec3(gamma_exponent)), 0.0, 1.0);
    return tone_on == 1 ? toned(adjusted) : adjusted;
}
"""
"""`display_steps`, both curves' `_encoded` and `_decoded`; its uniforms are `display_uniforms`'."""

LIGHTS_FRAGMENT: Final[str] = _HEAD + "".join(
    f"#define LIGHT_{kind.upper()} {code}\n" for code, kind in enumerate(LIGHT_KINDS)) + f"""
#define MAP_LIGHTS {MAP_LIGHTS}
const float MAP_SIZE = {float(MAP_SIZE)!r};
""" + """
uniform vec2 mat_size;
uniform float mat_depth;
uniform int light_count;
uniform int light_kind[MAP_LIGHTS];
uniform vec2 light_toward[MAP_LIGHTS];
uniform vec2 light_band[MAP_LIGHTS];
uniform vec3 light_position[MAP_LIGHTS];
uniform vec2 light_beam[MAP_LIGHTS];
float texel() {                         // mm
    return max(mat_size.x, mat_size.y)/MAP_SIZE;
}
float smoothstep01(float t) {
    return t*t*(3.0-2.0*t);
}
// geometry.py `_edge_distance`: from m (mat space, mm) to the opening's edge along `toward`.
float edge_distance(vec2 m, vec2 toward) {
    float reach = 3.0e38;
    if (toward.x > 0.0) reach = min(reach, (mat_size.x-m.x)/toward.x);
    else if (toward.x < 0.0) reach = min(reach, m.x/-toward.x);
    if (toward.y > 0.0) reach = min(reach, (mat_size.y-m.y)/toward.y);
    else if (toward.y < 0.0) reach = min(reach, m.y/-toward.y);
    return max(reach, 0.0);
}
// geometry.py `_close_shape`: the inverse square with the angle onto the wall, times the cone.
float close_shape(int j, vec2 m) {
    vec3 place = light_position[j];
    vec3 aim = vec3(mat_size*0.5-place.xy, -place.z);
    vec3 ray = vec3(m-place.xy, -place.z);
    float d0 = length(aim);
    float d = length(ray);
    float phi = acos(clamp(dot(aim, ray)/(d0*d), -1.0, 1.0));
    vec2 beam = light_beam[j];          // half the inner and outer beam, radians
    // As `reached`: an edge sharper than a texel is drawn a texel wide.
    float width = max(beam.y-beam.x, texel()/d);
    float r = d0/d;
    return r*r*r*smoothstep01(clamp(((beam.x+beam.y)*0.5-phi)/width+0.5, 0.0, 1.0));
}
// geometry.py `_reached`: the share of light j the mat lets reach m. An edge sharper than a texel is
// drawn a texel wide, so the shadow is soft and never a staircase.
float reached(int j, vec2 m) {
    if (light_kind[j] == LIGHT_FAR) {
        vec2 band = light_band[j];      // (dark until, lit from), mm
        if (band.y <= 0.0) return 1.0;
        float middle = (band.x+band.y)*0.5;
        float width = max(band.y-band.x, texel());
        return smoothstep01(clamp((edge_distance(m, light_toward[j])-middle)/width+0.5, 0.0, 1.0));
    }
    vec3 place = light_position[j];
    vec2 foot = place.xy-m;
    float h = length(foot);
    if (h == 0.0) return 1.0;
    return clamp((edge_distance(m, foot/h)-mat_depth*h/place.z)/texel()+0.5, 0.0, 1.0);
}
void main() {
    vec2 m = gl_FragCoord.xy/MAP_SIZE*mat_size;
    vec4 shares = vec4(0.0);
    for (int j = 0; j < MAP_LIGHTS; j++) {
        if (j >= light_count) break;
        shares[j] = (light_kind[j] == LIGHT_CLOSE ? close_shape(j, m) : 1.0)*reached(j, m);
    }
    color = min(shares, 6.0e4);         // what a half float holds
}
"""
"""A map of up to MAP_LIGHTS far and close lights, one a channel: each one's share of its own light at
each place of the picture. Brightness and colour are not in it."""

SUM_MAPS: Final = -(-FRAME_LIGHTS_MAX // MAP_LIGHTS)
SUM_FRAGMENT: Final[str] = _HEAD + f"""
#define SUM_MAPS {SUM_MAPS}
uniform sampler2D maps[SUM_MAPS];
uniform int map_count;
uniform mat4x3 map_rgb[SUM_MAPS];   // each map's lights' colours, over the brightest there is
uniform vec3 even_rgb;              // the even lights' sum, likewise
uniform float light_power;
void main() {{
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec3 total = even_rgb;
""" + "".join(f"    if (map_count > {k}) total += map_rgb[{k}]*texelFetch(maps[{k}], at, 0);\n"
              for k in range(SUM_MAPS)) + """
    color = vec4(pow(clamp(total, 0.0, 1.0), vec3(light_power)), 1.0);
}
"""
"""The light map a frame reads: every light's map in its colour, and the even lights, added up."""

TABLE_FRAGMENT: Final[str] = _HEAD + f"""
const float TABLE_SIZE = {float(TABLE_SIZE)!r};
const float LUT_GRID = {float(LUT_GRID)!r};
const float HIGHLIGHT_KNEE = {HIGHLIGHT_KNEE!r};
""" + DISPLAY_GLSL + """
uniform int layer;                  // the table's blue
uniform int video;                  // the picture is BT.709 video, not sRGB
uniform float ink;                  // the ink's black, a share of the paper's white
uniform float light_power;          // `PrintCurve`'s
uniform float ink_start;
uniform float ink_point;            // the table's point `ink_start` lies on
uniform vec3 paper_white;           // the signal of white paper under the brightest light
uniform float panel_black;
uniform float peak;
uniform int lut_on;
uniform sampler3D lut;
// geometry.py `decode_channel` with video: BT.709's transfer to linear light.
vec3 video_decoded(vec3 value) {
    value = clamp(value, 0.0, 1.0);
    return mix(pow((value+0.099)/1.099, vec3(1.0/0.45)), value/4.5, lessThan(value, vec3(0.081)));
}
// geometry.py `lut_applied`: the paper profile's LUT, fully; the grid's points sit at texel centres.
vec3 lut_applied(vec3 value) {
    vec3 encoded = srgb_encoded(value);
    return srgb_decoded(texture(lut, encoded*((LUT_GRID-1.0)/LUT_GRID)+0.5/LUT_GRID).rgb);
}
// geometry.py `highlight_rolled`: the whole pixel scaled by its largest channel's `rolled_off`.
vec3 highlight_rolled(vec3 signal) {
    float largest = max(signal.r, max(signal.g, signal.b));
    if (peak <= 1.0 || largest <= HIGHLIGHT_KNEE) return signal;
    float w = (peak-HIGHLIGHT_KNEE)/(1.0-HIGHLIGHT_KNEE);
    float t = (min(largest, peak)-HIGHLIGHT_KNEE)/(1.0-HIGHLIGHT_KNEE);
    return signal*((HIGHLIGHT_KNEE+(1.0-HIGHLIGHT_KNEE)*t*(1.0+t/(w*w))/(1.0+t))/largest);
}
void main() {
    vec3 place = vec3(floor(gl_FragCoord.xy), float(layer));
    vec3 lit = max(1.0-(TABLE_SIZE-1.0-place)*(1.0-ink_start)/(TABLE_SIZE-1.0-ink_point), 0.0);
    // What `look` multiplied, undone at full light: the picture, and below the ink's own black the ink
    // under less light.
    vec3 encoded = max(lit-ink_start, 0.0)/(1.0-ink_start);
    vec3 photo = video == 1 ? video_decoded(encoded) : srgb_decoded(encoded);
    if (lut_on == 1) photo = lut_applied(photo);
    vec3 paper = ink*pow(min(lit/ink_start, 1.0), vec3(1.0/light_power))+(1.0-ink)*photo;
    vec3 signal = max((paper*paper_white-panel_black)/(1.0-panel_black), 0.0);
    color = vec4(display_steps(highlight_rolled(signal)), 1.0);
}
"""
"""One `layer` of the colour table: a printed picture under the brightest light, as the value the
Display is given (player/geometry.py `final_pixel`'s steps)."""


@dataclass(frozen=True)
class PrintCurve:
    """How one ink and one encoding are read through the light map and the colour table: the `power`
    of light the map holds, the `start` of the ink's black, and the table's `point` for it. White is
    the last point, so both ends are exact: the display's curve is steepest at black, which between
    two points would be drawn off its colour."""
    power: float
    start: float
    point: int

    @property
    def place(self) -> tuple[float, float]:
        """`LOOK_GLSL`'s table_place: the scale and offset that take `start` to the middle of texel
        `point` and 1 to the middle of the last."""
        scale = (TABLE_SIZE - 1 - self.point) / (1 - self.start) / TABLE_SIZE
        return scale, (TABLE_SIZE - .5) / TABLE_SIZE - scale


@lru_cache(maxsize=64)
def print_curve(ink: float, video: bool) -> PrintCurve:
    """The curve for `ink` (the ink's black, a share of the paper's white) and the picture's encoding:
    (start + (1 - start) e) ^ (1 / power) with start = ink ^ power meets the print's reflectance,
    ink + (1 - ink) decode(e), at black and white, and `power` (within POWERS) is where it does at
    MID_TONE too, by halving. Pure."""
    middle = ink + (1 - ink) * decode_channel(MID_TONE, video)
    low, high = POWERS
    for _ in range(30):
        power = (low + high) / 2
        start = ink ** power
        if (start + (1 - start) * MID_TONE) ** (1 / power) > middle:
            high = power
        else:
            low = power
    power = (low + high) / 2
    start = ink ** power
    # Rounded up, so that no light at all (0) is still inside the table.
    return PrintCurve(power, start, max(1, math.ceil(start * (TABLE_SIZE - 1))))


def display_uniforms(gl: Any, program: int, operations: PictureOperations) -> None:
    """Set `DISPLAY_GLSL`'s uniforms in `program` (current) for `operations`."""
    def uniform(name: str) -> int:
        return gl.glGetUniformLocation(program, name)

    correction = operations.correction
    # GLSL's mat3 is column-major; the contract's matrix is row-major, so it goes transposed.
    gl.glUniformMatrix3fv(uniform("balance"), 1, gl.GL_TRUE, [
        value * operations.rgb_multipliers[index // 3] for index, value in enumerate(correction.matrix)])
    gl.glUniform1i(uniform("tone_on"), 0 if correction.tone_is_identity else 1)
    gl.glUniform3fv(uniform("tone_knots"), TONE_KNOTS,
                    [knot / TONE_MAX for k in range(TONE_KNOTS) for knot in (c[k] for c in correction.tone)])
    gl.glUniform1f(uniform("contrast_slope"), operations.contrast_slope)
    gl.glUniform1f(uniform("gamma_exponent"), operations.gamma_exponent)


__all__ = [
    "DISPLAY_GLSL", "LIGHTS_FRAGMENT", "LOOK_GLSL", "MAP_LIGHTS", "MAP_SIZE", "SUM_FRAGMENT",
    "POWERS", "SUM_MAPS", "TABLE_FRAGMENT", "TABLE_SIZE", "WHOLE_TARGET", "PrintCurve",
    "display_uniforms", "print_curve",
]
