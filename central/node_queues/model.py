"""A Frame's queue in Central's words: a photo by Central's own id, never the library's (R22). The Node's words are
contracts/node_queue.py; central/node_queues/service.py turns one into the other."""
from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Final, Literal

from pydantic import Field

from contracts.identifiers import Identifier, Instant
from contracts.models import Model, PhotoCrop
from contracts.node_queue import (
    CHANGES_MAX,
    QUEUE_MAX,
    Clear,
    ItemId,
    Move,
    Picks,
    Place,
    QueueId,
    Remove,
    Seconds,
    Why,
)

SHOW_SECONDS_MIN: Final = 60
SHOW_SECONDS_MAX: Final = 7 * 86_400
"""How long a person may have another Photo source shown over the queue."""


class AddPhotos(Model):
    """Photos of a Photo source, by Central's ids."""
    do: Literal["add"] = "add"
    asset_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=QUEUE_MAX)
    stays: Seconds | None = None
    to: Place = Place(at="last")


class SetStay(Model):
    """How long one item stays (None: as long as the others). `crop`: the one it has, as read, so it is kept."""
    do: Literal["stay"] = "stay"
    item: ItemId
    stays: Seconds | None = None
    crop: PhotoCrop | None = None


QueueChange = Annotated[AddPhotos | SetStay | Move | Remove | Clear, Field(discriminator="do")]


class QueueEdit(Model):
    """`request`: sent again after no answer, it is made once."""
    request: Identifier
    queue: QueueId
    changes: tuple[QueueChange, ...] = Field(min_length=1, max_length=CHANGES_MAX)
    only_if: int | None = Field(default=None, ge=0)


class QueuePress(Model):
    """Skip, or back to normal."""
    request: Identifier


class ShowSource(Model):
    """Show a saved Photo source over the queue for `lasts` seconds (None: until asked to go back)."""
    request: Identifier
    source_ref: Identifier
    seconds: Seconds
    lasts: float | None = Field(default=None, ge=SHOW_SECONDS_MIN, le=SHOW_SECONDS_MAX, allow_inf_nan=False)


class QueuePhoto(Model):
    """A photo of one of Central's Photo sources: its picture is asked for by `asset_id`."""
    asset_id: Identifier
    taken_at: float
    width: int
    height: int


class QueueItem(Model):
    """`photo`: None for one in none of Central's Photo sources, so there is no picture of it. `added`: who put it
    there, None for a pick of the Node's own; `added_by`: a signed-in person's name. `plays`: a video's own length."""
    id: ItemId
    photo: QueuePhoto | None
    stays: Seconds | None
    crop: PhotoCrop | None
    added: Literal["person", "program"] | None
    added_by: str | None
    ready: Literal["yes", "working", "waiting", "cannot"]
    why: Why | None
    plays: float | None


class FrameQueueRead(Model):
    """One of the Frame's queues (contracts/node_queue.py QueueView). `until`: when a Show now ends by itself."""
    id: QueueId
    kind: Literal["everyday", "show-now"]
    on_top: bool
    on_screen: bool
    version: int
    seconds: Seconds
    tops_up_below: int
    picks: Picks
    until: Instant | None
    up: QueueItem | None
    items: tuple[QueueItem, ...]


class FrameQueues(Model):
    """`none`: the Frame's Node has no Photo source of its own, so it has no queue. `not-reached`: its Node did not
    answer, or runs a version with no queue. `library`: whose photos it may be given
    (a Photo source's `connection_ref`). `queues`: the everyday one first."""
    frame_id: Identifier
    library: Identifier | None = None
    state: Literal["answered", "none", "not-reached"]
    queues: tuple[FrameQueueRead, ...] = ()


class QueueRefusal(StrEnum):
    UNKNOWN_FRAME = "unknown-frame"
    UNKNOWN_SOURCE = "unknown-source"
    UNKNOWN_PHOTO = "unknown-photo"
    OTHER_LIBRARY = "other-library"
    NO_QUEUE = "no-queue"
    NOT_REACHED = "not-reached"
    INVALID = "invalid"
    # The Node's own reasons (contracts/node_queue.py Reason), as it gives them.
    NO_SOURCE = "no-source"
    UNKNOWN_QUEUE = "unknown-queue"
    ITEM_GONE = "item-gone"
    NEVER_SHOW = "never-show"
    PLACED_BY_A_PERSON = "placed-by-a-person"
    QUEUE_FULL = "queue-full"
    CHANGED_SINCE = "changed-since"
    NOTHING_ON_SCREEN = "nothing-on-screen"
    NOTHING_NEXT = "nothing-next"
    ALREADY_OVER = "already-over"
    UNREADABLE = "unreadable"


class QueueRefused(Exception):
    """`change`: which of an edit's changes, counted from 0."""

    def __init__(self, code: QueueRefusal, change: int | None = None) -> None:
        super().__init__(code.value)
        self.code, self.change = code, change


__all__ = ["SHOW_SECONDS_MAX", "SHOW_SECONDS_MIN", "AddPhotos", "FrameQueueRead", "FrameQueues", "QueueChange",
           "QueueEdit", "QueueItem", "QueuePhoto", "QueuePress", "QueueRefusal", "QueueRefused", "SetStay", "ShowSource"]
