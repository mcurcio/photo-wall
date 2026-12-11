"""The display controller unit's stop step (appliance/display_host/last_word.py): every port's and
Display's statement reads Can't tell. Pure rules and the launcher's argument; the rewrite on a real bus is
tests/integration/test_node_bus_ports.py's, in its unit tests/test_node_pid1.py's."""
from __future__ import annotations

import sys
import time

import pytest
from support.repo import REPO

from appliance.display_host import runner
from appliance.display_host.last_word import (
    LAST_WORD_SECONDS,
    display_cant_tell,
    port_cant_tell,
    write_last_word,
)
from contracts.layers import DisplayWord, PortConnection, PortPicture, PortReason
from contracts.node_output import DisplayIdentity, PowerResult
from contracts.node_ports import (
    DisplayState,
    PortState,
    decode_display_state,
    decode_port_state,
    encode_display_state,
    encode_port_state,
)

SINCE = "2026-10-12T22:00:00Z"


@pytest.mark.parametrize("stated", [
    PortState(output_id="HDMI-A-1", connection=PortConnection.CONNECTED, picture_size=(3840, 2160),
              picture=PortPicture.NOTHING, why_nothing=PortReason.NO_PLAYER, picture_due_since=SINCE, nothing_since=SINCE),
    PortState(output_id="HDMI-A-1", connection=PortConnection.DISCONNECTED, picture_size=None,
              picture=PortPicture.NOTHING, why_nothing=None)])
def test_a_ports_last_word(stated):
    assert decode_port_state(port_cant_tell(encode_port_state(stated))) == PortState(
        output_id="HDMI-A-1", connection=PortConnection.CANT_TELL, picture_size=None, picture=PortPicture.CANT_TELL,
        why_nothing=None)


def test_a_displays_last_word_keeps_which_display_it_is_and_its_last_answer():
    stated = DisplayState(output_id="HDMI-A-1", state=DisplayWord.ON, last_answered=SINCE,
                          identity=DisplayIdentity("XYM", 5475, "MNN", None), drops_signal_when_off=True,
                          last_power_change=PowerResult.CONFIRMED)
    assert decode_display_state(display_cant_tell(encode_display_state(stated))) == stated.model_copy(
        update={"state": DisplayWord.CANT_TELL})


@pytest.mark.parametrize("raw", [b"", b"{}", b"not json", b'{"state":"on"}'])
@pytest.mark.parametrize("change", [port_cant_tell, display_cant_tell])
def test_what_is_not_a_statement_is_left_alone(change, raw):
    assert change(raw) is None


def test_with_no_bus_nothing_is_written_and_the_stop_goes_on():
    began = time.monotonic()
    assert write_last_word(url="nats://127.0.0.1:9") is False
    assert time.monotonic() - began < LAST_WORD_SECONDS + 1


def test_the_units_stop_step_runs_the_launcher_with_the_last_word_alone(monkeypatch):
    """It reads no configuration and starts no controller; the `-` keeps a failed step from failing the
    unit, and Weston's directory, gone with a Weston that crashed, must not stop its sandbox."""
    unit = (REPO / "appliance/systemd/photo-wall-display-controller.service").read_text().splitlines()
    (stop,) = [line for line in unit if line.startswith("ExecStopPost=")]
    start = next(line for line in unit if line.startswith("ExecStart="))
    assert stop.startswith("ExecStopPost=-") and stop.endswith("display-controller --last-word")
    assert stop.removeprefix("ExecStopPost=-").split()[:-1] == start.removeprefix("ExecStart=").split()[
        :len(stop.split()) - 1]
    assert "ReadWritePaths=-/run/photo-wall-display /run/photo-wall-display-feed" in unit
    written = []
    monkeypatch.setattr(runner, "write_last_word", lambda: written.append("cant_tell"))
    monkeypatch.setattr(sys, "argv", ["display-controller", "--last-word"])
    runner.main()
    assert written == ["cant_tell"]
