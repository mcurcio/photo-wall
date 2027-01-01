"""Render redesign S1, bead B4 (run ledger .claude/runs/render-planes/s1-page.md): the fit pass's
pixels equal player/geometry.py's scalar reference on software GL.

Run only inside the display harness container (scripts/run_display_harness.py), with `player` and
`contracts` mounted read-only at /repo and `tests` at /smoke. It draws on the harnesses' one EGL
surfaceless GLES 3 context on Mesa's software GL (tests/harness_device.py `context`), drives the real
`player.fit_pass.FitPass` into plain texture framebuffers and reads each target back
(harness_device.py `read_rgba`: a framebuffer object's row 0 is its memory's first row, the
target's top). The
picture is a 64x48 RGBA image of four flat quadrants (red, green, blue, white), uploaded here.

The reference of target pixel (x, y): (u, v) = `buffer_to_picture` at its centre, the source point
`fit_source_uv`, the quadrant's colour there, `decode_channel`, then `final_pixel` inside, with the
Frame's `picture_lights`, (u, v) as the picture's point for the lights and the pattern, the LUT and
`dither_at` (x, y); pre-multiplied by the source's alpha when it carries one. Samples within 1.5
source pixels of a quadrant's edge are skipped (the GPU's filter mixes there). The look is
close to the reference, not equal to it (decision 0047), so these cases are lit evenly and held
within EVENLY_LIT levels, and cases 14 to 19 say how close it is under other light.

1. turn_<0|90|270>_matches_the_reference: the quadrants on a 4:3 Frame (128 x 96 as it hangs) with
   non-neutral operations, two washes and a channel-turning LUT; at 90
   and 270 the target is 96 x 128 and its top-left pixel shows the picture's top-right (90) or
   bottom-left (270) quadrant, as the reference puts them.
2. crop_offset_<0|1>_shows_the_photos_<left|right>_edge: a 9:16 Frame (45 x 80) keeps the left
   quadrants (red, blue) at offset 0 and the right ones (green, white) at offset 1.
3. transparency_is_stored_pre_multiplied: the quadrants at alpha 128 write the reference's values
   times 128/255 and alpha 128.
4. black_is_opaque_black: `black` over a drawn target writes (0, 0, 0, 255) everywhere.
5. bt709_is_decoded_as_video: a 2D source marked bt709 equals the reference decoded as video.
6. a_wrong_target_size_is_refused: a target the size of the unturned picture at 90 degrees is
   ValueError("fit_target_size") and nothing is drawn.
7. both_passes_carry_the_one_look: the fit pass's linked program and the pattern pass's each hold
   LOOK_GLSL verbatim.

The new path's device and decode on the same libraries the Pi runs (the container's Debian
PyOpenGL and GStreamer 1.26; the GBM targets and the hardware decoder have no CI and are the Pi
tracer's):
8. textures_are_deleted_through_gles3: player/gpu.py `delete_textures` deletes two textures on
   PyOpenGL's GLES3 (its glDeleteTextures takes GLES's (n, textures)).
9. a_still_decodes_on_gstreamer: player/decode.py `StillDecode` decodes an opaque and a
   transparent PNG (the quadrants, written here) to their RGBA pixels and alpha flag, through
   GStreamer 1.26's caps structures, its whole picture as its region (cut and scaled by nothing).

The pattern pass (render redesign S3, bead B2: run ledger .claude/runs/render-planes/s3-page.md),
the real `player.pattern_pass.PatternPass` into the whole screen's target: a 64 x 48 screen with
a 16:9 Frame placed 32 x 18 at (16, 15). The reference of target pixel (x, y) is the pass's module
docstring's chain: `buffer_to_picture` over the screen, `placement_uv`, then `final_pixel` (the
grid's photo `commissioning_grid`), `dither_at` (x, y). Every pixel inside the placement is held to
it within one level, except where the reference changes within PATTERN_EDGE pixels of the centre
(a ramp step, a cell, a grid line, a board texel or a QR module's edge: float rounding may fall
either side); every pixel outside is exactly opaque black.
10. pattern_<name>_turn_<0|90>_matches_the_reference: White (non-neutral operations, the LUT bound
   and unread), Grey ramp, Black level, both calibration targets with the QR of a fixed TargetCode
   and with none (the two differ), and the commissioning grid (held to EVENLY_LIT, or through the
   LUT to GRID_THROUGH_THE_LUT); at 90 the target is 48 x 64. The measuring patches (decision 0041): Patch raw and Patch at one
   level, the opening flat.
11. a_pattern_target_needs_its_board: ValueError("board"), nothing drawn.
12. a_wrong_pattern_target_size_is_refused: the unturned screen's target at 90 is
   ValueError("pattern_target_size"), nothing drawn.
13. the_correction_matches_the_reference: the Grey ramp through a non-identity correction (decision
   0041: the colour matrix first, the tone curves last) is held to the reference, and differs from
   the uncorrected ramp.
13b. a_reference_picture_is_its_own_codes: every whole code a drawing can hold, exactly, with everything adjusted.

The look (decision 0047, player/look_textures.py):
14. look_<scene>_is_close_to_the_reference: flat pictures of COLOURS under each scene's lights, one
   to sixteen of them, a non-identity correction, a paper profile's LUT and the quarter turns.
15. a_light_that_changes_is_right_in_the_same_frame, for the least drawing.
16. light_falls_smoothly: no band and no ripple where the light map is enlarged.
17. a_mat_casts_its_shadow, where the light puts it.
18. a_dark_room_is_the_panels_black.
19. every_look_is_given_back: no texture or framebuffer is left or piles up.
"""
import dataclasses
import math
import sys
import time
import zlib
from pathlib import Path

sys.path[:0] = ["/repo", "/smoke"]
from harness_device import context, read_rgba, texture_framebuffer  # noqa: E402

gl = context()      # before any player import: PyOpenGL resolves on it

