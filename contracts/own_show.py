"""A Pi's own show (decision 0063): what Content states on its Node's bus for the Player to play
wherever Central has nothing it can show, and where the Player reads the photos.

One value, `OwnShows`, on the `content` line's state bucket under `OWN_SHOWS_KEY`: each Frame's queue,
and where Central last placed those Frames, so a Player that starts with Central away can be set up
from it. It never holds the library's key or an Immich id: anyone on the home network may read it
(the read-only door). `ContentStatus`, beside it, tells Central which setup Content holds and how it
gets on. The photos themselves are served to this Pi alone, at `OWN_MEDIA_URL` + `Variant.path`.
"""
from __future__ import annotations

from typing import Final, Literal, Self

from pydantic import Field, model_validator

from contracts.identifiers import Identifier
from contracts.models import Model, OutputBinding, PhotoCrop, Positive, Variant
from contracts.wire_codec import encode
from contracts.wire_model import decoded

CONTENT_COMPONENT: Final = "content"
CONTENT_LINE: Final = "content"
CONTENT_SCHEMA_MAJOR: Final = 1
OWN_SHOWS_KEY: Final = "own-shows"        # state: OwnShows
OWN_SHOWS_BYTES: Final = 64 * 1024
CONTENT_STATUS_KEY: Final = "status"      # state: ContentStatus
CONTENT_STATUS_BYTES: Final = 1024
SETUP_METHOD: Final = "setup"             # content.method.setup: central/photo_library/own_show.py OwnShowSetup

OWN_MEDIA_PORT: Final = 8094
OWN_MEDIA_URL: Final = f"http://127.0.0.1:{OWN_MEDIA_PORT}"

QUEUE_PHOTOS_MAX: Final = 24
"""The most photos one Frame's queue lists: how many a Pi goes round while Immich is away."""
OWN_PREFIX: Final = "own-"
"""Every layer the Player makes from a queue has an id that starts with it; none of Central's does."""


class OwnPhoto(Model):
    """One still photo of a queue, as Content holds it."""
    variant: Variant
    crop: PhotoCrop

    @model_validator(mode="after")
    def still(self) -> Self:
        if self.variant.duration is not None:
            raise ValueError("an own show's photo is a still")
        return self


class OwnQueue(Model):
    """One Frame's photos, played in order and round again (player/own_show.py), each for `seconds` with
    a cross-fade of `lead` between."""
    output_id: Identifier
    photos: tuple[OwnPhoto, ...] = Field(min_length=1, max_length=QUEUE_PHOTOS_MAX)
    seconds: Positive
    lead: float = Field(default=0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if len({photo.variant.key for photo in self.photos}) != len(self.photos):
            raise ValueError("a queue lists a photo once")
        if self.lead > self.seconds:
            raise ValueError("a queue's lead exceeds its turn")
        return self


class OwnShows(Model):
    """`player_id` and `bindings`: this Pi's Player and its Frames as Central last placed them."""
    player_id: Identifier
    bindings: tuple[OutputBinding, ...]
    queues: tuple[OwnQueue, ...] = ()

    @model_validator(mode="after")
    def one_queue_a_frame(self) -> Self:
        outputs = [binding.output_id for binding in self.bindings]
        queued = [queue.output_id for queue in self.queues]
        if len(set(outputs)) != len(outputs) or len(set(queued)) != len(queued) or not set(queued) <= set(outputs):
            raise ValueError("each queue is one bound Frame's")
        if len({photo.variant.asset_id for queue in self.queues for photo in queue.photos}) != sum(
                len(queue.photos) for queue in self.queues):
            raise ValueError("a photo is in one Frame's queue")
        return self


ContentState = Literal[
    "no-setup",     # nothing asked of it
    "looking",      # it has asked Immich and holds nothing yet
    "holding",      # every Frame has photos
    "none-found",   # Immich answered, and nothing it has suits a Frame
    "unreachable",  # Immich does not answer
    "refused",      # Immich refuses the key
]


class ContentStatus(Model):
    """How Content gets on. `setup`: the digest of the setup it holds; Central sends its own again while
    this differs. `photos`: how many it holds, still true while Immich is away."""
    setup: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    state: ContentState = "no-setup"
    photos: int = Field(default=0, ge=0)


def encode_own_shows(shows: OwnShows | None) -> bytes:
    """Canonical JSON of at most OWN_SHOWS_BYTES; null: this Pi has no show of its own."""
    return b"null" if shows is None else encode(shows.model_dump(mode="json"), OWN_SHOWS_BYTES, "own_shows_too_large")


def decode_own_shows(raw: bytes) -> OwnShows | None:
    """ValueError("own_shows") for anything else."""
    return None if raw == b"null" else decoded(OwnShows, raw, OWN_SHOWS_BYTES, "own_shows")


def encode_content_status(status: ContentStatus) -> bytes:
    return encode(status.model_dump(mode="json"), CONTENT_STATUS_BYTES, "content_status_too_large")


def decode_content_status(raw: bytes) -> ContentStatus:
    """ValueError("content_status") for anything else."""
    return decoded(ContentStatus, raw, CONTENT_STATUS_BYTES, "content_status")
