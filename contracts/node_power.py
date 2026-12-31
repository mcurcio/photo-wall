"""A Pi's power setup on its Node's bus: what the Pi works its own on and off times out from (decision
0059). Contracts and pydantic only: the Node runs it.

One value, `PowerSetup`, rides the `display` line under one key (POWER_SETUP_KEY), both ways:

- the desired bucket holds what Central asks the Pi to hold: its house's time, Night off for the Pi's
  own Frames, and the holds (All off, All on) in force on them;
- the state bucket holds what the Pi holds, put as the Display Host takes it up. The two are equal once the
  Pi has the change; Central reads a Pi it could not reach from the difference (rules/power_setup.py `same_setup`).

It is the whole setup every time (level, not edits), so a Pi that missed any number of changes needs only
the newest. It carries calendar times and rules, never a reading of Central's clock. An older release's
display line does not list the key, so Central's link never sends it one (nodeapi/hub.py), and that Pi goes
on with the Output document's 7 days of set times (contracts/node_output.py `OutputPower`), which Central
still sends every Pi.

The setup grows without a new key: a Pi that cannot read one (a field a newer Central added, a zone its
database lacks) holds none, says so, and follows the Output document too.

Rules this module does NOT own: the times themselves (rules/power_setup.py), and what is carried out
(appliance/display_host/output_power.py).
"""
from __future__ import annotations

from typing import Final
from uuid import UUID

from pydantic import Field, field_validator

from contracts.house_time import HouseTime
from contracts.identifiers import Identifier
from contracts.node_output import OUTPUT_IDS, Power
from contracts.node_state import SetTime
from contracts.power_policy import NightOffDraft
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

POWER_SETUP_KEY: Final = "power"          # the display line's key, in its desired bucket and its state bucket
POWER_SETUP_BYTES: Final = 2048           # the largest value: four Frames with the longest ids, each held


class FrameHold(Model):
    """All off or All on on one Frame: `power` until `until`, or until resumed (None). `hold_id` is the
    press's id."""
    frame_id: Identifier
    hold_id: UUID
    power: Power
    until: SetTime | None


class PowerSetup(Model):
    """Everything a Pi works its Frames' power out from. `house`: the house's time zone and place; None
    until the operator confirmed the zone, and Night off then switches nothing. `night_off`: Night off,
    its chosen Frames only this Pi's (or every Frame). `holds`: at most one per Frame, by Frame id."""
    house: HouseTime | None
    night_off: NightOffDraft
    holds: tuple[FrameHold, ...] = Field(max_length=len(OUTPUT_IDS))

    @field_validator("holds")
    @classmethod
    def _one_per_frame(cls, holds: tuple[FrameHold, ...]) -> tuple[FrameHold, ...]:
        frame_ids = [hold.frame_id for hold in holds]
        if frame_ids != sorted(set(frame_ids)):
            raise ValueError("power_setup_holds")
        return holds


def encode_power_setup(setup: PowerSetup) -> bytes:
    """Canonical JSON of at most POWER_SETUP_BYTES."""
    return encode(setup.model_dump(mode="json"), POWER_SETUP_BYTES, "power_setup_too_large")


def decode_power_setup(raw: bytes) -> PowerSetup:
    """The setup `raw` encodes; ValueError("power_setup") for anything else (a zone this side's
    database does not know included)."""
    return decoded(PowerSetup, raw, POWER_SETUP_BYTES, "power_setup")


_HOLDS_NONE: Final = b"null"


def encode_held_setup(held: PowerSetup | None) -> bytes:
    """The state bucket's value: the setup the Pi holds, or null while it holds none (it could not read
    the last one it was sent)."""
    return _HOLDS_NONE if held is None else encode_power_setup(held)


def decode_held_setup(raw: bytes) -> PowerSetup | None:
    return None if raw == _HOLDS_NONE else decode_power_setup(raw)


__all__ = ["POWER_SETUP_BYTES", "POWER_SETUP_KEY", "FrameHold", "PowerSetup", "decode_held_setup",
           "decode_power_setup", "encode_held_setup", "encode_power_setup"]