from contracts.calibration_target import TargetCode  # noqa: E402
from contracts.display_correction import TONE_KNOTS, TONE_MAX, DisplayCorrection  # noqa: E402
from contracts.drawing import Fill, fine  # noqa: E402
from contracts.drawing import flat as flat_box  # noqa: E402
from contracts.frame_fit import Placement  # noqa: E402
from contracts.frame_lighting import (  # noqa: E402
    AT_FULL,
    CloseLight,
    FarLight,
    FrameLighting,
    Paper,
    WashLight,
)
from contracts.lut import LUT_BYTES, LUT_GRID, lut_offset  # noqa: E402
from contracts.models import PhotoCrop  # noqa: E402
from contracts.node_frame import PictureOperations  # noqa: E402
from contracts.node_picture import DisplayLight  # noqa: E402
from contracts.room_light import (  # noqa: E402
    Dimmer,
    FixedEntry,
    KelvinColour,
    ReportedEntry,
    RoomLightsDocument,
)
from contracts.tuning import PATCH_PATTERNS, TARGET_PATTERNS, TestPattern  # noqa: E402
from player.calibration_target import target_modules  # noqa: E402
from player.fit_pass import FitFailed, FitPass, FitRequest, FitSource, target_size  # noqa: E402
from player.geometry import (  # noqa: E402
    buffer_to_picture,
    commissioning_grid,
    decode_channel,
    final_pixel,
    fit_source_uv,
    picture_board,
    picture_lights,
    placement_uv,
)
from player.look_shader import LOOK_GLSL, MAP_SIZE, TABLE_SIZE  # noqa: E402
from player.pattern_pass import PatternPass, PatternRequest  # noqa: E402

WIDTH, HEIGHT = 64, 48                      # the picture
QUADRANTS = ((255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255))
ONE_LEVEL = 255 / 256                       # one level of 256, in 8-bit codes
EVENLY_LIT = 3 * ONE_LEVEL                  # what the colour table may be off by under even light
EDGE = 1.5                                  # source pixels skipped either side of a quadrant's edge
STEP = 3                                    # target pixels between samples
OPERATIONS = PictureOperations("screen", 3, (.9, .95, 1.0), .8, 24 / 22, DisplayLight(250, .01))
LANDSCAPE = Placement(0, 0, 1600, 1200)     # the Frame's placement, 4:3
PORTRAIT = Placement(0, 0, 900, 1600)       # 9:16


def size_mm(placement: Placement) -> tuple[float, float]:
    """A 20" picture of `placement`'s shape, mm (its Display's share; contracts/models.py frame_size_mm)."""
    across = 20 * 25.4 / math.hypot(placement.width, placement.height)
    return placement.width * across, placement.height * across
LIGHTING = FrameLighting(mat_depth_mm=8, paper=Paper(whiteness=0.9, ink_density=1.8), lights=(
    WashLight(light="room", lux=200, reference=AT_FULL),
    FarLight(light="lamp", lux=600, reference=AT_FULL, from_degrees=20, steep_degrees=30, softness_degrees=20)))
EVEN = FrameLighting(mat_depth_mm=8, paper=Paper(whiteness=0.9, ink_density=1.8), lights=(
    WashLight(light="room", lux=150, reference=AT_FULL), WashLight(light="lamp", lux=90, reference=AT_FULL)))
ROOM = RoomLightsDocument(change=1, lights={
    "room": FixedEntry(colour=KelvinColour(kelvin=6500)), "lamp": FixedEntry(colour=KelvinColour(kelvin=3000))})


def turning_table() -> bytes:
    """contracts/lut.py's layout: grid point (r, g, b) holds a colour of all three, channels turned
    (r -> g, g -> b, b -> r) and lifted off black, so the LUT step changes every quadrant."""
    body = bytearray(LUT_BYTES)
    top = LUT_GRID - 1
    for r in range(LUT_GRID):
        for g in range(LUT_GRID):
            for b in range(LUT_GRID):
                offset = lut_offset(r, g, b)
                body[offset:offset + 3] = bytes((round(255 * (.2 + .6 * b / top)), round(255 * (.1 + .8 * r / top)),
                                                 round(255 * (.3 + .5 * g / top))))
    return bytes(body)


LUT = turning_table()


class PlainTarget:
    """A DrawTarget: an RGBA8 texture's framebuffer, `size` as laid out."""

    def __init__(self, size: tuple[int, int]):
        self.size = size
        self.texture, self.framebuffer = texture_framebuffer(gl, size)
        gl.glClearColor(.5, .25, .75, 1.0)          # anything but the answer
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)

    def read(self) -> bytes:
        """The target's RGBA bytes, its top row first."""
        return read_rgba(gl, self.framebuffer, self.size)

    def free(self) -> None:
        gl.glDeleteFramebuffers(1, [self.framebuffer])
        gl.glDeleteTextures(1, [self.texture])


