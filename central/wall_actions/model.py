"""The wall actions' vocabulary (decision 0036, As built: slice 3). Pure.

Instants are Central's clock (seconds since the epoch). A photo is named by its asset id (the pool's,
central/photo_library/model.py `asset_identity`); the Never show list keeps the photo itself (its
connection and Immich asset, every revision), and the store answers its current asset ids.

"Secured" here is the requirement's word ("Once an assignment is scheduled and secured ... its content
is locked for that execution"; operator console design §12: "assignments still drawn from a live query
(not yet secured)"): a photo the Scene's author placed by hand (an authored contribution), never one
drawn from a Source. A Player's secured bytes are not this: a wall action never changes an execution's
content, it withdraws the execution and offers a successor under its own id (`policy.successor_id`).
"""
from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Final, Literal
from uuid import UUID

from pydantic import Field

from central.actor import Actor
from contracts.identifiers import Identifier
from contracts.models import Instant, Layer, Model

# What may be asked of a Frame now; the console draws an item only when Central lists it (Home's document,
# `FramePlace.can`), and every command refuses by the same rule (policy.py `refusal`).
WallAsk = Literal["skip", "previous", "pause", "carry-on", "never-show"]
SkipKind = Literal["skip", "previous"]

PAUSE_SECONDS_MIN: Final = 60
PAUSE_SECONDS_MAX: Final = 86_400
PAUSE_SECONDS_DEFAULT: Final = 3_600       # setting #86's value until the owner changes it
# How long the console offers Undo after Never show (decision 0036: "Optimistic, with Undo for 10 s").
NEVER_SHOW_UNDO_SECONDS: Final = 10


class WallActionRefusal(StrEnum):
    """Why Central did not take a wall action; the console words each (HTTP status in the comment)."""
    UNKNOWN_FRAME = "unknown_frame"            # 404: no such Frame
    NOTHING_PLANNED = "nothing_planned"        # 409: no photo of Central's plan is on the Frame now
    RESTING = "resting"                        # 409: its display is meant to be off now (Night off, a hold)
    CONTINUING = "continuing"                  # 409: the Frame carries on past Central's plan (decision 0032)
    SECURED = "secured"                        # 409: Skip or Previous of a photo placed by hand for its Run
    PAUSED = "paused"                          # 409: Skip, Previous or Pause of a paused Frame (Carry on first)
    NO_PREVIOUS = "no_previous"                # 409: Previous with no earlier photo Central may bring back
    NOT_PAUSED = "not_paused"                  # 404: Carry on names no pause in force
    UNKNOWN_PHOTO = "unknown_photo"            # 404: Never show names no photo of the library
    NOT_LISTED = "not_listed"                  # 404: Show again names no entry of the list
    PAUSE_LENGTH = "pause_length"              # 422: seconds outside PAUSE_SECONDS_MIN..PAUSE_SECONDS_MAX
    INVALID = "invalid_wall_action"            # 422: the body does not read


class CurrentPhoto(Model):
    """The layer of Central's newest offer to a Frame's Player that is on screen at the read's instant:
    its assignment, its photo, its Run, its span, and whether that photo is secured (placed by hand)."""
    assignment_id: Identifier
    asset_id: Identifier
    run_id: Identifier
    start: Instant
    end: Instant
    secured: bool


class FrameNow(Model):
    """The facts a wall action on one Frame is judged on, read in one transaction under the
    Coordination lock (and by Home's read, without it). `photo` None: no layer of Central's plan is on
    screen. `continuing`: the Player carries on past its plan there (decision 0032). `dark`: its display
    is meant to be off now by the power timetable (Night off, a hold; power's own judgement,
    central/power/timetable.py). `pause`: the pause in force there. `previous`: the photo Previous brings
    back (the Frame's newest shown photo before `photo`, not on the Never show list; None: none)."""
    frame_id: Identifier
    photo: CurrentPhoto | None = None
    continuing: bool = False
    dark: bool = False
    pause: Pause | None = None
    previous: Identifier | None = None


class Skip(Model):
    """A recorded Skip or Previous: at `at` the Frame's layer `skipped` (showing `avoid`) is withdrawn
    and a successor takes the Frame from `at` (policy.py, the Planner's cut). `prefer` is Previous's
    photo. `skip_id` is the console's request id, so a double tap is one skip."""
    skip_id: UUID
    frame_id: Identifier
    kind: SkipKind
    at: Instant
    skipped: Identifier
    avoid: Identifier
    prefer: Identifier | None = None
    by: Actor


