"""The wall actions' repository (decision 0036, As built: slice 3; migration 141): the tables
`frame_skips`, `frame_pauses` and `never_show`, each row with its audit fields, read and written here
alone. Implements central/wall_actions/ports.py `WallActionCommands` (each in its own transaction under
the Coordination lock, ending with `notify_if_written_in`) and `WallActionReads` (in the caller's
transaction: Coordination's planning pass and Home's read).

- `frame_skips`: one row per Skip or Previous (`skip_id` the request id), kept until the span it
  replaced has ended, then trimmed by the scheduler's retention.
- `frame_pauses`: one row per pause (`pause_id` the request id), its held layers as JSON, `ended_at`
  set by Carry on (never deleted while in force; trimmed a day after it ended).
- `never_show`: one row per listed photo, keyed by its connection and Immich asset (every revision),
  `entry_id` the request id; Show again deletes the row (the list holds what is listed now, and each
  change is one `events` row of kind 'never-show', kept a week).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from central.actor import Actor
from central.db import Database
from central.wall_actions.model import (
    FrameNow,
    NeverShowAdded,
    NeverShowListView,
    PauseView,
    SkipAccepted,
    SkipKind,
    WallActions,
)
from contracts.time import Clock


class PgWallActions:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db, self._clock = db, clock

    # WallActionCommands
    def skip(self, frame_id: str, request_id: UUID, kind: SkipKind, *, by: Actor) -> SkipAccepted:
        ...

    def pause(self, frame_ids: tuple[str, ...], request_id: UUID, seconds: int, *, by: Actor) -> PauseView:
        ...

    def carry_on(self, pause_id: UUID, *, by: Actor) -> PauseView:
        ...

    def never_show(self, asset_id: str, request_id: UUID, *, by: Actor) -> NeverShowAdded:
        ...

    def show_again(self, entry_id: UUID, *, by: Actor) -> None:
        ...

    def never_show_list(self) -> NeverShowListView:
        ...

    # WallActionReads
    def actions_in(self, conn: Any, now: float) -> WallActions:
        ...

    def frames_now_in(self, conn: Any, now: float) -> Mapping[str, FrameNow]:
        ...

    def pauses_in(self, conn: Any, now: float) -> tuple[PauseView, ...]:
        ...


__all__ = ["PgWallActions"]