def quadrant(x: int, y: int) -> tuple[int, int, int]:
    return QUADRANTS[(x >= WIDTH // 2) + 2 * (y >= HEIGHT // 2)]


def source(alpha: int = 255) -> int:
    """The quadrants as a GL_TEXTURE_2D RGBA8 (straight alpha `alpha`), its top row first."""
    data = b"".join(bytes((*quadrant(x, y), alpha)) for y in range(HEIGHT) for x in range(WIDTH))
    texture = int(gl.glGenTextures(1))
    gl.glActiveTexture(gl.GL_TEXTURE0)
    gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
    for parameter, value in ((gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR), (gl.GL_TEXTURE_MAG_FILTER, gl.GL_LINEAR),
                             (gl.GL_TEXTURE_WRAP_S, gl.GL_CLAMP_TO_EDGE), (gl.GL_TEXTURE_WRAP_T, gl.GL_CLAMP_TO_EDGE)):
        gl.glTexParameteri(gl.GL_TEXTURE_2D, parameter, value)
    gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
    gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA8, WIDTH, HEIGHT, 0, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)
    return texture


def request(texture: int, *, turn=0, placement=LANDSCAPE, size=(128, 96), crop=None,
            encoding="srgb", alpha=False, lut=LUT) -> FitRequest:
    return FitRequest(source=FitSource(texture, False, (WIDTH, HEIGHT), encoding, alpha), crop=crop,
                      aspect=placement.aspect, size=size, turn=turn,
                      operations=OPERATIONS, lights=picture_lights(EVEN, ROOM, size_mm(placement), OPERATIONS.light),
                      lut=lut)


def reference(fit: FitRequest, size: tuple[int, int], x: int, y: int, source_alpha: int = 255):
    """The scalar reference of target pixel (x, y) (module docstring); None near a quadrant's edge."""
    u, v = buffer_to_picture(x + .5, y + .5, size, fit.turn)
    s, t = fit_source_uv(u, v, fit.aspect, fit.source.size, fit.crop)
    column, row = s * WIDTH, t * HEIGHT
    if abs(column - WIDTH / 2) < EDGE or abs(row - HEIGHT / 2) < EDGE:
        return None
    colour = quadrant(min(WIDTH - 1, int(column)), min(HEIGHT - 1, int(row)))
    linear = tuple(decode_channel(c / 255, fit.source.encoding == "bt709") for c in colour)
    pixel = final_pixel(linear, fit.operations, inside=True, lights=fit.lights, x=u, y=v, lut=fit.lut,
                        opening_uv=(u, v), dither_at=(x, y))
    if not fit.source.alpha:
        return pixel
    share = source_alpha / 255
    return (*(value * share for value in pixel[:3]), share)


def drawn(fit: FitRequest) -> tuple[PlainTarget, bytes]:
    target = PlainTarget(target_size(fit.size, fit.turn))
    PASS.draw(fit, target)
    return target, target.read()


def at(data: bytes, size: tuple[int, int], x: int, y: int) -> tuple[int, ...]:
    offset = (y * size[0] + x) * 4
    return tuple(data[offset:offset + 4])


def compare(fit: FitRequest, source_alpha: int = 255) -> int:
    """Draw `fit` and hold every sample to the reference; the
    count compared."""
    target, data = drawn(fit)
    try:
        count = 0
        width, height = target.size
        for y in range(1, height, STEP):
            for x in range(1, width, STEP):
                expected = reference(fit, target.size, x, y, source_alpha)
                if expected is None:
                    continue
                actual = at(data, target.size, x, y)
                error = max(abs(a - e * 255) for a, e in zip(actual, expected, strict=True))
                assert error <= EVENLY_LIT, ("pixel", fit.turn, x, y, actual, [round(e * 255, 3) for e in expected])
                count += 1
        assert count > width * height / STEP ** 2 / 2, ("too_few_samples", count)
        return count
    finally:
        target.free()


def shown_quadrant(fit: FitRequest, x: int, y: int) -> int:
    """Which quadrant (0 to 3) the reference shows at target pixel (x, y)."""
    size = target_size(fit.size, fit.turn)
    s, t = fit_source_uv(*buffer_to_picture(x + .5, y + .5, size, fit.turn), fit.aspect, fit.source.size, fit.crop)
    return (s >= .5) + 2 * (t >= .5)


def turn_matches_the_reference(turn: int, top_left: int):
    def case() -> None:
        fit = request(PHOTO, turn=turn)
        width, height = target_size(fit.size, fit.turn)
        assert (width, height) == ((128, 96) if turn % 180 == 0 else (96, 128)), (turn, width, height)
        assert shown_quadrant(fit, 2, 2) == top_left, ("reference_top_left", turn)
        print(f"  turn {turn}: {compare(fit)} samples", flush=True)
    case.__name__ = f"turn_{turn}_matches_the_reference"
    return case


def crop_offset_shows_the_photos_edge(offset: int, quadrants: set[int]):
    def case() -> None:
        fit = request(PHOTO, placement=PORTRAIT, size=(45, 80), crop=PhotoCrop(offset=offset))
        compare(fit)
        size = target_size(fit.size, fit.turn)
        target, data = drawn(fit)
        target.free()
        looked = {quadrant_of(at(data, size, x, y), fit, size, x, y) for y in range(2, 80, 4) for x in range(2, 45, 4)}
        assert looked - {None} == quadrants, ("crop", offset, looked)
    case.__name__ = f"crop_offset_{offset}_shows_the_photos_{'left' if offset == 0 else 'right'}_edge"
    return case


def quadrant_of(actual, fit: FitRequest, size, x: int, y: int) -> int | None:
    """The quadrant whose reference colour the drawn pixel is (None near an edge)."""
    if reference(fit, size, x, y) is None:
        return None
    u, v = buffer_to_picture(x + .5, y + .5, size, fit.turn)
    for index, colour in enumerate(QUADRANTS):
        linear = tuple(decode_channel(c / 255) for c in colour)
        expected = final_pixel(linear, fit.operations, inside=True, lights=fit.lights, x=u, y=v, lut=fit.lut,
                               dither_at=(x, y))
        if max(abs(a - e * 255) for a, e in zip(actual, expected, strict=True)) <= EVENLY_LIT:
            return index
    raise AssertionError(("no_quadrant", x, y, actual))


def transparency_is_stored_pre_multiplied() -> None:
    texture = source(alpha=128)
    try:
        fit = request(texture, alpha=True)
        compare(fit, source_alpha=128)
        target, data = drawn(fit)
        target.free()
        assert {data[offset + 3] for offset in range(0, len(data), 4)} == {128}, "alpha"
    finally:
        gl.glDeleteTextures(1, [texture])


def black_is_opaque_black() -> None:
    fit = request(PHOTO)
    target, _ = drawn(fit)
    try:
        PASS.black(target)
        data = target.read()
        assert set(data[i:i + 4] for i in range(0, len(data), 4)) == {bytes((0, 0, 0, 255))}, "black"
    finally:
        target.free()


def bt709_is_decoded_as_video() -> None:
    srgb = request(PHOTO, lut=None)
    video = request(PHOTO, encoding="bt709", lut=None)
    compare(video)
    pictures = []
    for fit in (srgb, video):
        target, data = drawn(fit)
        target.free()
        pictures.append(data)
    assert pictures[0] != pictures[1], "the encoding changes nothing"


def a_wrong_target_size_is_refused() -> None:
    fit = request(PHOTO, turn=90)
    target = PlainTarget((128, 96))
    try:
        before = target.read()
        try:
            PASS.draw(fit, target)
        except ValueError as error:
            assert error.args == ("fit_target_size",), error.args
        else:
            raise AssertionError("drawn into a target of the wrong size")
        assert target.read() == before, "drew before refusing"
    finally:
        target.free()


def sources_of(program: int) -> list[bytes]:
    return [gl.glGetShaderSource(int(shader)) for shader in gl.glGetAttachedShaders(program)]


def both_passes_carry_the_one_look() -> None:
    look = LOOK_GLSL.encode()
    for name, program in (("fit", PASS._programs[False]), ("pattern", PATTERNS._program)):
        assert any(look in text for text in sources_of(program)), ("pass_without_look", name)


def textures_are_deleted_through_gles3() -> None:
    from player.gpu import delete_textures

    names = [int(gl.glGenTextures(1)) for _ in range(2)]
    for name in names:                  # a name is a texture once bound
        gl.glBindTexture(gl.GL_TEXTURE_2D, name)
    gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
    assert all(gl.glIsTexture(name) for name in names), "textures_made"
    delete_textures(gl, *names)
    assert not any(gl.glIsTexture(name) for name in names), "textures_kept"


def png(path: Path, alpha: int | None) -> None:
    """The quadrants as an 8-bit PNG: RGB, or RGBA at `alpha`."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    channels = 3 if alpha is None else 4
    rows = b"".join(b"\x00" + b"".join(bytes(quadrant(x, y)) + (b"" if alpha is None else bytes((alpha,)))
                                       for x in range(WIDTH)) for y in range(HEIGHT))
    header = WIDTH.to_bytes(4, "big") + HEIGHT.to_bytes(4, "big") + bytes((8, 2 if channels == 3 else 6, 0, 0, 0))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows))
                     + chunk(b"IEND", b""))


def a_still_decodes_on_gstreamer() -> None:
    from player.decode import STILL_TIMEOUT, StillDecode, StillRegion

    for alpha in (None, 200):
        path = Path(f"/tmp/pw-still-{alpha}.png")
        png(path, alpha)
        decode = StillDecode(path, StillRegion((WIDTH, HEIGHT), (0, 0, WIDTH, HEIGHT), (WIDTH, HEIGHT)))
        end = time.monotonic() + STILL_TIMEOUT + 1
        while (result := decode.result()) == "pending" and time.monotonic() < end:
            time.sleep(0.01)
        assert decode.result() == "failed", "a decoded still is handed over once and not kept"
        decode.close()
        assert result not in ("pending", "failed"), ("still", alpha, result)
        assert result.size == (WIDTH, HEIGHT) and result.alpha == (alpha is not None), (result.size, result.alpha)
        for x, y in ((8, 8), (56, 8), (8, 40), (56, 40)):
            offset = y * result.stride + x * 4
            wanted = (*quadrant(x, y), 255 if alpha is None else alpha)
            assert tuple(result.pixels[offset:offset + 4]) == wanted, (alpha, x, y, result.pixels[offset:offset + 4])


# -- The pattern pass (cases 10-12) ----------------------------------------------------------------

SCREEN = (64, 48)
PLACEMENT = Placement(16, 15, 32, 18)
WIDE_MM = (597.7, 336.2)                    # a 27" 16:9 picture, as the placement's shape
PATTERN_EDGE = 0.002                        # target pixels either side of a sample's centre
GRID_THROUGH_THE_LUT = 4 * ONE_LEVEL        # the slate lies between the LUT's points and the table's
TARGET_CODE = TargetCode("10000000abcd1234", "screen", 3)
MODULES = target_modules(TARGET_CODE)


def pattern_request(pattern: TestPattern | None, *, turn=0, lut=None, modules=None, level=None,
                    drawing=None) -> PatternRequest:
    board = picture_board(PLACEMENT, modules) if pattern in TARGET_PATTERNS else None
    return PatternRequest(size=SCREEN, placement=PLACEMENT, turn=turn,
                          operations=dataclasses.replace(OPERATIONS, test_pattern=pattern, test_level=level, drawing=drawing),
                          lights=picture_lights(EVEN, ROOM, WIDE_MM, OPERATIONS.light), lut=lut, board=board)


def pattern_reference(request: PatternRequest, size: tuple[int, int], x: int, y: int, dx=0.0, dy=0.0):
    """The scalar reference of target pixel (x, y) (module docstring), its point moved (dx, dy);
    None outside the placement."""
    point = buffer_to_picture(x + .5 + dx, y + .5 + dy, size, request.turn)
    screen_at = tuple(int(share * side) for share, side in zip(point, request.size, strict=True))
    uv = placement_uv(*point, request.placement, request.size)
    if request.operations.test_pattern is TestPattern.DRAWING:
        return final_pixel((0.0, 0.0, 0.0), request.operations, inside=uv is not None, lights=None, x=0, y=0,
                           dither_at=(x, y), screen_at=screen_at)
    if uv is None:
        return None
    pattern = request.operations.test_pattern
    photo = commissioning_grid(*uv) if pattern is None else (0.0, 0.0, 0.0)
    return final_pixel(photo, request.operations, inside=True, lights=request.lights, x=uv[0], y=uv[1],
                       lut=request.lut, opening_uv=uv, board=request.board, dither_at=(x, y))


def pattern_drawn(request: PatternRequest) -> tuple[tuple[int, int], bytes]:
    target = PlainTarget(target_size(request.size, request.turn))
    try:
        PATTERNS.draw(request, target)
        return target.size, target.read()
    finally:
        target.free()


def pattern_compare(request: PatternRequest, tolerance: float = ONE_LEVEL) -> bytes:
    """Draw `request` and hold every pixel to the reference within `tolerance` codes (module
    docstring); the drawn bytes."""
    size, data = pattern_drawn(request)
    width, height = size
    inside = compared = 0
    for y in range(height):
        for x in range(width):
            actual = at(data, size, x, y)
            expected = pattern_reference(request, size, x, y)
            if expected is None:
                assert actual == (0, 0, 0, 255), ("outside", request.turn, x, y, actual)
                continue
            inside += 1
            near = [pattern_reference(request, size, x, y, dx, dy)
                    for dx, dy in ((PATTERN_EDGE, 0), (-PATTERN_EDGE, 0), (0, PATTERN_EDGE), (0, -PATTERN_EDGE))]
            if any(max(abs(a - b) for a, b in zip(other, expected, strict=True)) * 255 > .5 for other in near):
                continue
            error = max(abs(a - e * 255) for a, e in zip(actual, expected, strict=True))
            assert error <= tolerance, ("pixel", request.turn, x, y, actual, [round(e * 255, 3) for e in expected])
            compared += 1
    drawn = request.operations.test_pattern is TestPattern.DRAWING      # anywhere on the screen
    assert inside == (width * height if drawn else PLACEMENT.width * PLACEMENT.height), ("placement", inside)
    assert compared > inside * 3 / 4, ("too_few_samples", compared)
    return data


def pattern_matches_the_reference(name: str, pattern: TestPattern | None, turn: int, tolerance=ONE_LEVEL,
                                  **options):
    def case() -> None:
        assert target_size(SCREEN, turn) == ((64, 48) if turn == 0 else (48, 64)), turn
        drawn = pattern_compare(pattern_request(pattern, turn=turn, **options), tolerance)
        if pattern in TARGET_PATTERNS:      # the QR's modules reach the screen
            uncoded = pattern_compare(pattern_request(pattern, turn=turn, lut=options.get("lut")))
            assert uncoded != drawn, ("the code changes nothing", name)
        if pattern not in PATCH_PATTERNS:   # a patch is flat by design
            assert len({drawn[i:i + 4] for i in range(0, len(drawn), 4)}) > 2, ("flat", name)
    case.__name__ = f"pattern_{name}_turn_{turn}_matches_the_reference"
    return case


# A non-identity correction (decision 0041): a lifted, per-channel tone curve and a near-identity
# matrix, each row summing to 1.
CORRECTION = DisplayCorrection(
    tone=tuple(tuple(min(TONE_MAX, round(TONE_MAX * (k / (TONE_KNOTS - 1)) ** power)) for k in range(TONE_KNOTS))
               for power in (0.9, 1.0, 1.15)),
    matrix=(0.9, 0.08, 0.02, 0.03, 0.95, 0.02, 0.0, 0.05, 0.95))


def the_correction_matches_the_reference() -> None:
    """The grey ramp through a non-identity correction equals `display_steps`' tone and matrix, and
    differs from the uncorrected ramp."""
    request = pattern_request(TestPattern.GREY_RAMP)
    corrected = dataclasses.replace(request, operations=dataclasses.replace(request.operations, correction=CORRECTION))
    assert pattern_compare(corrected) != pattern_compare(request), "the correction changes nothing"


def a_reference_picture_is_its_own_codes() -> None:
    """Every whole 8-bit code of a drawing, in each channel, comes out as it is, whatever Photo Wall's settings,
    correction and lights are: the TV's own settings are set against such codes alone (docs/setup-requirements.md D2;
    tests/test_frame_setup_flow.py holds that the pictures use no other)."""
    for first in range(0, 256, 32):
        codes = [(code, 255 - code, 7 * code % 256) for code in range(first, first + 32)]
        places = [(8 * (k % 8), 8 * (k // 8)) for k in range(len(codes))]       # 8 pixels square: each place of the dither
        drawing = tuple(flat_box(x, y, 8, 8, tuple(code / 255 for code in colour))
                        for (x, y), colour in zip(places, codes, strict=True))
        request = dataclasses.replace(pattern_request(TestPattern.DRAWING, drawing=drawing), placement=Placement(0, 0, *SCREEN))
        for operations in (request.operations, dataclasses.replace(
                request.operations, rgb_multipliers=(.5, .8, 1.0), contrast_slope=1.5, gamma_exponent=26 / 22, correction=CORRECTION)):
            size, data = pattern_drawn(dataclasses.replace(request, operations=operations))
            for (left, top), colour in zip(places, codes, strict=True):
                for x in range(left, left + 8):
                    for y in range(top, top + 8):
                        assert at(data, size, x, y) == (*colour, 255), ("reference", x, y, at(data, size, x, y), colour)


def pattern_refused(request: PatternRequest, size: tuple[int, int], reason: str) -> None:
    target = PlainTarget(size)
    try:
        before = target.read()
        try:
            PATTERNS.draw(request, target)
        except ValueError as error:
            assert error.args == (reason,), error.args
        else:
            raise AssertionError(("drawn", reason))
        assert target.read() == before, ("drew before refusing", reason)
    finally:
        target.free()


def a_pattern_target_needs_its_board() -> None:
    request = dataclasses.replace(pattern_request(TestPattern.TARGET_PRE_SOFTWARE), board=None)
    pattern_refused(request, SCREEN, "board")


def a_wrong_pattern_target_size_is_refused() -> None:
    pattern_refused(pattern_request(TestPattern.WHITE, turn=90), SCREEN, "pattern_target_size")


PATTERN_CASES = tuple(
    pattern_matches_the_reference(name, pattern, turn, **options)
    for turn in (0, 90)
    for name, pattern, options in (
        ("white", TestPattern.WHITE, {"lut": LUT}),
        ("grey_ramp", TestPattern.GREY_RAMP, {}),
        ("black_level", TestPattern.BLACK_LEVEL, {}),
        ("target_pre_software", TestPattern.TARGET_PRE_SOFTWARE, {"modules": MODULES}),
        ("target_post_software", TestPattern.TARGET_POST_SOFTWARE, {"modules": MODULES}),
        ("commissioning_grid", None, {"tolerance": EVENLY_LIT}),
        ("patch_raw", TestPattern.PATCH_RAW, {"level": (200, 64, 3)}),
        ("patch", TestPattern.PATCH, {"level": (200, 64, 3)}),
        ("drawing", TestPattern.DRAWING, {"drawing": (
            flat_box(0, 0, 40, 40, (.5, .25, 1.0)), fine(20, 16, 12, 12, Fill.ROWS, 255),
            fine(30, 16, 12, 12, Fill.CHECKER, 200, 10), fine(24, 24, 12, 8, Fill.QUARTER, 255, 60))}),
        ("commissioning_grid_through_the_lut", None, {"lut": LUT, "tolerance": GRID_THROUGH_THE_LUT})))


# -- The look (cases 14 to 19): close to the reference, and never uneven ------------------------------

SPOTLIT = FrameLighting(mat_depth_mm=8, paper=Paper(whiteness=0.9, ink_density=2.3), lights=(
    WashLight(light="room", lux=60, reference=AT_FULL),
    CloseLight(light="lamp", lux=900, reference=AT_FULL, across_mm=60, up_mm=250, out_mm=400,
               inner_beam_degrees=20, outer_beam_degrees=60),
    FarLight(light="lamp", lux=200, reference=AT_FULL, from_degrees=290, steep_degrees=30, softness_degrees=2)))


def many(*lights) -> FrameLighting:
    return FrameLighting(mat_depth_mm=8, paper=SPOTLIT.paper, lights=lights)


def spot(across: float, up: float, out: float, inner: float = 20, outer: float = 50, lux: float = 300,
         light: str = "room") -> CloseLight:
    return CloseLight(light=light, lux=lux, reference=AT_FULL, across_mm=across, up_mm=up, out_mm=out,
                      inner_beam_degrees=inner, outer_beam_degrees=outer)


def far(degrees: int, steep: int = 30, soft: int = 9, lux: float = 80, light: str = "room") -> FarLight:
    return FarLight(light=light, lux=lux, reference=AT_FULL, from_degrees=degrees, steep_degrees=steep,
                    softness_degrees=soft)


SIXTEEN = many(*(spot(-200 + 60 * k, 160 + 20 * k, 260 + 30 * k, lux=60 + 5 * k, light=("room", "lamp")[k % 2])
                 for k in range(8)), *(far(45 * k, 25 + 5 * k, 3 * k, 30, ("room", "lamp")[k % 2]) for k in range(7)),
               WashLight(light="room", lux=40, reference=AT_FULL))


def lit(lighting: FrameLighting = LIGHTING, *, document=ROOM, encoding="bt709", turn=0, lut=None, size=(128, 96),
        **changes) -> FitRequest:
    operations = dataclasses.replace(OPERATIONS, light=DisplayLight(250, .0005), **changes)
    fit = request(PHOTO, turn=turn, encoding=encoding, lut=lut, size=size)
    return dataclasses.replace(fit, operations=operations, lights=picture_lights(
        lighting, document, size_mm(LANDSCAPE), operations.light))


def flat(fit: FitRequest, colour: tuple[int, int, int], fitter: FitPass | None = None) -> tuple[tuple[int, int], bytes]:
    """`fit` drawn with a picture of one `colour`: its target's size and bytes."""
    texture = int(gl.glGenTextures(1))
    gl.glActiveTexture(gl.GL_TEXTURE0)
    gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
    gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_NEAREST)
    gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA8, 1, 1, 0, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, bytes((*colour, 255)))
    target = PlainTarget(target_size(fit.size, fit.turn))
    try:
        (fitter or PASS).draw(dataclasses.replace(fit, source=FitSource(texture, False, (1, 1), fit.source.encoding, False)),
                              target)
        return target.size, target.read()
    finally:
        target.free()
        gl.glDeleteTextures(1, [texture])


