"""The Display's correction (decision 0041, contracts/display_correction.py): what is valid, the
identity, the interpolation, the matrix; its place in the picture document and the Player's
operations; and the scalar reference's order (player/geometry.py `display_steps`)."""
from __future__ import annotations

import dataclasses

import pytest
from hypothesis import given
from hypothesis import strategies as st

from contracts.display_correction import (
    IDENTITY_CORRECTION,
    IDENTITY_CURVE,
    IDENTITY_MATRIX,
    TONE_KNOTS,
    TONE_MAX,
    DisplayCorrection,
    matrix_applied,
    tone_at,
)
from contracts.node_frame import (
    decode_picture_operations,
    encode_picture_operations,
    neutral_operations,
)
from contracts.node_picture import (
    NEUTRAL_SOFTWARE,
    PICTURE_DOCUMENT_BYTES,
    DisplayLight,
    PictureDocument,
    decode_picture_document,
    encode_picture_document,
)
from player.geometry import display_steps

LIGHT = DisplayLight(400.0, 0.002)


def curve(power: float) -> tuple[int, ...]:
    return tuple(round(TONE_MAX * (k / (TONE_KNOTS - 1)) ** power) for k in range(TONE_KNOTS))


LIFTED = DisplayCorrection(tone=(curve(0.8), curve(1.0), curve(1.2)),
                           matrix=(0.9, 0.08, 0.02, 0.03, 0.95, 0.02, 0.0, 0.05, 0.95))


def test_the_identity_changes_nothing_and_says_so():
    assert IDENTITY_CORRECTION.tone_is_identity and IDENTITY_CORRECTION.matrix_is_identity
    assert not LIFTED.tone_is_identity and not LIFTED.matrix_is_identity
    for k in range(TONE_KNOTS):
        assert tone_at(IDENTITY_CURVE, k / (TONE_KNOTS - 1)) == pytest.approx(k / (TONE_KNOTS - 1), abs=1e-5)
    assert matrix_applied(IDENTITY_MATRIX, (0.2, 0.4, 0.6)) == (0.2, 0.4, 0.6)


@pytest.mark.parametrize("tone", [
    (IDENTITY_CURVE,) * 2,                                          # two curves
    (IDENTITY_CURVE[:-1],) * 3,                                     # a knot short
    ((1, *IDENTITY_CURVE[1:]),) * 3,                                # black not pinned
    ((*IDENTITY_CURVE[:-1], TONE_MAX - 1),) * 3,                    # no channel at full white
    ((*IDENTITY_CURVE[:-1], 1000),) * 2 + (IDENTITY_CURVE,),        # a channel's white under half
    ((0, 3000, 2000, *IDENTITY_CURVE[3:]),) * 3,                    # falls
    ((0, True, *IDENTITY_CURVE[2:]),) * 3,                          # a bool knot
])
def test_a_curve_that_is_not_pinned_monotone_and_whole_is_refused(tone):
    """Black is pinned; white is each channel's own, the largest at full (decision 0041)."""
    with pytest.raises(ValueError, match="display_correction"):
        DisplayCorrection(tone=tone, matrix=IDENTITY_MATRIX)


@pytest.mark.parametrize("matrix", [
    (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0),                       # eight entries
    (1.1, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),                  # a row sums past 1
    (3.0, -2.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),                 # an entry past MATRIX_MAX
    (float("nan"), 0.0, 1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0),
])
def test_a_matrix_that_moves_white_or_is_out_of_range_is_refused(matrix):
    with pytest.raises(ValueError, match="display_correction"):
        DisplayCorrection(tone=IDENTITY_CORRECTION.tone, matrix=matrix)


