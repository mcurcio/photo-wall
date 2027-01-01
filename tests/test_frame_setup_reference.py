"""The TV's own settings are set against pictures no adjustment of Photo Wall's reaches (docs/setup-requirements.md
D2): what the Player puts out for each of them is the picture's own codes. The shader is held to the same by
`a_reference_picture_is_its_own_codes` in tests/native_fit_pass_harness.py."""
from __future__ import annotations

import math

import pytest

from central.frame_setup import reference
from central.frame_setup.model import Screen
from central.frame_setup.tools import TOOLS, StepId
from contracts.display_correction import TONE_KNOTS, TONE_MAX, DisplayCorrection
from contracts.drawing import Fill, lit
from contracts.light_physics import LUMA, colour_light
from contracts.node_frame import PictureOperations
from contracts.node_picture import DisplayLight
from contracts.room_light import KelvinColour
from contracts.tuning import TestPattern
from player.geometry import final_pixel

SCREEN = Screen(3840, 2160, (400, 0, 3040, 2160), .25)
PICTURES = {drawing: (tool, step, dark) for tool, entry in TOOLS.items() if entry.group == "tv" for step in StepId
            for dark in (False, True) for drawing in (reference.picture(tool, step, SCREEN, dark=dark),)}      # each once
# Everything Photo Wall can do to a picture, far from neutral.
CORRECTION = DisplayCorrection(tone=tuple(tuple(round(TONE_MAX * (k / (TONE_KNOTS - 1)) ** power) for k in range(TONE_KNOTS))
                                          for power in (.7, 1.0, 1.4)),
                               matrix=(.9, .08, .02, .03, .95, .02, 0.0, .05, .95))


def _operations(drawing) -> PictureOperations:
    return PictureOperations("HDMI-A-1", 3, (.5, .8, 1.0), 1.5, 26 / 22, DisplayLight(60.0, .05, .05), correction=CORRECTION,
                             test_pattern=TestPattern.DRAWING, drawing=drawing)


@pytest.mark.parametrize("drawing", PICTURES, ids=lambda drawing: str(PICTURES[drawing]))
def test_the_pi_puts_out_a_reference_pictures_own_codes_whatever_is_adjusted(drawing):
    """Mutation probe: put a drawing through `display_steps` in `final_pixel` -> every picture fails."""
    for k, box in enumerate(drawing):
        # A point of this box no later one covers, and each place of the dither's tile.
        at = next(((x, y) for x in range(box[0], box[0] + box[2], max(1, box[2] // 16))
                   for y in range(box[1], box[1] + box[3], max(1, box[3] // 16))
                   if not any(o[0] <= x < o[0] + o[2] and o[1] <= y < o[1] + o[3] for o in drawing[k + 1:])), None)
        assert at is not None, "a box nobody sees"
        for dither in ((x, y) for x in range(4) for y in range(4)):
            point = (at[0] + dither[0] % 2, at[1] + dither[1] % 2)      # each pixel of a fine pattern, too
            *out, _ = final_pixel((.3, .3, .3), _operations(drawing), inside=True, lights=None, x=.5, y=.5,
                                  dither_at=dither, screen_at=point)
            codes = [channel / 257 for channel in box[5:8]] if box[4] == Fill.FLAT else [box[5] if lit(box[4], *point) else box[6]] * 3
            assert [round(255 * channel) for channel in out] == codes


def test_the_grey_held_against_paper_is_a_third_of_full_white_in_a_warm_lamps_color():
    light = [(code / 255) ** 2.2 for code in reference.PAPER_CODES]
    lit = sum(weight * channel for weight, channel in zip(LUMA, light, strict=True))
    assert lit == pytest.approx(reference.PAPER_LIGHT, rel=.02)
    lamp = colour_light(KelvinColour(kelvin=3000))
    assert all(math.isclose(channel / lit, want, rel_tol=.06) for channel, want in zip(light, lamp, strict=True))


def test_the_rows_hold_what_their_steps_ask_to_be_counted():
    assert reference.DARK_ENOUGH == 8 and len(reference.BLACK_CODES) == 2 * reference.BLACK_ROW
    assert (reference.WHITE_CODES[3], reference.BLUE_CODES[3]) == (250, 245), "the step says: at least four"