def paper_table() -> bytes:
    """A paper profile's LUT: white a little warm, colours a little weaker, black lifted a little."""
    body = bytearray(LUT_BYTES)
    top = LUT_GRID - 1
    for r in range(LUT_GRID):
        for g in range(LUT_GRID):
            for b in range(LUT_GRID):
                grey = (r + g + b) / 3
                offset = lut_offset(r, g, b)
                body[offset:offset + 3] = bytes(round(255 * (.03 + (white - .03) * (.9 * value + .1 * grey) / top))
                                                for value, white in ((r, .98), (g, .96), (b, .92)))
    return bytes(body)


PAPER_LUT = paper_table()
SHARP = 6                                   # levels: more within a map's texel is an edge, not a tone
COLOURS = ((0, 0, 0), (5, 5, 5), (40, 40, 40), (90, 90, 90), (128, 128, 128), (190, 190, 190), (230, 230, 230),
           (255, 255, 255), (200, 150, 120), (60, 90, 50), (120, 40, 30), (40, 60, 130))


def errors(fit: FitRequest, colour: tuple[int, int, int], fitter: FitPass | None = None) -> list[float]:
    """Each sampled pixel's largest channel error against the reference, in levels of 256, but where
    the reference changes by more than SHARP within a light map's texel: a sharp edge of the light is
    drawn a texel wide (`a_mat_casts_its_shadow` holds where it is)."""
    size, data = flat(fit, colour, fitter)
    linear = tuple(decode_channel(c / 255, fit.source.encoding == "bt709") for c in colour)

    def expected(u: float, v: float, x: int, y: int) -> list[float]:
        return [value * 255 for value in final_pixel(
            linear, fit.operations, inside=True, lights=fit.lights, x=u, y=v, lut=fit.lut, opening_uv=(u, v),
            dither_at=(x, y))]

    result, samples = [], 0
    for y in range(0, size[1], STEP):
        for x in range(0, size[0], STEP):
            u, v = buffer_to_picture(x + .5, y + .5, size, fit.turn)
            here = expected(u, v, x, y)
            samples += 1
            if any(abs(a - b) > SHARP for du, dv in ((1, 0), (-1, 0), (0, 1), (0, -1))
                   for a, b in zip(expected(u + du / MAP_SIZE, v + dv / MAP_SIZE, x, y), here, strict=True)):
                continue
            result.append(max(abs(a - b) for a, b in zip(at(data, size, x, y), here, strict=True)))
    assert len(result) > .8 * samples, ("too_few_samples", len(result), samples)
    return result


