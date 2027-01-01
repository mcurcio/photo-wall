"""What may be asked of media work, and every way it can fail (decision 0068)."""
from __future__ import annotations

from typing import Final, Literal, NamedTuple, Protocol

from central.photo_library.model import LibraryAsset
from central.photo_library.rendition import FrameNeed
from contracts.models import Model

Reason = Literal["gone", "unreadable", "library-away", "busy", "lost"]
"""`gone`: the photo is not in the library as it was asked for. `unreadable`: nothing can be made of this photo here.
`library-away`: the library does not answer, or refuses. `busy`: no room for another now. `lost`: the work, or whoever
was doing it, ended without an answer. All but the first two may go better later, or elsewhere."""
REASONS: Final[tuple[Reason, ...]] = ("gone", "unreadable", "library-away", "busy", "lost")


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


__all__ = ["REASONS", "MediaWork", "NotDone", "Picture", "PictureWanted", "Reason"]
