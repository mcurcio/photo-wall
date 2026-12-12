"""The display controller's unit's stop step (decision 0038), as appliance/apps/last_word.py is the app
broker's: once the controller has stopped, nobody speaks for the HDMI ports or the Displays, so their
last statements are rewritten as Can't tell. Run by `ExecStopPost=` as `display-controller --last-word`
(appliance/display_host/runner.py), after a crash too. The line's other keys answer Central's documents
and say nothing of a layer's state: they stand.
"""
from __future__ import annotations

import time
from typing import Final

from contracts.layers import DisplayWord, PortConnection, PortPicture
from contracts.node_link import NODE_BUS_URL
from contracts.node_output import OUTPUT_IDS
from contracts.node_ports import (
    decode_display_state,
    decode_port_state,
    display_state_key,
    encode_display_state,
    encode_port_state,
    port_state_key,
)
from nodeapi.node import rewrite_state

from .bus import DISPLAY_COMPONENT

LAST_WORD_SECONDS: Final = 3.0      # for every key together


def port_cant_tell(raw: bytes) -> bytes | None:
    """The port's statement `raw` with its connection and picture Can't tell, and no size, reason or
    time; None when `raw` is not a PortState."""
    try:
        stated = decode_port_state(raw)
    except ValueError:
        return None
    return encode_port_state(stated.model_copy(update={
        "connection": PortConnection.CANT_TELL, "picture": PortPicture.CANT_TELL, "picture_size": None,
        "why_nothing": None, "picture_due_since": None, "nothing_since": None}))


def display_cant_tell(raw: bytes) -> bytes | None:
    """The Display's statement `raw` with its state Can't tell, all else kept (which display it is, when
    it last answered and its last change are still so); None when `raw` is not a DisplayState."""
    try:
        stated = decode_display_state(raw)
    except ValueError:
        return None
    return encode_display_state(stated.model_copy(update={"state": DisplayWord.CANT_TELL}))


def write_last_word(*, url: str = NODE_BUS_URL) -> bool:
    """Rewrite every port's and Display's statement the line holds, within LAST_WORD_SECONDS in all;
    whether any was written. A controller that is back and has stated since is left alone."""
    deadline = time.monotonic() + LAST_WORD_SECONDS
    written = False
    for output_id in OUTPUT_IDS:
        for key, change in ((port_state_key(output_id), port_cant_tell),
                            (display_state_key(output_id), display_cant_tell)):
            left = deadline - time.monotonic()
            if left <= 0:
                return written
            written = rewrite_state(DISPLAY_COMPONENT, key, change, url=url, timeout=left) or written
    return written


__all__ = ["LAST_WORD_SECONDS", "display_cant_tell", "port_cant_tell", "write_last_word"]