@given(st.floats(0.0, 1.0))
def test_tone_is_linear_between_knots_and_never_falls(value):
    lifted = LIFTED.tone[0]
    x = value * (TONE_KNOTS - 1)
    i = min(int(x), TONE_KNOTS - 2)
    assert lifted[i] / TONE_MAX - 1e-9 <= tone_at(lifted, value) <= lifted[i + 1] / TONE_MAX + 1e-9
    assert tone_at(lifted, min(1.0, value + 0.01)) >= tone_at(lifted, value)


def test_the_document_and_the_operations_carry_the_correction_both_ways():
    document = PictureDocument("HDMI-A-1", 4, {}, NEUTRAL_SOFTWARE, light=LIGHT, correction=LIFTED)
    assert decode_picture_document(encode_picture_document(document)) == document
    operations = dataclasses.replace(neutral_operations("HDMI-A-1", 4, LIGHT), correction=LIFTED)
    assert decode_picture_operations(encode_picture_operations(operations)) == operations


def test_the_longest_correction_fits_the_document():
    longest = DisplayCorrection(tone=((0, *(TONE_MAX - 1,) * (TONE_KNOTS - 2), TONE_MAX),) * 3,
                                matrix=(1.2345678901234567, -0.1172839450617283, -0.1172839450617284) * 3)
    hardware = {code: 65535 for code in ("10", "12", "14", "16", "18", "1A")}
    document = PictureDocument("HDMI-A-1", 2**62, hardware, NEUTRAL_SOFTWARE, light=LIGHT, correction=longest)
    assert len(encode_picture_document(document)) <= PICTURE_DOCUMENT_BYTES
    operations = dataclasses.replace(neutral_operations("HDMI-A-1", 2**62, LIGHT), correction=longest)
    encode_picture_operations(operations)       # within PICTURE_OPERATIONS_BYTES, or it raises


def test_a_document_without_its_correction_is_refused_on_the_wire():
    document = PictureDocument("HDMI-A-1", 4, {}, NEUTRAL_SOFTWARE, light=LIGHT)
    raw = encode_picture_document(document).replace(b'"correction":', b'"corrected":')
    with pytest.raises(ValueError, match="picture_document"):
        decode_picture_document(raw)


def test_the_tone_curve_comes_last_and_the_matrix_first():
    base = neutral_operations("HDMI-A-1", 1, LIGHT)
    toned = dataclasses.replace(base, correction=DisplayCorrection(LIFTED.tone, IDENTITY_MATRIX))
    for grey in (0.02, 0.18, 0.5, 0.9):
        plain = display_steps((grey,) * 3, base)
        assert display_steps((grey,) * 3, toned) == pytest.approx(
            tuple(tone_at(c, v) for c, v in zip(LIFTED.tone, plain, strict=True)))
    mixed = dataclasses.replace(base, correction=DisplayCorrection(IDENTITY_CORRECTION.tone, LIFTED.matrix))
    assert display_steps((0.2, 0.4, 0.6), mixed) == pytest.approx(
        display_steps(matrix_applied(LIFTED.matrix, (0.2, 0.4, 0.6)), base))


def test_whats_left_of_the_white_balance_rides_the_curves_last_knot():
    warm = DisplayCorrection(tone=(IDENTITY_CURVE, tuple(round(k * 0.92) for k in IDENTITY_CURVE),
                                   tuple(round(k * 0.85) for k in IDENTITY_CURVE)), matrix=IDENTITY_MATRIX)
    white = display_steps((1.0, 1.0, 1.0), dataclasses.replace(neutral_operations("HDMI-A-1", 1, LIGHT),
                                                               correction=warm))
    assert white == pytest.approx((1.0, 0.92, 0.85), abs=1e-4)


def test_white_stays_white_through_any_valid_matrix():
    base = dataclasses.replace(neutral_operations("HDMI-A-1", 1, LIGHT),
                               correction=DisplayCorrection(IDENTITY_CORRECTION.tone, LIFTED.matrix))
    assert display_steps((1.0, 1.0, 1.0), base) == pytest.approx((1.0, 1.0, 1.0))
