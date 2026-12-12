"""Home's document (decision 0036, "Home's read"). Pure.

Instants are Central's clock (seconds since the epoch). Every value is a code, an id or a name a
person typed; the console words the codes.
"""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field

from central.frame_status.model import FrameStatus, HouseStatus, Override
from central.wall_actions.model import WallAsk
from contracts.identifiers import Identifier
from contracts.models import Instant, Model
from contracts.node_state import Presenting

# The kinds of request that can win a Frame: central/why/model.py `ContentKind`, restated because
# that module's imports reach central.fleet; tests/test_frame_status_policy.py holds the two equal.
PlayingKind = Literal["program", "show-now", "default-scene"]


class Playing(Model):
    """What plays: the request that wins (a Program's window, the Default Scene or Show now), its
    Scene, its name (the Program's; else the Scene id) and when it ends by itself (None: no end
    known)."""
    kind: PlayingKind
    scene_id: Identifier
    program_id: Identifier | None = None
    name: str
    until: Instant | None = None


class Upcoming(Model):
    """What follows: the Program whose next window starts first, and when."""
    program_id: Identifier
    scene_id: Identifier
    name: str
    at: Instant


class NowNext(Model):
    """One Wall's now and next: what plays on most of its Frames, and what follows on any of them."""
    surface_id: Identifier
    now: Playing | None = None
    next: Upcoming | None = None


class FramePhoto(Model):
    """The photo Central's plan shows on a Frame now (decision 0036, As built: slice 3): the layer on
    screen (`assignment_id`: a tile's "Sent, waiting for the Frame" ends once it differs from the
    skipped one and is `presented`), its photo (`asset_id`, for Never show and its thumbnail), since
    when, whether it is secured (placed by hand: Skip is not offered, Never show waits for the next Run)
    and whether its Player presents that layer now (decision 0039: the served `FramePlace.presenting`
    names this `assignment_id`; central/frame_status/policy.py `presented`). Not a status: the Frame's word stays
    `FrameStatus`'s."""
    assignment_id: Identifier
    asset_id: Identifier
    since: Instant
    secured: bool
    presented: bool


class FramePlace(Model):
    """One Frame on its Wall: its name, where it hangs (its top-left, millimetres) and its size as
    it hangs (None: not known), its Node (None: none), what plays on it, the photo Central's plan
    shows on it now (None: none), what its Player states it presents there now (`presenting`,
    decision 0039: contracts/node_state.py `Presenting` as the Player stated it, served only while
    the Frame shows by contracts/layers.py `frame_showing`, central/frame_status/policy.py
    `live_photo`, so a stopped Player's or an unreached Node's last statement is never served; its
    picture is Central's `GET /v1/operator/library/thumbnails/{asset_id}`, never an Immich address;
    the Node's word, not Central's plan, so it may differ from `photo` while a change is on its way;
    None: nothing presented, or nobody can tell), what may be asked of it now (`can`, sorted, by
    central/wall_actions/policy.py `asks`; never Restart or Reboot, which are the Node page's) and its
    status."""
    frame_id: Identifier
    name: str
    x_mm: float
    y_mm: float
    size_mm: tuple[float, float] | None
    device_id: Identifier | None = None
    playing: Playing | None = None
    photo: FramePhoto | None = None
    presenting: Presenting | None = None
    can: tuple[WallAsk, ...] = ()
    status: FrameStatus


class WallView(Model):
    """One Wall and its Frames, in Frame id order."""
    surface_id: Identifier
    name: str
    room: str
    frames: tuple[FramePlace, ...]


class HomeView(Model):
    """Home's one document. `change` moves when anything else in it does (`home_view`): the
    console asks with `If-None-Match` on it, so an unchanged wall costs no body. Nothing here
    assumes polling: a push stream sends the same document."""
    change: Annotated[int, Field(ge=0)]
    house: HouseStatus
    walls: tuple[WallView, ...]
    overrides: tuple[Override, ...]
    now_next: tuple[NowNext, ...]


def home_view(*, house: HouseStatus, walls: tuple[WallView, ...], overrides: tuple[Override, ...],
              now_next: tuple[NowNext, ...]) -> HomeView:
    """The document with its change number: 48 bits of the SHA-256 of everything else in it, as
    canonical JSON (whole in a JavaScript number), so equal documents carry equal numbers across
    reads, processes and restarts."""
    body = HomeView(change=0, house=house, walls=walls, overrides=overrides, now_next=now_next)
    canonical = json.dumps(body.model_dump(mode="json", exclude={"change"}), sort_keys=True, separators=(",", ":"))
    return body.model_copy(update={"change": int.from_bytes(hashlib.sha256(canonical.encode()).digest()[:6], "big")})


__all__ = ["FramePhoto", "FramePlace", "HomeView", "NowNext", "Playing", "PlayingKind", "Upcoming", "WallView", "home_view"]
