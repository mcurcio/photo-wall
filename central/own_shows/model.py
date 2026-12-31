"""A Node's own show as a person picks it and as the console reads it (decision 0063)."""
from __future__ import annotations

from typing import Final, Literal

from pydantic import Field

from contracts.identifiers import Identifier
from contracts.models import Model
from contracts.own_show import ContentState

OWN_SECONDS_MIN: Final = 5
OWN_SECONDS_MAX: Final = 86_400
OWN_SECONDS_DEFAULT: Final = 60
OWN_FADE_SECONDS: Final = 1.5
"""The cross-fade between two photos of an own show; no setting of its own (0063, Not built)."""


class OwnShowChoice(Model):
    """What a person picks: a saved Photo source, and how long each photo shows."""
    source_ref: Identifier
    seconds: float = Field(default=OWN_SECONDS_DEFAULT, ge=OWN_SECONDS_MIN, le=OWN_SECONDS_MAX, allow_inf_nan=False)


class OwnShowHeld(Model):
    """What the Node last said of the photos it keeps. `told`: it has a show of its own exactly when one is
    picked; while not, Central's word is on its way (the photos may still be an earlier source's)."""
    state: ContentState
    photos: int = Field(ge=0)
    told: bool


class OwnShowView(Model):
    """`held`: None while the Node has said nothing of it (an older release, or not heard since Central
    started)."""
    device_id: str
    choice: OwnShowChoice | None
    source_name: str | None
    held: OwnShowHeld | None


OwnShowRefusal = Literal["unknown-node", "unknown-source"]


class OwnShowRefused(Exception):
    def __init__(self, code: OwnShowRefusal, status: int) -> None:
        super().__init__(code)
        self.code, self.status = code, status


__all__ = ["OWN_FADE_SECONDS", "OWN_SECONDS_DEFAULT", "OWN_SECONDS_MAX", "OWN_SECONDS_MIN", "OwnShowChoice",
           "OwnShowHeld", "OwnShowRefusal", "OwnShowRefused", "OwnShowView"]
