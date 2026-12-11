"""What the Player says it does not draw, on its probe channel: the wire shape and its refusals."""
import json

import pytest

from contracts.layers import PlayerReason
from contracts.node_app_link import (
    MAX_FRAMES_BLACK,
    FrameNotDrawnV1,
    NodeFramesNotDrawnMalformed,
    NodeFramesNotDrawnV1,
    NodeProbeV2,
    encode_node_frames_not_drawn,
    encode_node_probe_answer,
    parse_node_probe_reply,
)

NONCE = "a" * 64


def frame(output_id="HDMI-A-1", reason=PlayerReason.NO_PLAN, for_ms=121_000):
    return FrameNotDrawnV1(output_id, reason, for_ms)


def test_a_report_round_trips_on_its_documented_wire():
    report = NodeFramesNotDrawnV1(True, (frame(),))
    raw = encode_node_frames_not_drawn(report)
    assert json.loads(raw) == {"schema": 2, "kind": "frames_not_drawn", "can_draw": True,
                               "frames": [{"output": "HDMI-A-1", "reason": "no_plan", "for_ms": 121_000}]}
    assert parse_node_probe_reply(raw) == report


@pytest.mark.parametrize("can_draw", [True, False])
def test_a_report_with_no_frames_is_a_report(can_draw):
    report = NodeFramesNotDrawnV1(can_draw, ())
    assert parse_node_probe_reply(encode_node_frames_not_drawn(report)) == report


def test_every_reason_crosses_the_wire():
    report = NodeFramesNotDrawnV1(False, tuple(
        frame(f"o{index}", reason) for index, reason in enumerate(PlayerReason)))
    assert parse_node_probe_reply(encode_node_frames_not_drawn(report)) == report


def test_a_probe_answer_still_parses_as_one():
    assert parse_node_probe_reply(encode_node_probe_answer(NONCE)) == NodeProbeV2(NONCE)


@pytest.mark.parametrize("entry", [
    *(dict(output_id=name) for name in ("", "with space", "x" * 65, "nön-ascii", 7)),
    dict(reason="no_plan"), dict(for_ms=-1), dict(for_ms=1.5), dict(for_ms=True),
])
def test_an_entry_past_the_rule_is_refused(entry):
    with pytest.raises(ValueError, match="^probe_channel_message$"):
        frame(**entry)


@pytest.mark.parametrize("frames", [
    (frame("b"), frame("a")),                                               # unsorted
    (frame("a"), frame("a", PlayerReason.NO_TIME)),                         # twice
    tuple(frame(f"o{i:02}") for i in range(MAX_FRAMES_BLACK + 1)),
])
def test_an_incoherent_report_is_refused(frames):
    with pytest.raises(ValueError, match="^probe_channel_message$"):
        NodeFramesNotDrawnV1(True, frames)


WHOLE = {"schema": 2, "kind": "frames_not_drawn", "can_draw": True, "frames": []}
ENTRY = {"output": "a", "reason": "no_plan", "for_ms": 1}


@pytest.mark.parametrize("packet", [
    {key: value for key, value in WHOLE.items() if key != "frames"},
    {key: value for key, value in WHOLE.items() if key != "can_draw"},
    {**WHOLE, "can_draw": 1},
    {**WHOLE, "frames": "no"},
    {**WHOLE, "frames": [{"output": "a"}]},
    {**WHOLE, "frames": [{**ENTRY, "reason": "a_future_one"}]},
    {**WHOLE, "frames": [{**ENTRY, "more": 1}]},
    {**WHOLE, "frames": [{**ENTRY, "output": ""}]},
])
def test_a_malformed_report_is_its_own_refusal_so_the_channel_survives_it(packet):
    with pytest.raises(NodeFramesNotDrawnMalformed):
        parse_node_probe_reply(json.dumps(packet).encode())
