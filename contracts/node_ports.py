"""The HDMI port layer and the Display layer on their Node's NATS API: what the display controller
states about each (decision 0038, step 5). Contracts and pydantic only: the Node runs it. The words are
contracts/layers.py's, which needs no pydantic.

The controller is the `display` store line's one writer (contracts.node_link.STORE_LINES: fleet pipe).
Beside the keys it has, its state bucket holds, per port:

- `port-<output_id>` (`port_state_key`): `PortState`, the HDMI port's own statement: is a screen
  connected, how big is its picture, is anything drawn on it, and if not, what the port knows of why.
  Stated for every HDMI port the Node has, also one nothing was ever plugged into.
- `display-<output_id>` (`display_state_key`): `DisplayState`, the Display's statement, by its own last
  answer: on, off, on another input or not responding; which display it is.

Each is complete when read, put when it changes and stated again at every attach; each change is also
one record (`display.record.port`, PORT_RECORD; `display.record.display`, DISPLAY_RECORD), so a reader
learns of a cable that was out for a moment. Their one other
writer is the controller's unit's stop step, which rewrites the last statements as Can't tell.

`output-<output_id>` (contracts/node_output.py `OutputReport`) stays what it was: the controller's
answer to the Output document it carries out (methods, modes, the result for one change). It is no
layer's health, and nobody reads a layer's word from it.

Rules this module does NOT own: when a port or a Display is in which state (appliance/display_host/
layer_states.py); which of the statements explains a screen with nothing on it (contracts/fault_order.py).
"""
from __future__ import annotations

from typing import Annotated, Final, Self

from pydantic import Field, model_validator

from contracts.layers import DisplayWord, PortConnection, PortPicture, PortReason
from contracts.node_output import MAX_SCREEN_SIDE, OUTPUT_IDS, DisplayIdentity, PowerResult
from contracts.node_state import OutputId, SetTime
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

PORT_STATE_BYTES: Final = 512        # the largest PortState
DISPLAY_STATE_BYTES: Final = 1024    # the largest DisplayState
PORT_RECORD: Final = "record.port"         # the record's subject under the display line: a PortState per change
DISPLAY_RECORD: Final = "record.display"   # the same for a DisplayState
_PORT_PREFIX: Final = "port-"
_DISPLAY_PREFIX: Final = "display-"

ScreenSide = Annotated[int, Field(ge=1, le=MAX_SCREEN_SIDE)]


class PortState(Model):
    """One HDMI port's statement. `picture_size` is the picture it carries now, in pixels (None: not
    connected, or not known). `why_nothing` is set only while nothing is drawn on a connected port
    (None there: the port knows no reason of its own).

    The two times say since when, on the Node's clock, and are stated only once it has lasted the
    allowed time (contracts/node_faults.py FIRST_PHOTO_WINDOW_MS), so a healthy start states neither:
    `picture_due_since`, the port has been connected with nothing keeping it off on purpose;
    `nothing_since`, nothing has been drawn on it all that while. A changed reason keeps them."""
    output_id: OutputId
    connection: PortConnection
    picture_size: tuple[ScreenSide, ScreenSide] | None
    picture: PortPicture
    why_nothing: PortReason | None
    picture_due_since: SetTime | None = None
    nothing_since: SetTime | None = None

    @model_validator(mode="after")
    def _its_parts_agree(self) -> Self:
        connected = self.connection is PortConnection.CONNECTED
        if not connected and (self.picture_size is not None or self.picture is PortPicture.DRAWN):
            raise ValueError("port_state_not_connected")
        if self.why_nothing is not None and not (connected and self.picture is PortPicture.NOTHING):
            raise ValueError("port_state_why_nothing")
        if self.picture_due_since is not None and (not connected or self.why_nothing is PortReason.OFF_ON_PURPOSE):
            raise ValueError("port_state_picture_due")
        if self.nothing_since is not None and (self.picture is not PortPicture.NOTHING
                                               or self.picture_due_since is None):
            raise ValueError("port_state_nothing_since")
        return self


class DisplayState(Model):
    """The statement of the Display on one port. `last_answered` is when it last answered anything asked
    of it, on the Node's clock: shown, never compared. `identity` is the display now on the port, else
    the last one seen there (None: none since the start, or it does not say). `drops_signal_when_off`:
    that display has been seen to leave the port when it was switched off, so Disconnected at night is
    normal for it. `last_power_change` is the newest power change's result (None: none yet)."""
    output_id: OutputId
    state: DisplayWord
    last_answered: SetTime | None
    identity: DisplayIdentity | None
    drops_signal_when_off: bool
    last_power_change: PowerResult | None

    @model_validator(mode="after")
    def _only_a_display_that_answered_has_a_state(self) -> Self:
        if self.state is not DisplayWord.CANT_TELL and self.last_answered is None:
            raise ValueError("display_state_last_answered")
        return self


def port_state_key(output_id: str) -> str:
    """The state-bucket key of `output_id`'s PortState: "port-HDMI-A-1". ValueError("output_id") for an
    id outside OUTPUT_IDS."""
    return _key(_PORT_PREFIX, output_id)


def display_state_key(output_id: str) -> str:
    """The state-bucket key of `output_id`'s DisplayState: "display-HDMI-A-1". ValueError("output_id")."""
    return _key(_DISPLAY_PREFIX, output_id)


def _key(prefix: str, output_id: str) -> str:
    if output_id not in OUTPUT_IDS:
        raise ValueError("output_id")
    return prefix + output_id


def encode_port_state(state: PortState) -> bytes:
    """Canonical JSON of at most PORT_STATE_BYTES."""
    return encode(state.model_dump(mode="json"), PORT_STATE_BYTES, "port_state_too_large")


def decode_port_state(raw: bytes) -> PortState:
    """The statement `raw` encodes; ValueError("port_state") for anything else."""
    return decoded(PortState, raw, PORT_STATE_BYTES, "port_state")


def encode_display_state(state: DisplayState) -> bytes:
    """Canonical JSON of at most DISPLAY_STATE_BYTES."""
    return encode(state.model_dump(mode="json"), DISPLAY_STATE_BYTES, "display_state_too_large")


def decode_display_state(raw: bytes) -> DisplayState:
    """The statement `raw` encodes; ValueError("display_state") for anything else."""
    return decoded(DisplayState, raw, DISPLAY_STATE_BYTES, "display_state")


__all__ = ["DISPLAY_RECORD", "DISPLAY_STATE_BYTES", "PORT_RECORD", "PORT_STATE_BYTES", "DisplayState", "PortState", "ScreenSide", "decode_display_state",
           "decode_port_state", "display_state_key", "encode_display_state", "encode_port_state", "port_state_key"]
