"""The Player's QR of the calibration target's code (player/calibration_target.py, decisions 0026,
0027): OpenCV's QR detector decodes the modules, they are deterministic, and the longest code fits a
small QR. The drawn screen board is B1's (tests/test_player_board_reference.py)."""
from __future__ import annotations

import itertools

import cv2
import numpy as np
import pytest

from contracts.calibration_target import QR_QUIET_MODULES, QrModules, TargetCode, code_text
from player.calibration_target import target_modules

SERIAL = "10000000abcd1234"
LONGEST = TargetCode(SERIAL, "Virtual-1", 2**63 - 1)


def decoded(image: np.ndarray) -> str:
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
    return text


def qr_image(modules: QrModules, px_per_module: int = 8) -> np.ndarray:
    dark = np.array(modules, dtype=bool)
    quiet = np.pad(dark, QR_QUIET_MODULES, constant_values=False)
    return np.kron(np.where(quiet, 0, 255).astype(np.uint8), np.ones((px_per_module,) * 2, np.uint8))


@pytest.mark.parametrize("code", [TargetCode(SERIAL, "HDMI-A-1", 1),
                                  TargetCode("f" * 16, "HDMI-A-2", 9), LONGEST])
def test_the_qr_decodes_to_the_code_text(code):
    assert decoded(qr_image(target_modules(code))) == code_text(code)


def test_the_qr_is_deterministic_and_square():
    modules = target_modules(LONGEST)
    assert modules == target_modules(LONGEST)
    assert all(len(row) == len(modules) for row in modules)
    assert all(isinstance(module, bool) for module in itertools.chain.from_iterable(modules))


@pytest.mark.parametrize(("change", "modules"), [(41, 29), (2**63 - 1, 33)])
def test_the_code_has_no_more_modules_than_the_v2_code_it_replaces(change, modules):
    """A QR copy has one size on the board, so fewer modules are larger squares in a photo. `modules`:
    the v2 code's of the same change, whose id was 34 characters; a Pi's serial is 16."""
    import segno

    v2 = segno.make(f"PWCT2 p-{'0123456789abcdef' * 2} Virtual-1 {change}", error="m", micro=False, boost_error=False)
    assert len(target_modules(TargetCode(SERIAL, "Virtual-1", change))) == modules <= v2.symbol_size(border=0)[0]