def look_is_close_to_the_reference(name: str, lighting: FrameLighting, mean: float, most: float, **options):
    """Over COLOURS, the mean error at most `mean` levels, and 99 pixels in 100 within `most`: what
    decision 0047 accepts, a little above what was measured (llvmpipe, 2026-12-30)."""
    def case() -> None:
        fit = lit(lighting, **options)
        found = sorted(error for colour in COLOURS for error in errors(fit, colour))
        average, high = sum(found) / len(found), found[int(len(found) * .99)]
        print(f"  {name}: mean {average:.2f}, 99% within {high:.2f}, most {found[-1]:.2f}", flush=True)
        assert average <= mean and high <= most, (name, average, high)
    case.__name__ = f"look_{name}_is_close_to_the_reference"
    return case


def inked(density: float) -> FrameLighting:
    return SPOTLIT.model_copy(update={"paper": Paper(whiteness=0.9, ink_density=density)})


LOOK_CASES = tuple(look_is_close_to_the_reference(name, lighting, mean, most, **options)
                   for name, lighting, mean, most, options in (
    ("even_light", EVEN, 1, 2, {}), ("even_light_on_a_photo", EVEN, 1, 2, {"encoding": "srgb"}),
    ("mat_shadow", LIGHTING, 1, 9, {}), ("spotlight", SPOTLIT, 2, 10, {}),
    ("correction", SPOTLIT, 2, 10, {"correction": CORRECTION}), ("paper_lut", LIGHTING, 1.5, 9, {"lut": PAPER_LUT}),
    ("strong_contrast", SPOTLIT, 4, 19, {"contrast_slope": 1.3, "gamma_exponent": .8}),
    ("three_close_lights", many(spot(0, 250, 400), spot(-200, -260, 300, 60, 110), spot(350, 20, 700, 24, 25)), 3, 9, {}),
    ("far_lights", many(far(0, 30, 0), far(90, 25, 20), far(135, 90, 0), far(225, 12, 45)), 1.5, 5, {}),
    ("sixteen_lights", SIXTEEN, 2, 8, {}),
    ("mat_shadow_on_a_photo", LIGHTING, 1.5, 9, {"encoding": "srgb"}),
    ("spotlight_on_a_photo", SPOTLIT, 2, 11, {"encoding": "srgb"}),
    ("sixteen_lights_on_a_photo", SIXTEEN, 2, 7, {"encoding": "srgb"}),
    ("matte_ink", inked(1.6), 2, 12, {}), ("matte_ink_on_a_photo", inked(1.6), 3.5, 15, {"encoding": "srgb"}),
    ("deep_ink", inked(3.52), 4, 19, {}), ("deep_ink_on_a_photo", inked(3.52), 2.5, 11, {"encoding": "srgb"}),
    ("a_lamp_close_to_the_picture",
     many(spot(60, 40, 30), WashLight(light="room", lux=60, reference=AT_FULL)), 4, 9, {}),
    ("no_lights", many(), 1, 2, {}),
    ("turn_90", SPOTLIT, 2, 10, {"turn": 90}), ("turn_270", LIGHTING, 1, 9, {"turn": 270})))


