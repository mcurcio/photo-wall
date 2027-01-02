"""What may be asked of media work, and every way it can fail (decision 0069)."""
from __future__ import annotations

from typing import Final, Literal, NamedTuple, Protocol

from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed
from contracts.models import Model
from media.models import MediaError

Reason = Literal["gone", "unreadable", "library-away", "busy", "lost"]
"""`gone`: the photo is not in the library as it was asked for. `unreadable`: nothing can be made of this photo here.
`library-away`: the library does not answer, or refuses. `busy`: no room for another now. `lost`: the work, or whoever
was doing it, ended without an answer. All but the first two may go better later, or elsewhere."""
REASONS: Final[tuple[Reason, ...]] = ("gone", "unreadable", "library-away", "busy", "lost")


PICTURE_BYTES: Final = 2_500_000
"""The largest picture: a Node holds up to fifty in memory. One that comes out larger is made again, less fine."""
PICTURE_RECIPE: Final = "photo-wall media work: picture, sRGB JPEG, 2"
"""Names what a picture is made like; new when it is made otherwise."""
_AWAY: Final = frozenset({"upstream_unavailable", "upstream_timeout", "upstream_permission", "asset_permission"})


def reason_of(error: MediaError) -> Reason:
    """What the library's client met, in this work's words."""
    return "library-away" if error.code in _AWAY else "gone" if error.code in ("asset_changed", "asset_missing") else "unreadable"


def last_word(error: MediaError) -> Reason:
    """`reason_of`, where `unreadable` is the last word on a file: a full disk, or work that ran out of time, may go
    better later."""
    reason = reason_of(error)
    passing = error.status == "unavailable" and error.code != "asset_unavailable"
    return "lost" if reason == "unreadable" and passing else reason


class NotDone(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason

    def __reduce__(self) -> tuple[type[NotDone], tuple[Reason]]:
        return NotDone, (self.reason,)


class PictureWanted(Model):
    """A photo at the revision it was chosen at, large enough that a window of the Frame's shape cut from it holds
    the Frame's pixels, and no larger. The whole photo: where it is cropped is the Frame's to say."""
    photo: LibraryAsset
    need: FrameNeed


class Picture(NamedTuple):
    """An sRGB JPEG, upright, holding pixels only."""
    jpeg: bytes
    width: int
    height: int


class MediaWork(Protocol):
    """Asking twice gives the same answer, so what was lost is asked again. Giving up on an answer stops the work."""

    async def picture(self, wanted: PictureWanted) -> Picture:
        """NotDone."""
        ...


__all__ = ["PICTURE_BYTES", "PICTURE_RECIPE", "REASONS", "MediaWork", "NotDone", "Picture", "PictureWanted", "Reason",
           "last_word", "reason_of"]
