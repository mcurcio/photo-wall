"""What the Player presents on a Frame, in its Frame report (decision 0039, contracts/node_state.py
`Presenting`): a legal report always fits the Player line's cap, and a Frame presents a photo only while
it shows.

Mutation probes: lower FRAME_REPORTS_BYTES to 8 KiB -> the longest reports do not fit; drop the
`frame_report_presenting` check -> a report presenting while not showing is accepted.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from contracts.node_state import (
    FRAME_REPORTS_BYTES,
    FRAMES_PER_PLAYER_MAX,
    FrameReport,
    FrameReports,
    Presenting,
    decode_frame_reports,
    encode_frame_reports,
)

# The longest value of each field: an identifier of its pattern's most characters, the longest text of a
# double (`repr` of the smallest normal one) wherever any is allowed, and the widest generation Central
# keeps (a bigint's largest).
LONGEST_FLOAT = 2.2250738585072014e-308
GENERATION = 2**63 - 1


def _id(width: int, mark: str) -> str:
    return mark + "x" * (width - 1)


def _longest(index: int) -> FrameReport:
    return FrameReport(
        frame_id=_id(96, f"{index:x}"), generation=GENERATION, output_id=_id(128, f"{index:x}"), showing=True,
        light_lux=LONGEST_FLOAT, continuing_since=-LONGEST_FLOAT,
        presenting=Presenting(assignment_id=_id(128, f"{index:x}"), asset_id=_id(128, "a"), since=-LONGEST_FLOAT,
                              window=(LONGEST_FLOAT, LONGEST_FLOAT, 0.9999999999999999, 0.9999999999999999),
                              aspect=LONGEST_FLOAT))


def test_sixteen_reports_at_their_longest_fit():
    reports = FrameReports(frames=tuple(_longest(index) for index in range(FRAMES_PER_PLAYER_MAX)))
    raw = encode_frame_reports(reports)
    assert len(raw) <= FRAME_REPORTS_BYTES
    assert decode_frame_reports(raw) == reports


def test_presenting_only_while_showing():
    presenting = _longest(0).presenting
    with pytest.raises(ValidationError, match="frame_report_presenting"):
        FrameReport(frame_id="hall", generation=1, output_id="HDMI-A-1", showing=False, light_lux=None,
                    presenting=presenting)
    dark = FrameReport(frame_id="hall", generation=1, output_id="HDMI-A-1", showing=False, light_lux=None)
    assert dark.presenting is None
    with pytest.raises(ValidationError, match="presenting_window"):
        Presenting(assignment_id="a", asset_id="b", since=0, window=(0.5, 0, 0.5, 1), aspect=1)
