"""The catalogue of codes and household lines (contracts/node_faults.py) the card shows."""
from types import MappingProxyType

import pytest

from contracts import node_faults
from contracts.node_faults import FAULTS, FIRST_PHOTO_WINDOW_MS, Fault, catalogue_digest


def test_the_catalogues_codes_and_lines():
    assert dict(FAULTS) == {
        "nothing_to_show": Fault("nothing_to_show", True, "Nothing to show on this Frame", 120000, 0),
        "screen_not_told": Fault("screen_not_told", True,
                               "Photos paused — the screen software has not heard from the player", 120000, 0),
        "no_frame_placed": Fault("no_frame_placed", True, "No Frame is placed on this screen", 120000, 0),
        "app_descriptor_limit": Fault(
            "app_descriptor_limit", True, "Photos paused — the player ran out of open files", 0, 0),
        "app_unresponsive": Fault(
            "app_unresponsive", True, "Photos paused — the player stopped responding", 0, 0),
        "software_renderer": Fault(
            "software_renderer", False, "Photos are drawn without the graphics processor", 0, 0),
        "app_absent": Fault("app_absent", True, "Photos paused — the player stopped", 0, 0),
        "app_resource_exhausted": Fault(
            "app_resource_exhausted", False, "The player is running out of open files", 0, 0),
        **{code: Fault(code, True, line, FIRST_PHOTO_WINDOW_MS, 0) for code, line in (
            ("frame_no_plan", "Photos paused — no plan from Central"),
            ("frame_no_time", "Photos paused — no time from Central"),
            ("frame_no_photo", "Photos paused — the photo has not arrived"),
            ("frame_cannot_draw", "Photos paused — the photo could not be drawn"),
            ("frame_not_started", "Photos paused — waiting for Central to start it"),
            ("frame_no_content", "Photos paused — no photo for this Frame"),
            ("frame_no_renderer", "Photos paused — the player could not start drawing"))}}
    with pytest.raises(TypeError):
        FAULTS["other"] = FAULTS["app_unresponsive"]


def test_the_catalogue_digest_names_the_rows(monkeypatch):
    digest = catalogue_digest()
    assert len(digest) == 64 and digest == catalogue_digest()
    row = FAULTS["app_unresponsive"]
    monkeypatch.setattr(node_faults, "FAULTS", MappingProxyType({"app_unresponsive": Fault(
        row.code, row.display_affecting, row.household_line, row.raise_window_ms, 9999)}))
    assert catalogue_digest() != digest


@pytest.mark.parametrize("row", [
    ("App-Unresponsive", True, "line", 1, 1), ("app", 1, "line", 1, 1), ("app", True, "", 1, 1),
    ("app", True, "x" * 97, 1, 1), ("app", True, "line", -1, 1), ("app", True, "line", 1, 1.0),
])
def test_a_malformed_catalogue_row_is_refused(row):
    with pytest.raises(ValueError, match="^fault_catalogue_row$"):
        Fault(*row)
