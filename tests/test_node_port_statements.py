"""The HDMI port's and the Display's statements (contracts/node_ports.py), and why a Frame is not drawn
(contracts/node_state.py `FrameNotDrawn`): what a value may say, and that it reads back as written."""
from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from contracts import node_link, node_ports, node_state
from contracts.layers import DisplayWord, PlayerReason, PortConnection, PortPicture, PortReason
from contracts.node_output import OUTPUT_IDS, DisplayIdentity, PowerResult
from contracts.node_ports import DisplayState, PortState
from contracts.wire_model import Model

AT = "2026-12-10T21:04:00Z"
LONGEST = DisplayIdentity("XYM", 65535, "\U0001f600" * 13, "\U0001f600" * 32)


def port(**changes: Any) -> PortState:
    return PortState(**{"output_id": "HDMI-A-1", "connection": PortConnection.CONNECTED, "picture_size": (2560, 1440),
                        "picture": PortPicture.NOTHING, "why_nothing": None, "picture_due_since": AT,
                        "nothing_since": AT, **changes})


def display(**changes: Any) -> DisplayState:
    return DisplayState(**{"output_id": "HDMI-A-1", "state": DisplayWord.ON, "last_answered": AT, "identity": LONGEST,
                           "drops_signal_when_off": False, "last_power_change": PowerResult.CONFIRMED, **changes})


@pytest.mark.parametrize("state", [
    port(), port(why_nothing=PortReason.NO_FRAME_PLACED),
    port(why_nothing=PortReason.OFF_ON_PURPOSE, picture_due_since=None, nothing_since=None),
    port(picture=PortPicture.DRAWN, nothing_since=None),
    port(connection=PortConnection.DISCONNECTED, picture_size=None, picture_due_since=None, nothing_since=None),
    port(connection=PortConnection.CANT_TELL, picture=PortPicture.CANT_TELL, picture_size=None, picture_due_since=None,
         nothing_since=None),
], ids=lambda state: f"{state.connection}-{state.picture}-{state.why_nothing}")
def test_a_port_reads_back_as_stated(state: PortState) -> None:
    assert node_ports.decode_port_state(node_ports.encode_port_state(state)) == state


@pytest.mark.parametrize(("changes", "code"), [
    ({"connection": PortConnection.DISCONNECTED}, "port_state_not_connected"),
    ({"connection": PortConnection.DISCONNECTED, "picture_size": None, "why_nothing": PortReason.NO_PLAYER},
     "port_state_why_nothing"),
    ({"picture": PortPicture.DRAWN, "why_nothing": PortReason.NO_PLAYER}, "port_state_why_nothing"),
    ({"why_nothing": PortReason.OFF_ON_PURPOSE}, "port_state_picture_due"),
    ({"picture": PortPicture.DRAWN}, "port_state_nothing_since"),
    ({"picture_due_since": None}, "port_state_nothing_since"),
])
def test_a_port_s_parts_agree(changes: dict[str, Any], code: str) -> None:
    with pytest.raises(ValidationError, match=code):
        port(**changes)


@pytest.mark.parametrize("state", [
    display(), display(state=DisplayWord.CANT_TELL, last_answered=None, identity=None, last_power_change=None),
    display(state=DisplayWord.NOT_RESPONDING, drops_signal_when_off=True, last_power_change=PowerResult.DID_NOT_ANSWER)])
def test_a_display_reads_back_as_stated(state: DisplayState) -> None:
    raw = node_ports.encode_display_state(state)
    assert node_ports.decode_display_state(raw) == state
    if state.identity is not None:      # exactly the identity's fields
        with pytest.raises(ValueError, match="display_state"):
            node_ports.decode_display_state(raw.replace(b'"maker"', b'"colour":1,"maker"'))


@pytest.mark.parametrize("word", [word for word in DisplayWord if word is not DisplayWord.CANT_TELL])
def test_only_a_display_that_answered_has_a_state(word: DisplayWord) -> None:
    with pytest.raises(ValidationError, match="display_state_last_answered"):
        display(state=word, last_answered=None)


def test_each_port_has_its_own_two_keys() -> None:
    keys = [make(output) for output in OUTPUT_IDS for make in (node_ports.port_state_key, node_ports.display_state_key)]
    assert len(set(keys)) == 2 * len(OUTPUT_IDS)
    assert node_ports.port_state_key("HDMI-A-1") == "port-HDMI-A-1"
    assert node_ports.display_state_key("HDMI-A-1") == "display-HDMI-A-1"
    for make in (node_ports.port_state_key, node_ports.display_state_key):
        with pytest.raises(ValueError, match="output_id"):
            make("HDMI-A-3")


def test_a_frame_shown_states_no_reason() -> None:
    not_drawn = node_state.FrameNotDrawn(reason=PlayerReason.NO_TIME, since=AT)
    said = {"frame_id": "hall", "generation": 1, "output_id": "HDMI-A-1", "light_lux": None, "not_drawn": not_drawn}
    reports = node_state.FrameReports(frames=(node_state.FrameReport(showing=False, **said),))
    assert node_state.decode_frame_reports(node_state.encode_frame_reports(reports)) == reports
    with pytest.raises(ValidationError, match="frame_report_not_drawn"):
        node_state.FrameReport(showing=True, **said)


class _FrameReportBefore0038(Model):
    """A Frame report as a Central before decision 0038 reads it (closed to unknown fields): a
    Player's report must still decode there while the Frame is drawn and presents no photo."""
    frame_id: str
    generation: int
    output_id: str
    showing: bool
    light_lux: float | None
    continuing_since: float | None = None


class _FrameReportsBefore0038(Model):
    frames: tuple[_FrameReportBefore0038, ...]


def test_a_frame_with_no_reason_reads_under_a_central_from_before_the_reason() -> None:
    drawn = node_state.FrameReport(frame_id="hall", generation=1, output_id="HDMI-A-1", showing=True, light_lux=None)
    raw = node_state.encode_frame_reports(node_state.FrameReports(frames=(drawn,)))
    assert b"not_drawn" not in raw
    assert b"presenting" not in raw
    assert node_state.decode_frame_reports(raw).frames == (drawn,)
    assert _FrameReportsBefore0038.model_validate_json(raw, strict=True).frames[0].showing


def test_a_node_is_called_by_the_end_of_its_serial() -> None:
    assert node_link.node_name("10000000f328d0c1") == "Node 28d0c1"
    assert node_link.node_name("aa11") == "Node aa11"
    with pytest.raises(ValueError, match="node_link_serial"):
        node_link.node_name("")