def fading(brightness: float | None, kelvin: int = 3000, lighting=SPOTLIT) -> FitRequest:
    """`lit` with the room's lamp at `brightness` (None: off)."""
    lamp = ReportedEntry(state=Dimmer(on=brightness is not None, brightness=brightness or 0),
                         colour=KelvinColour(kelvin=kelvin), doubt=None)
    return lit(lighting, document=ROOM.model_copy(update={"lights": {**ROOM.lights, "lamp": lamp}}))


class Counting:
    """PyOpenGL's GLES 3, counting its draws and links."""

    def __init__(self) -> None:
        self.draws = self.links = 0

    def __getattr__(self, name: str):
        return getattr(gl, name)

    def glDrawArrays(self, *arguments) -> None:
        self.draws += 1
        gl.glDrawArrays(*arguments)

    def glLinkProgram(self, program: int) -> None:
        self.links += 1
        gl.glLinkProgram(program)


def a_light_that_changes_is_right_in_the_same_frame() -> None:
    """Each frame of a lamp switched, dimmed and coloured, of a light dragged and of a mat deepened
    is byte for byte what a pass that never drew another look draws. A lamp's change draws no light
    map again; nothing changed draws the picture alone; and nothing is linked."""
    counting = Counting()
    fitter = FitPass(counting)
    fades = [fading(level, kelvin, SIXTEEN) for level, kelvin in ((None, 3000), (1.0, 3000), (.6, 3000), (.2, 2200))]
    moves = [lit(many(spot(-300 + 120 * k, 150 + 40 * k, 250 + 60 * k), far(40 * k)).model_copy(
        update={"mat_depth_mm": 2.0 + 3 * k})) for k in range(4)]
    try:
        flat(fades[-1], (128, 128, 128), fitter)
        links = counting.links
        for index, fit in enumerate([*fades, *moves, *fades]):
            fresh = FitPass(gl)
            before = counting.draws
            shown = flat(fit, (128, 128, 128), fitter)
            assert shown == flat(fit, (128, 128, 128), fresh), ("not the light's own look", index)
            fresh.close()
            drew = counting.draws - before
            assert drew <= (1 + 1 + TABLE_SIZE if index < len(fades) else 1 + 1 + 1 + TABLE_SIZE), (index, drew)
            before = counting.draws
            flat(fit, (128, 128, 128), fitter)
            assert counting.draws - before == 1, "an unchanged look is drawn again"
        assert counting.links == links
    finally:
        fitter.close()


