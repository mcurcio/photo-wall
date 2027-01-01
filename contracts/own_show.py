"""Between Central and a Node's Content (decision 0063): the line Content keeps on its Node's bus, the method
Central sets it up by, and `ContentStatus`, which tells Central which setup Content holds and how it gets on.
Also where the Player reads the photos, served to this Node alone, at `OWN_MEDIA_URL` + `Variant.path`. What
Content states for the Player, and what may be asked of its queues, is contracts/node_queue.py.
"""
from __future__ import annotations

from typing import Final, Literal

from pydantic import Field

from contracts.models import Model
from contracts.wire_codec import encode
from contracts.wire_model import decoded

CONTENT_COMPONENT: Final = "content"
CONTENT_LINE: Final = "content"
CONTENT_SCHEMA_MAJOR: Final = 1
CONTENT_STATUS_KEY: Final = "status"      # state: ContentStatus
CONTENT_STATUS_BYTES: Final = 1024
SETUP_METHOD: Final = "setup"             # content.method.setup: central/photo_library/own_show.py OwnShowSetup

OWN_MEDIA_PORT: Final = 8094
MEDIA_WORK_SOCKET: Final = "/run/photo-wall-media.sock"
"""Where this Pi's own media work is asked (decision 0068): Content's alone to open."""
OWN_MEDIA_URL: Final = f"http://127.0.0.1:{OWN_MEDIA_PORT}"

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


def encode_content_status(status: ContentStatus) -> bytes:
    return encode(status.model_dump(mode="json"), CONTENT_STATUS_BYTES, "content_status_too_large")


def decode_content_status(raw: bytes) -> ContentStatus:
    """ValueError("content_status") for anything else."""
    return decoded(ContentStatus, raw, CONTENT_STATUS_BYTES, "content_status")
