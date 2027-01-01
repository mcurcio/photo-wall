"""A display switched by an external controller (PowerMethod.EXTERNAL; decision 0065): what the Node asks of it and
what it says back. Contracts and pydantic only: the Node runs it. Today's controller is Home Assistant, through
Galleria; nothing here names it, and the Node never learns which switch is used.

One value and one method, both on the `display` line:

- `PowerSwitches`, in the state bucket under POWER_SWITCH_KEY: for each HDMI port whose display is switched this way,
  the newest ask and the newest thing the controller said. Galleria reads it at the Node's read-only door and carries
  out an ask not answered yet, so an ask made while it was away is carried out when it is back, and one it answered
  is never repeated. A Node that states the key at all knows the method (Central asks before it lets one be chosen).
- SWITCH_METHOD, the display component's method: a `SwitchSaid` in, an empty answer out. Whose bus user may call it
  is contracts/node_link.py's (NODE_SWITCH_USER).

Level, not edits, both ways: the newest ask and the newest word are the whole of it.

Rules this module does NOT own: when the Node asks and what an answer comes to (appliance/display_host/
external_switch.py and output_power.py), how a switch is driven (custom_components/galleria/switches.py), and which
switch is whose (Central's `DisplaySwitches`, contracts/central_api.py).
"""
from __future__ import annotations

from enum import StrEnum
from typing import Final
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from contracts.node_output import OUTPUT_IDS, Power
from contracts.node_state import OutputId
from contracts.wire_codec import encode
from contracts.wire_model import Model, decoded

POWER_SWITCH_KEY: Final = "power-switch"      # the display line's key, in its state bucket
POWER_SWITCHES_BYTES: Final = 2048            # the largest PowerSwitches: every port, each with its answer
SWITCH_METHOD: Final = "switch"               # `display.method.switch`
SWITCH_SAID_BYTES: Final = 512


class PowerAsk(Model):
    """`id` is new each time the Node acts: at a change, a press, a test, a start."""
    id: UUID
    wanted: Power


class AnsweredAsk(Model):
    """The last ask carried out. `followed`: the switch then read as wanted; False: it did not, or refused, and it is
    not sent again."""
    ask: UUID
    followed: bool


class SwitchWaiting(StrEnum):
    """Why the newest ask is not carried out yet; it is as soon as this is over."""
    NO_SWITCH_CHOSEN = "no-switch-chosen"
    SWITCH_OFFLINE = "switch-offline"


class SwitchSaid(Model):
    """What the controller says of one port's switch. `reads`: what the switch reads now (None: it does not say). It
    is the switch's word, never the display's own."""
    output_id: OutputId
    reads: Power | None
    answered: AnsweredAsk | None
    waiting: SwitchWaiting | None


class SwitchedPort(Model):
    output_id: OutputId
    ask: PowerAsk
    said: SwitchSaid | None

    @model_validator(mode="after")
    def _said_of_this_port(self) -> SwitchedPort:
        if self.said is not None and self.said.output_id != self.output_id:
            raise ValueError("switched_port_said")
        return self


class PowerSwitches(Model):
    ports: tuple[SwitchedPort, ...] = Field(max_length=len(OUTPUT_IDS))

    @field_validator("ports")
    @classmethod
    def _one_each(cls, ports: tuple[SwitchedPort, ...]) -> tuple[SwitchedPort, ...]:
        output_ids = [port.output_id for port in ports]
        if output_ids != sorted(set(output_ids)):
            raise ValueError("power_switches_ports")
        return ports


def encode_power_switches(switches: PowerSwitches) -> bytes:
    return encode(switches.model_dump(mode="json"), POWER_SWITCHES_BYTES, "power_switches_too_large")


def decode_power_switches(raw: bytes) -> PowerSwitches:
    return decoded(PowerSwitches, raw, POWER_SWITCHES_BYTES, "power_switches")


def encode_switch_said(said: SwitchSaid) -> bytes:
    return encode(said.model_dump(mode="json"), SWITCH_SAID_BYTES, "switch_said_too_large")


def decode_switch_said(raw: bytes) -> SwitchSaid:
    return decoded(SwitchSaid, raw, SWITCH_SAID_BYTES, "switch_said")


__all__ = ["POWER_SWITCHES_BYTES", "POWER_SWITCH_KEY", "SWITCH_METHOD", "SWITCH_SAID_BYTES", "AnsweredAsk", "PowerAsk",
           "PowerSwitches", "SwitchSaid", "SwitchWaiting", "SwitchedPort", "decode_power_switches", "decode_switch_said",
           "encode_power_switches", "encode_switch_said"]