def only_what_moved_is_set_again() -> None:
    """Pictures drawn one after another by one pass, turned, cropped, sized, shaped, transparent and
    lit otherwise, are byte for byte what a fresh pass draws; the same picture again sets and looks up
    no uniform; and a draw that broke off while it set them leaves none taken for set.
    Mutation probes: leave the alpha or the placing out of what `FitPass._place` compares -> a picture
    differs; a failed draw forgets nothing -> the next one does."""
    class Watching:
        def __init__(self) -> None:
            self.set = 0
            self.breaks_at = 0                  # which vec2 set from now on is refused (0: none)

        def __getattr__(self, name: str):
            if name.startswith("glUniform") or name == "glGetUniformLocation":
                self.set += 1
                if self.breaks_at and name == "glUniform2f":
                    self.breaks_at -= 1
                    if not self.breaks_at:
                        raise RuntimeError("broken off")
            return getattr(gl, name)

    watching = Watching()
    fitter = FitPass(watching)
    clear = source(128)
    plain = request(PHOTO)
    wide = dataclasses.replace(plain, source=dataclasses.replace(plain.source, size=(WIDTH * 2, HEIGHT)), crop=PhotoCrop(offset=.2))
    other = [dataclasses.replace(plain, turn=180), dataclasses.replace(wide, crop=PhotoCrop(offset=0)),
             dataclasses.replace(plain, size=(100, 80)), dataclasses.replace(plain, aspect=.8), wide,
             dataclasses.replace(wide, crop=PhotoCrop(offset=1)),
             dataclasses.replace(wide, source=plain.source), request(clear, alpha=True), request(clear),
             request(PHOTO, encoding="bt709"), lit(), lit(inked(1.2)), fading(.4)]

    def shown(fit: FitRequest, by: FitPass) -> bytes:
        target = PlainTarget(target_size(fit.size, fit.turn))
        try:
            by.draw(fit, target)
            return target.read()
        finally:
            target.free()

    try:
        for index, fit in enumerate([*(each for changed in other for each in (plain, changed)), *other]):
            fresh = FitPass(gl)
            expected = shown(fit, fresh)
            fresh.close()
            assert shown(fit, fitter) == expected, ("not the picture's own", index)
            before = watching.set
            assert shown(fit, fitter) == expected and watching.set == before, ("set again", index)
        for first, broken, at_set in ((plain, wide, 3), (lit(), lit(inked(1.2)), 1)):
            fresh = FitPass(gl)
            expected = shown(first, fresh)
            fresh.close()
            shown(first, fitter)
            watching.breaks_at = at_set
            try:
                shown(broken, fitter)
            except FitFailed:
                pass
            else:
                raise AssertionError("the draw did not break off")
            finally:
                watching.breaks_at = 0
            assert shown(first, fitter) == expected, "a broken draw's uniforms were taken for set"
    finally:
        fitter.close()
        gl.glDeleteTextures(1, [clear])


