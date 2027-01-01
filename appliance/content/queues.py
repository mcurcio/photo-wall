"""Each Frame's queue as Content keeps it (decision 0063): which photos it holds, which of them were shown,
and which one a new photo takes the place of. Pure: no Immich, file or bus.

A photo's place in the list never moves, so the Player goes on where it was. A photo on screen is not
replaced; one that was shown is, one for one, when a new one has been found, and before any of those, one
picked for a choice that no longer holds (another source, another shape of Frame). Until then all stay: a
Pi that cannot reach Immich goes round the photos it has. Once Immich has answered with all it has for the
new choice, what was picked for another goes. A photo is in one Frame's queue; a Frame with none may take
one from a Frame with several.
"""
from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping
from typing import Final

from central.photo_library.model import LibraryRef
from central.photo_library.own_show import OwnFrame, OwnShowSetup
from contracts.identifiers import Identifier
from contracts.models import Model
from contracts.own_show import OwnPhoto, OwnQueue, OwnShows
from contracts.wire_codec import encode

QUEUE_PHOTOS: Final = 12
"""How many photos a Frame's queue holds: how long a Pi goes without repeating one while Immich is away."""


class HeldPhoto(Model):
    """`choice`: what it was picked for (`choice_of`). `shown`: it has been up, and is no more."""
    upstream_id: LibraryRef
    photo: OwnPhoto
    choice: str
    shown: bool = False


class Queues(Model):
    """By Output; an Output is absent until it holds a photo."""
    frames: dict[Identifier, tuple[HeldPhoto, ...]] = {}

    def held(self) -> tuple[HeldPhoto, ...]:
        return tuple(photo for frame in self.frames.values() for photo in frame)


def choice_of(setup: OwnShowSetup, frame: OwnFrame) -> str:
    """The digest of everything a photo is picked by on this Frame but the Never show list, which `kept_for`
    applies at once."""
    asked = {"query": setup.query.canonical(), "bound_user": setup.library.bound_user, "fit": setup.fit.model_dump(mode="json"),
             "crop_limit": setup.crop_limit, "target": frame.target.model_dump(mode="json")}
    return hashlib.sha256(encode(asked, 1 << 20, "choice")).hexdigest()


def kept_for(queues: Queues, setup: OwnShowSetup) -> Queues:
    """What a new setup leaves: every photo of a Frame this Pi still has, but one on the Never show list."""
    never = set(setup.never)
    kept = {output: tuple(photo for photo in queues.frames.get(output, ()) if photo.upstream_id not in never)
            for output in (frame.binding.output_id for frame in setup.frames)}
    return Queues(frames={output: photos for output, photos in kept.items() if photos})


def presented(queues: Queues, before: Mapping[str, str], now: Mapping[str, str]) -> Queues:
    """Each photo that was up on its Frame (`before`: Output to asset id) and is no more (`now`) was shown."""
    return Queues(frames={output: tuple(
        photo.model_copy(update={"shown": True})
        if photo.photo.variant.asset_id == before.get(output) != now.get(output) else photo
        for photo in photos) for output, photos in queues.frames.items()})


def _worth(photo: HeldPhoto, choice: str) -> int:
    """0: picked for another choice; 1: shown; 2: still to come."""
    return 0 if photo.choice != choice else 1 if photo.shown else 2


def _may_go(photos: tuple[HeldPhoto, ...], choice: str, up: str | None) -> list[int]:
    """The places a new photo may take, the least worth keeping first."""
    places = [place for place, photo in enumerate(photos)
              if photo.photo.variant.asset_id != up and _worth(photo, choice) < 2]
    return sorted(places, key=lambda each: _worth(photos[each], choice))


def wanted(queues: Queues, output: str, choice: str, *, up: str | None) -> int:
    """How many new photos the Frame can take now."""
    photos = queues.frames.get(output, ())
    return QUEUE_PHOTOS - len(photos) + len(_may_go(photos, choice, up))


def has(queues: Queues, output: str, choice: str) -> bool:
    return any(photo.choice == choice for photo in queues.frames.get(output, ()))


def not_wanted(queues: Queues, output: str, choice: str, *, up: Collection[str]) -> set[str]:
    """The upstream ids an ask for the Frame leaves out: what it holds for this choice (one it holds for
    another may be found again, and is then judged anew), and what the other Frames hold. A Frame with
    nothing of its choice is lent one of another's that holds several, never one that is `up`."""
    lent = not has(queues, output, choice)
    return {photo.upstream_id for frame, photos in queues.frames.items() for photo in photos
            if (photo.choice == choice if frame == output
                else not lent or len(photos) == 1 or photo.photo.variant.asset_id in up)}


def taken(queues: Queues, output: str, new: HeldPhoto, *, up: str | None) -> Queues:
    """`new` in the list: in its own place when it is listed already, else at the end while there is room,
    else in place of the least worth keeping, never the one `up`. Unchanged when none may go. Another Frame
    that listed it lists it no more."""
    queues = Queues(frames={frame: kept for frame, photos in queues.frames.items() if (kept := photos if frame == output
                            else tuple(photo for photo in photos if photo.upstream_id != new.upstream_id))})
    photos = queues.frames.get(output, ())
    if any(photo.upstream_id == new.upstream_id for photo in photos):
        return _with(queues, output, (new if photo.upstream_id == new.upstream_id else photo for photo in photos))
    if len(photos) < QUEUE_PHOTOS:
        return _with(queues, output, (*photos, new))
    places = _may_go(photos, new.choice, up)
    return _with(queues, output, (*photos[:places[0]], new, *photos[places[0] + 1:])) if places else queues


def settled(queues: Queues, output: str, choice: str) -> Queues:
    """Immich answered, and has no more for this Frame than it holds, or nothing at all: what was picked for
    another choice goes."""
    return _with(queues, output, tuple(photo for photo in queues.frames.get(output, ()) if photo.choice == choice))


def _with(queues: Queues, output: str, photos: Iterable[HeldPhoto]) -> Queues:
    frames = {**queues.frames, output: tuple(photos)}
    return Queues(frames={each: held for each, held in frames.items() if held})


def stated(setup: OwnShowSetup, queues: Queues) -> OwnShows:
    """What the Player is told."""
    return OwnShows(player_id=setup.player_id, bindings=tuple(frame.binding for frame in setup.frames), queues=tuple(
        OwnQueue(output_id=output, photos=tuple(held.photo for held in photos), seconds=setup.seconds, lead=setup.lead)
        for output, photos in sorted(queues.frames.items())))


def files_of(queues: Queues) -> frozenset[str]:
    return frozenset(photo.photo.variant.sha256 for photo in queues.held())