class HeldLayer(Model):
    """One Frame's photo a pause holds: the layer on screen when it was asked, kept whole, so the
    Planner can hold it for the pause's length whatever offers expire (its id is `layer.assignment_id`)."""
    frame_id: Identifier
    asset_id: Identifier
    layer: Layer


class Pause(Model):
    """A pause (decision 0036, Q4 "Freeze the photo"): each Frame holds `held`'s photo from
    `started_at` until `ends_at`, or `ended_at` when a person said Carry on first. `pause_id` is the
    console's request id. Which instant ends it is `policy.pause_until`."""
    pause_id: UUID
    frame_ids: tuple[Identifier, ...]
    held: tuple[HeldLayer, ...]
    started_at: Instant
    ends_at: Instant
    ended_at: Instant | None = None
    by: Actor


class NeverListed(Model):
    """One photo on the Never show list as the Planner reads it: its entry (the cause of every layer it
    withdraws) and when it was listed (a hand-placed slot of a Run admitted before then keeps it)."""
    entry_id: UUID
    listed_at: Instant


class WallActions(Model):
    """What the Planner applies in one pass (central/planner.py `project(actions=...)`): the skips and
    pauses still in force at the pass's instant, and each current asset id of a listed photo."""
    skips: tuple[Skip, ...] = ()
    pauses: tuple[Pause, ...] = ()
    never: Mapping[Identifier, NeverListed] = Field(default_factory=dict)


# --- The routes' bodies and answers (central/wall_action_routes.py) ---------------------------------

class SkipRequest(Model):
    request_id: UUID
    kind: SkipKind = "skip"


class SkipAccepted(Model):
    """The skip as recorded; `duplicate`: the request id was already taken (nothing new)."""
    skip_id: UUID
    frame_id: Identifier
    skipped: Identifier
    duplicate: bool


class PauseRequest(Model):
    request_id: UUID
    frame_ids: Annotated[tuple[Identifier, ...], Field(min_length=1)]
    seconds: Annotated[int, Field(ge=PAUSE_SECONDS_MIN, le=PAUSE_SECONDS_MAX)]


class PauseView(Model):
    """A pause as Home and the route answer it: on which Frames, by whom, since and until when."""
    pause_id: UUID
    frame_ids: tuple[Identifier, ...]
    by: Actor
    started_at: Instant
    until: Instant
    duplicate: bool = False


class NeverShowRequest(Model):
    request_id: UUID
    asset_id: Identifier


class NeverShowEntry(Model):
    """One entry of the Never show list: the photo's current asset id (for its thumbnail), its kind and
    when it was taken (its words: "Photo from 3 Mar 2025"), each None when the library no longer has
    it, and when and by whom it was listed (`by_name`: that person's name as their identity provider last
    stated it; None: `by` names no operator Central knows by name)."""
    entry_id: UUID
    asset_id: Identifier | None
    kind: Literal["image", "video"] | None
    taken_at: Instant | None
    listed_at: Instant
    by: Actor
    by_name: str | None = None


class NeverShowAdded(Model):
    """Never show's answer: the entry, the Frames it was skipped on now, and the Frames where it stays
    until their Run ends (secured there: the toast says so). `duplicate`: already listed."""
    entry: NeverShowEntry
    skipped_on: tuple[Identifier, ...] = ()
    stays_on: tuple[Identifier, ...] = ()
    duplicate: bool = False


class NeverShowListView(Model):
    """Scenes › Never show list: every entry, newest first."""
    entries: tuple[NeverShowEntry, ...] = ()


FrameNow.model_rebuild()

__all__ = [
    "NEVER_SHOW_UNDO_SECONDS", "PAUSE_SECONDS_DEFAULT", "PAUSE_SECONDS_MAX", "PAUSE_SECONDS_MIN",
    "CurrentPhoto", "FrameNow", "HeldLayer", "NeverListed", "NeverShowAdded", "NeverShowEntry",
    "NeverShowListView", "NeverShowRequest", "Pause", "PauseRequest", "PauseView", "Skip", "SkipAccepted",
    "SkipKind", "SkipRequest", "WallActionRefusal", "WallActions", "WallAsk",
]