def light_falls_smoothly() -> None:
    """No band and no staircase: along each row of a grey picture enlarged past the light map's own
    texels, the light rises and falls once from a spotlight, and no step is more than two levels."""
    fit = lit(many(spot(0, 0, 500, 10, 90, 400)), size=(1024, 768))
    size, data = flat(fit, (150, 150, 150))
    for y in (100, 384, 700):
        # 4 x 4 pixels carry one dither pattern: their mean is the light alone.
        means = [sum(at(data, size, 4 * k + i, 4 * (y // 4) + j)[1] for i in range(4) for j in range(4)) / 16
                 for k in range(size[0] // 4)]
        steps = [b - a for a, b in zip(means, means[1:], strict=False)]
        assert max(map(abs, steps[8:-8])) <= 2, ("a band", y, max(map(abs, steps[8:-8])))
        middle = len(steps) // 2
        assert all(step >= -.3 for step in steps[8:middle]) and all(step <= .3 for step in steps[middle:-8]), ("a ripple", y)


def a_mat_casts_its_shadow() -> None:
    """A light from above darkens the picture under the mat's top edge, and nowhere below it."""
    fit = lit(many(far(0, 20, 0, 300)), size=(256, 192))
    size, data = flat(fit, (200, 200, 200))
    column = [at(data, size, 128, y)[1] for y in range(size[1])]
    # 8 mm deep at 20 degrees: a 22 mm shadow on a 305 mm tall picture.
    dark = round(8 / math.tan(math.radians(20)) / size_mm(LANDSCAPE)[1] * size[1])
    assert max(column[:dark - 2]) < min(column[dark + 2:]) - 50, (dark, column[:dark + 6])


def a_dark_room_is_the_panels_black() -> None:
    size, data = flat(lit(many(), contrast_slope=1.0), (255, 255, 255))
    brightest = max(data[i] for i in range(len(data)) if i % 4 != 3)
    assert brightest <= 1, brightest


def every_look_is_given_back() -> None:
    """`close` deletes every texture and framebuffer, and a long run of new looks keeps their number."""
    class Tracking:
        def __init__(self) -> None:
            self.textures: set[int] = set()
            self.framebuffers: set[int] = set()

        def __getattr__(self, name: str):
            return getattr(gl, name)

        def glGenTextures(self, count: int):
            made = gl.glGenTextures(count)
            self.textures.add(int(made))
            return made

        def glGenFramebuffers(self, count: int):
            made = gl.glGenFramebuffers(count)
            self.framebuffers.add(int(made))
            return made

        def glDeleteTextures(self, count: int, names) -> None:
            self.textures -= set(names)
            gl.glDeleteTextures(count, names)

        def glDeleteFramebuffers(self, count: int, names) -> None:
            self.framebuffers -= set(names)
            gl.glDeleteFramebuffers(count, names)

    tracked = Tracking()
    fitter = FitPass(tracked)
    for step in range(60):
        flat(lit(many(spot(step, 200, 300 + step))), (90, 90, 90), fitter)
        if step == 39:
            held = len(tracked.textures), len(tracked.framebuffers)
    assert (len(tracked.textures), len(tracked.framebuffers)) == held, "textures pile up"
    fitter.close()
    assert not tracked.textures and not tracked.framebuffers, (tracked.textures, tracked.framebuffers)


CASES = (turn_matches_the_reference(0, 0), turn_matches_the_reference(90, 1), turn_matches_the_reference(270, 2),
         crop_offset_shows_the_photos_edge(0, {0, 2}), crop_offset_shows_the_photos_edge(1, {1, 3}),
         transparency_is_stored_pre_multiplied, black_is_opaque_black, bt709_is_decoded_as_video,
         a_wrong_target_size_is_refused, both_passes_carry_the_one_look, textures_are_deleted_through_gles3,
         a_still_decodes_on_gstreamer, *PATTERN_CASES, a_pattern_target_needs_its_board,
         a_wrong_pattern_target_size_is_refused, the_correction_matches_the_reference,
         a_reference_picture_is_its_own_codes, *LOOK_CASES, a_light_that_changes_is_right_in_the_same_frame, only_what_moved_is_set_again,
         light_falls_smoothly, a_mat_casts_its_shadow, a_dark_room_is_the_panels_black, every_look_is_given_back)


def main() -> None:
    global PASS, PATTERNS, PHOTO
    PASS = FitPass(gl)
    PATTERNS = PatternPass(gl)
    PHOTO = source()
    failed = []
    try:
        for case in CASES:
            try:
                case()
                print(f"PASS {case.__name__}", flush=True)
            except Exception as error:   # noqa: BLE001 - a library's refusal is a failed case too
                failed.append(case.__name__)
                print(f"FAIL {case.__name__}: {error!r}"[:4000], flush=True)
    finally:
        PASS.close()
        PATTERNS.close()
    assert not failed, ("failed", failed)


if __name__ == "__main__":
    main()
