"""What Central gives a Pi for a show of its own (decision 0063): the Photo source, the Frames it is for and
how to reach the library. Central sends it (central/own_shows), Content on the Pi keeps it and asks Immich by
it (appliance/content).

It carries the library's key, so it crosses in a method call only: never a stream, a log or an answer to a
browser. What the Pi states of it is `digest`, which tells nothing of the key."""
from __future__ import annotations

import hashlib
from typing import Final, Self

from pydantic import Field, SecretStr, field_serializer, model_validator

from central.photo_library.model import ConnectionRef, ConnectionSecret, LibraryRef, SourceQuery
from central.wall_plan.fit import FitTarget
from central.wall_plan.fit_settings import FitSettings
from contracts.house_time import IanaZone
from contracts.identifiers import Identifier, Instant
from contracts.models import Model, OutputBinding, Positive
from contracts.node_queue import Asker, Seconds
from contracts.wire_codec import encode
from contracts.wire_model import decoded

OWN_SETUP_BYTES: Final = 200 * 1024
"""Within the Node bus's largest message (contracts/node_link.py NODE_MAX_PAYLOAD, 256 KiB)."""


class OwnFrame(Model):
    """One Frame of the Pi: where Central places it, and what the fit rule judges a photo for."""
    binding: OutputBinding
    target: FitTarget


class OwnLibrary(Model):
    """The connection, with its key in the open: this model is only ever encoded into the call."""
    connection_ref: ConnectionRef
    base_url: str = Field(min_length=1, max_length=2048)
    api_key: SecretStr = Field(repr=False)
    bound_user: LibraryRef | None = None

    @field_serializer("api_key", when_used="json")
    def _key(self, value: SecretStr) -> str:
        return value.get_secret_value()

    def secret(self) -> ConnectionSecret:
        return ConnectionSecret(connection_ref=self.connection_ref, base_url=self.base_url, api_key=self.api_key,
                                bound_user=self.bound_user)


class MediaService(Model):
    """A media service (decision 0068) the Node may hand its media work to; what it says no to, the Node does itself."""
    url: str = Field(pattern=r"^https?://[!-~]+$", max_length=2048)
    key: SecretStr = Field(repr=False, min_length=16, max_length=256)

    @field_serializer("key", when_used="json")
    def _key(self, value: SecretStr) -> str:
        return value.get_secret_value()


class Scene(Model):
    """What a Node picks by and how it shows what it picked: the Photo source, each photo's turn, and the
    cross-fade into it."""
    query: SourceQuery
    seconds: Seconds
    lead: float = Field(default=0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.lead > self.seconds:
            raise ValueError("a turn's cross-fade is no longer than the turn")
        return self


class OwnShowSetup(Model):
    """`never`: the household's Never show list, as the library's own ids. `seconds` and `lead`: each photo's
    turn and the cross-fade into it. `zone`: the house's, for a source's relative dates."""
    player_id: Identifier
    frames: tuple[OwnFrame, ...] = Field(min_length=1)
    query: SourceQuery
    library: OwnLibrary
    never: tuple[LibraryRef, ...] = ()
    fit: FitSettings
    crop_limit: float = Field(gt=0, lt=1)
    zone: IanaZone
    seconds: Positive
    lead: float = Field(default=0, ge=0, allow_inf_nan=False)
    media: MediaService | None = None

    @model_validator(mode="after")
    def coherent(self) -> Self:
        if self.query.connection_ref != self.library.connection_ref:
            raise ValueError("a source is asked of its own library")
        if len({frame.binding.output_id for frame in self.frames}) != len(self.frames):
            raise ValueError("a Frame has an output of its own")
        self.scene()
        return self

    def scene(self) -> Scene:
        """The Scene this Node shows every day."""
        return Scene(query=self.query, seconds=self.seconds, lead=self.lead)


class ShowNow(Model):
    """Show `scene` on `frames` at once, over what is on and in place of a Show now there, until
    `until` (None: until asked to go back). A method of the Node (contracts/node_queue.py SHOW_NOW_METHOD); it is read with the library the Node was set up with."""
    request: Identifier
    by: Asker
    frames: tuple[Identifier, ...] = Field(min_length=1)
    scene: Scene
    until: Instant | None = None


def encode_own_setup(setup: OwnShowSetup | None) -> bytes:
    """The method's payload; null: this Pi has no show of its own. ValueError past OWN_SETUP_BYTES."""
    if setup is None:
        return b"null"
    said = setup.model_dump(mode="json")
    if setup.media is None:                  # a Node of an older release refuses a setup with a word it does not know
        del said["media"]
    return encode(said, OWN_SETUP_BYTES, "own_setup_too_large")


def decode_own_setup(raw: bytes) -> OwnShowSetup | None:
    """ValueError("own_setup") for anything else, never with the payload's text in it."""
    if raw == b"null":
        return None
    try:
        return decoded(OwnShowSetup, raw, OWN_SETUP_BYTES, "own_setup")
    except ValueError:
        raise ValueError("own_setup") from None


def setup_digest(raw: bytes) -> str | None:
    """What the Pi states of the setup it holds (contracts/own_show.py ContentStatus.setup). The key is part
    of it, so a new key is a new setup."""
    return None if raw == b"null" else hashlib.sha256(raw).hexdigest()
