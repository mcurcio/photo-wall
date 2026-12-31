"""The operator API's power shapes (Power and the week: slice T serves Night off's read, slice S2
the rest). Plain models, one per answer; no generic "apply". Instants are Central's clock; house
times are display strings worked out in Central (the console works out no times).
"""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field

from contracts.house_time import LocalDateTime
from contracts.models import Identifier, Instant, Model
from contracts.node_output import Power
from contracts.power_policy import HoldLasts, HoldSource, NightOff, NightOffDraft


class NightOffSave(Model):
    """PUT /v1/operator/power/night-off: the editor's draft and the revision it was loaded at."""
    expected_revision: Annotated[int, Field(ge=1)]
    night_off: NightOffDraft


class NightOffView(Model):
    """GET /v1/operator/power/night-off: Night off and its next on and off times (house time).
    `waits_for_zone`: Night off switches no display until Settings › House is saved once."""
    night_off: NightOff
    waits_for_zone: bool
    next_off: LocalDateTime | None
    next_on: LocalDateTime | None


class HoldLastsView(Model):
    """GET and PUT /v1/operator/power/hold-lasts: how long a hold pressed from now on lasts (#90):
    until each Frame's own next change, or until resumed. A hold already in force keeps its end."""
    hold_lasts: HoldLasts


class HoldRequest(Model):
    """POST /v1/operator/power/all-off and /all-on: the console's request id (a double tap makes
    one hold). The hold covers every current Frame."""
    request_id: UUID


class HoldView(Model):
    """One live hold's Frames that end together, as the Power lane draws it (#91): a hold whose
    Frames end at different times (each at its own next change) reads as one view per end, each
    with the hold's id."""
    hold_id: UUID
    power: Power
    frame_ids: tuple[Identifier, ...]
    source: HoldSource
    started_at: Instant
    until_at: Instant | None                      # None: until resumed
    until: LocalDateTime | None


UnreachedWhy = Literal["offline", "waiting", "cant-tell"]


class UnreachedNode(Model):
    """GET /v1/operator/power/unreached: a Pi that Central has not seen take the Night off, house time and
    holds stored now, and the Frames it shows (decision 0059). `offline`: Central does not reach it, so it
    goes on with what it holds; `waiting`: it is reached and has not taken them yet; `cant-tell`: Central
    cannot say whether it reaches it."""
    device_id: str
    frame_ids: tuple[Identifier, ...]
    why: UnreachedWhy


class ResumeRequest(Model):
    """POST /v1/operator/power/resume: end the holds on these Frames (#91, Resume schedule)."""
    frame_ids: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=256)]


__all__ = ["HoldLastsView", "HoldRequest", "HoldView", "NightOffSave", "NightOffView", "ResumeRequest", "UnreachedNode",
           "UnreachedWhy"]
