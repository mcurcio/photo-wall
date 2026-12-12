"""Show now on chosen Frames, with an end (decision 0036, As built: slice 3). Pure.

A Show now starts a Run of a Scene over the Frames the person chose, which the Runtime admits as the
Scene's tree narrowed to those Frames (central/runtime.py `narrowed`): every chosen Frame participates
explicitly, a Frame not chosen receives no implied command. Its end is Central's: "after" a length,
at "night-off" (the first Night off or timetable off after now among the chosen Frames), or
"until-stopped". It stops there by natural completion, as **Back to normal** does at once
(`POST /v1/operator/runs/{run_id}/finish`), which reveals the schedule's current state.

The two remembered lengths, settings #84 (Show now) and #86 (Pause), are one document
(`EverydayDefaults`, `singletons` 'everyday_defaults'); #85, every current Frame selected explicitly,
is the sheet's starting choice and is not stored.
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal, Self

from pydantic import Field, model_validator

from central.wall_actions.model import PAUSE_SECONDS_DEFAULT, PAUSE_SECONDS_MAX, PAUSE_SECONDS_MIN
from contracts.identifiers import Identifier
from contracts.models import Instant, Model

SHOW_NOW_SECONDS_MIN: Final = 60
SHOW_NOW_SECONDS_MAX: Final = 86_400
SHOW_NOW_SECONDS_DEFAULT: Final = 3_600      # setting #84's value until the owner changes it

ShowNowEndKind = Literal["after", "night-off", "until-stopped"]


class ShowNowRefusal(StrEnum):
    """Why Central did not start a Show now; the console words each (HTTP status in the comment)."""
    UNKNOWN_SCENE = "unknown_scene"              # 404: no such Scene
    FRAMES_NOT_IN_SCENE = "frames_not_in_scene"  # 422: a chosen Frame is none of the Scene's
    NO_NIGHT_OFF = "no_night_off"                # 409: "at Night off" while no chosen Frame turns off ahead
    INVALID = "invalid_show_now"                 # 422: the body does not read


class ShowNowEnd(Model):
    """When a Show now stops: `after` `seconds`, at the chosen Frames' next Night off, or when stopped."""
    kind: ShowNowEndKind
    seconds: Annotated[int, Field(ge=SHOW_NOW_SECONDS_MIN, le=SHOW_NOW_SECONDS_MAX)] | None = None

    @model_validator(mode="after")
    def seconds_with_after(self) -> Self:
        if (self.kind == "after") != (self.seconds is not None):
            raise ValueError("seconds go with an end after a length, and only with it")
        return self


class ShowNowRequest(Model):
    """`POST /v1/operator/activations`: a Scene on the chosen Frames until `end`. `activation_id` is the
    console's request id (a repeat is one admission); `expires_at` keeps its one meaning, a queued
    request's expiry (Central's clock)."""
    scene_id: Identifier
    activation_id: Identifier
    frame_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    end: ShowNowEnd
    priority: int = Field(default=0, ge=0)   # above the Default Scene (central.runtime DEFAULT_SCENE_RANK)
    repeat: Literal["ignore", "restart", "queue"] = "ignore"
    force: bool = False
    expires_at: float | None = None


class ShowNowEnds(Model):
    """What the Show now flow offers as an end before it asks: Central's now (the console adds a length
    to it, never to its own clock) and the chosen Frames' next off instant (None: no Frame turns off
    ahead, and "Until Night off" is not offered)."""
    now: Instant
    night_off: Instant | None = None


class EverydayDefaults(Model):
    """Settings #84 and #86: the lengths the Show now sheet and Pause start from."""
    show_now_seconds: Annotated[int, Field(ge=SHOW_NOW_SECONDS_MIN, le=SHOW_NOW_SECONDS_MAX)] = SHOW_NOW_SECONDS_DEFAULT
    pause_seconds: Annotated[int, Field(ge=PAUSE_SECONDS_MIN, le=PAUSE_SECONDS_MAX)] = PAUSE_SECONDS_DEFAULT


class ShowNowRefused(Exception):
    """A Show now Central did not start; nothing changed. `code` is its `ShowNowRefusal`."""

    def __init__(self, code: ShowNowRefusal) -> None:
        super().__init__(code.value)
        self.code = code


def next_night_off(night_offs: Mapping[str, float | None]) -> float | None:
    """The chosen Frames' next Night off: the earliest of their next off instants (None: no chosen
    Frame turns off ahead). The one home of "until Night off" for the flow's offer and the end."""
    return min((at for at in night_offs.values() if at is not None), default=None)


def resolve_end(end: ShowNowEnd, now: float, night_offs: Mapping[str, float | None]) -> float | None:
    """The instant a Show now asked at `now` stops (None: until stopped). `night_offs` holds each chosen
    Frame's next off instant after `now` (None: it turns off at no time ahead). "night-off" is the
    earliest of them; ShowNowRefused `ShowNowRefusal.NO_NIGHT_OFF` when there is none."""
    if end.kind == "after":
        return now + end.seconds
    if end.kind == "night-off":
        earliest = next_night_off(night_offs)
        if earliest is None:
            raise ShowNowRefused(ShowNowRefusal.NO_NIGHT_OFF)
        return earliest
    return None


def frame_targets(frame_ids: tuple[str, ...]) -> frozenset[str]:
    """The Runtime's targets of the chosen Frames (`frame:<id>` each)."""
    return frozenset(f"frame:{frame_id}" for frame_id in frame_ids)


__all__ = ["SHOW_NOW_SECONDS_DEFAULT", "SHOW_NOW_SECONDS_MAX", "SHOW_NOW_SECONDS_MIN", "EverydayDefaults",
           "ShowNowEnd", "ShowNowEndKind", "ShowNowEnds", "ShowNowRefusal", "ShowNowRefused", "ShowNowRequest",
           "frame_targets", "next_night_off", "resolve_end"]
