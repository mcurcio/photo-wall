"""The wall actions' ports (decision 0036, As built: slice 3). PostgreSQL:
central/infra/wall_action_store.py `PgWallActions`.

Every command runs in one transaction that holds the Coordination lock (the one path to the plan:
docs/module-coordination.md), judges the request by `policy.refusal` over the Frame's `FrameNow` read
in it, records the action with its audit fields, and wakes the scheduler with its commit
(central/infra/player_state_wakes.py `notify_if_written_in`), whose next planning pass applies it. A
refused command writes nothing. Each takes the console's request id, so a repeat is one action
(`duplicate`).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol
from uuid import UUID

from central.actor import Actor
from central.wall_actions.model import (
    FrameNow,
    NeverShowAdded,
    NeverShowListView,
    PauseView,
    SkipAccepted,
    SkipKind,
    WallActions,
)


class WallActionRefused(Exception):
    """A command refused; nothing written. `code` is a `WallActionRefusal`, `frame_id` the Frame it
    names when there is one (a pause over several Frames is refused whole, naming the first)."""

    def __init__(self, code: str, *, frame_id: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.frame_id = frame_id


class WallActionCommands(Protocol):
    """The routes' side (central/wall_action_routes.py)."""

    def skip(self, frame_id: str, request_id: UUID, kind: SkipKind, *, by: Actor) -> SkipAccepted:
        """Record a Skip or a Previous of the Frame's photo now (`WallActionRefused` by `policy.refusal`)."""
        ...

    def pause(self, frame_ids: tuple[str, ...], request_id: UUID, seconds: int, *, by: Actor) -> PauseView:
        """Pause each Frame on its photo now for `seconds` (Central's clock), all or none."""
        ...

    def carry_on(self, pause_id: UUID, *, by: Actor) -> PauseView:
        """End a pause now (`ended_at`); `NOT_PAUSED` when none in force has that id."""
        ...

    def never_show(self, asset_id: str, request_id: UUID, *, by: Actor) -> NeverShowAdded:
        """List the photo; on each Frame showing it now, skip it where Skip is allowed, end the pause that
        holds it, and name the Frames where it stays (secured)."""
        ...

    def show_again(self, entry_id: UUID, *, by: Actor) -> None:
        """Take an entry off the list (Undo and Show again); `NOT_LISTED` when there is none."""
        ...

    def never_show_list(self) -> NeverShowListView:
        """The list, newest first."""
        ...


class WallActionReads(Protocol):
    """Coordination's and Home's side, each in the caller's transaction."""

    def actions_in(self, conn: Any, now: float) -> WallActions:
        """The skips and pauses still in force at `now` (a skip until the span it replaced has ended, a
        pause until its end), and every current asset id of a listed photo."""
        ...

    def frames_now_in(self, conn: Any, now: float) -> Mapping[str, FrameNow]:
        """Each enrolled Frame's `FrameNow` at `now`, from its Player's newest valid offer, the Runtime
        (whether the photo is placed by hand), shown history (Previous's photo) and the pauses."""
        ...

    def pauses_in(self, conn: Any, now: float) -> tuple[PauseView, ...]:
        """The pauses in force at `now`, as Home draws them."""
        ...


__all__ = ["WallActionCommands", "WallActionReads", "WallActionRefused"]
