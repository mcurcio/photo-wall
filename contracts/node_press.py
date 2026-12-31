"""All off, All on and Resume schedule pressed on a Pi's own page (decision 0061). Contracts and pydantic only:
the Node runs it.

Three values and one method, all on the `display` line:

- `PowerPress`, the newest press the Pi took, in the state bucket under POWER_PRESS_KEY until Central has it
  (then null). The Pi states the key at all only once Central said how a press works (below), so a reader that
  finds it knows the Pi takes presses.
- `PressTerms`, what Central says of presses, in the desired bucket under the same key: how long a hold lasts,
  and the last press of this Pi it took up. The Pi drops that press: Central's word stands from there on.
- `HOLD_METHOD`, the display component's one method: a `PressAsk` in, a `PressAnswer` out. Whose bus user may
  call it is contracts/node_link.py's (NODE_PAGE_USER).

An older release on either side lists none of the keys: Central's link then sends no terms, and the page of
a Pi without them has no buttons.

Rules this module does NOT own: what a press does to the Pi's times (rules/power_press.py), how the Pi keeps
it (appliance/display_host/presses.py), and which word wins in Central (central/infra/power_store.py).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from contracts.identifiers import Identifier
from contracts.node_output import OUTPUT_IDS, Power, decode_set_time
from contracts.node_state import SetTime
from contracts.power_policy import HoldLasts
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

POWER_PRESS_KEY: Final = "power-press"    # the display line's key, in its desired bucket and its state bucket
POWER_PRESS_BYTES: Final = 1024           # the largest of either: every Frame with the longest id
HOLD_METHOD: Final = "hold"               # `display.method.hold`
PRESS_ASK_BYTES: Final = 128


class PressedFrame(Model):
    """One Frame the press is about, and when a hold on it ends by the Pi's own reckoning. None: until
    resumed, or not known (`PowerPress.at` None), or the press resumes the schedule."""
    frame_id: Identifier
    until: SetTime | None

    @field_validator("until")
    @classmethod
    def _a_real_moment(cls, until: str | None) -> str | None:
        if until is not None:
            decode_set_time(until)
        return until


class PowerPress(Model):
    """`power`: held on or off, or None for Resume schedule. `at`: the Pi's wall clock in milliseconds; None
    while that clock was not known to be right, and Central then counts it from when it hears of it."""
    press_id: UUID
    power: Power | None
    at: Annotated[int, Field(ge=0, le=2**53)] | None
    frames: Annotated[tuple[PressedFrame, ...], Field(min_length=1, max_length=len(OUTPUT_IDS))]

    @field_validator("frames")
    @classmethod
    def _one_each(cls, frames: tuple[PressedFrame, ...]) -> tuple[PressedFrame, ...]:
        frame_ids = [frame.frame_id for frame in frames]
        if frame_ids != sorted(set(frame_ids)):
            raise ValueError("power_press_frames")
        return frames

    @model_validator(mode="after")
    def _ends_only_what_is_held(self) -> PowerPress:
        if (self.power is None or self.at is None) and any(frame.until is not None for frame in self.frames):
            raise ValueError("power_press_until")
        return self


class PressTerms(Model):
    """What Central says of presses: `hold_lasts`, the house's one setting for every hold, and `taken`, the
    last press of this Pi that Central took up (None: none yet)."""
    hold_lasts: HoldLasts
    taken: UUID | None


class PressAsk(Model):
    """What a person pressed: hold on, hold off, or None for Resume schedule."""
    power: Power | None


class PressOutcome(StrEnum):
    TAKEN = "taken"
    NOT_READY = "not-ready"      # Central has not told this Pi its times or how a press works
    NO_FRAMES = "no-frames"      # no Frame is placed on this Pi


class PressAnswer(Model):
    outcome: PressOutcome


_NONE: Final = b"null"


def encode_stated_press(press: PowerPress | None) -> bytes:
    """The state bucket's value: the press Central has not taken up yet, or null."""
    return _NONE if press is None else encode(press.model_dump(mode="json"), POWER_PRESS_BYTES, "power_press_too_large")


def decode_stated_press(raw: bytes) -> PowerPress | None:
    return None if raw == _NONE else decoded(PowerPress, raw, POWER_PRESS_BYTES, "power_press")


def encode_press_terms(terms: PressTerms) -> bytes:
    return encode(terms.model_dump(mode="json"), POWER_PRESS_BYTES, "press_terms_too_large")


def decode_press_terms(raw: bytes) -> PressTerms:
    return decoded(PressTerms, raw, POWER_PRESS_BYTES, "press_terms")


def encode_press_ask(ask: PressAsk) -> bytes:
    return encode(ask.model_dump(mode="json"), PRESS_ASK_BYTES, "press_ask_too_large")


def decode_press_ask(raw: bytes) -> PressAsk:
    return decoded(PressAsk, raw, PRESS_ASK_BYTES, "press_ask")


def encode_press_answer(answer: PressAnswer) -> bytes:
    return encode(answer.model_dump(mode="json"), PRESS_ASK_BYTES, "press_answer_too_large")


def decode_press_answer(raw: bytes) -> PressAnswer:
    return decoded(PressAnswer, raw, PRESS_ASK_BYTES, "press_answer")


__all__ = ["HOLD_METHOD", "POWER_PRESS_BYTES", "POWER_PRESS_KEY", "PRESS_ASK_BYTES", "PowerPress", "PressAnswer",
           "PressAsk", "PressOutcome", "PressTerms", "PressedFrame", "decode_press_answer", "decode_press_ask",
           "decode_press_terms", "decode_stated_press", "encode_press_answer", "encode_press_ask",
           "encode_press_terms", "encode_stated_press"]
