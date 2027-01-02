"""The clip: a video of the library as a file every Node's Player plays (decision 0070). What may be asked, and what is
answered. It takes minutes where a picture takes a second, and its file is large, so it is asked apart from
`MediaWork`: whoever does it keeps the file, says what it is called, and hands it over when it is fetched."""
from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Final, Protocol, Self

from pydantic import Field, model_validator

from central.photo_library.model import LibraryAsset
from contracts.models import Digest, Model

CLIP_BYTES: Final = 40 * 1024**2
"""The largest: what a Player plays is at most 32 MiB (contracts/playback_profile.py), and an encoder may run a little over."""
CLIP_SECONDS: Final = 600
"""The longest: no video over 5 minutes is converted (media/limits.py), and a clip may run a little over."""


class ClipWanted(Model):
    """A video at the revision it was chosen at, whole. One clip suits every Frame: where it is cropped is the
    Frame's to say."""
    video: LibraryAsset

    @model_validator(mode="after")
    def is_a_video(self) -> Self:
        if self.video.kind != "video" or self.video.duration is None:
            raise ValueError("a clip is made of a video")
        return self


class Clip(Model):
    """An upright MP4 without sound. `sha256`: of its bytes, and what it is fetched by."""
    sha256: Digest
    size: int = Field(gt=0, le=CLIP_BYTES)
    width: int = Field(gt=0, le=16384)
    height: int = Field(gt=0, le=16384)
    duration: float = Field(gt=0, le=CLIP_SECONDS, allow_inf_nan=False)


class Clips(Protocol):
    async def clip(self, wanted: ClipWanted) -> Clip:
        """NotDone. It waits for its turn and then for the work, minutes perhaps. Asked again, or by someone else at
        the same time, it is made once; it is given up when nobody waits for it any more."""
        ...

    def file(self, sha256: str) -> AsyncGenerator[bytes, None]:
        """The bytes of a clip made before; NotDone("gone") before the first when it is not kept any more, which
        asking for the clip again mends."""
        ...


__all__ = ["CLIP_BYTES", "CLIP_SECONDS", "Clip", "ClipWanted", "Clips"]
