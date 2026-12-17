"""When Home's document may have changed (decision 0039, the live map), so the console reads it at once:
the commit that stored a Frame's newly presented layer (`PresentingWakes`, in the worker's link store)
and the scheduler's commit that kept a Frame's new word (central/infra/frame_status_store.py
`PgFrameStatus.record`) notify Home's channel. PostgreSQL sends the NOTIFY only when the transaction
commits; one rolled back sends none.

Central's web process listens (central/app.py, `CommitWakes` on HOME_CHANNEL) and its changes stream
sends the event `home` (central/home_routes.py). The NOTIFY carries nothing: Home's document stays the
one read (Event Notification). Nothing else listens: a presented photo never wakes the scheduler or a
Player.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from central.infra.frames_changes import FramesChanges
from contracts.node_state import FRAMES_KEY, PLAYER_LINE, FrameReports
from nodeapi.buffers import state_prefix
from nodeapi.pull import Read

HOME_CHANNEL: Final = "photo_wall_home"     # payload: empty

_FRAMES: Final = state_prefix(PLAYER_LINE) + FRAMES_KEY


def notify_home_in(conn: Any) -> None:
    """Tell every listener of Home's changes, when the caller's transaction commits, that Home's
    document may have changed (decision 0039)."""
    conn.execute("SELECT pg_notify(%s, '')", (HOME_CHANNEL,))


def _presented(reports: FrameReports) -> tuple[tuple[object, ...], ...]:
    """The layer each Frame of a `frames` value presents, as Home serves it."""
    return tuple((each.frame_id, each.generation, each.output_id,
                  None if each.presenting is None else each.presenting.assignment_id) for each in reports.frames)


class PresentingWakes:
    """RecordJudge (central/infra/node_link_store.py) for the Player line's state stream: one
    `notify_home_in` in the commit that stored a `frames` value whose presented layers differ from
    the last one's, by `FramesChanges` over (frame_id, generation, output_id,
    presenting.assignment_id or None) per Frame. A change of the light, or of anything else in the
    report, wakes nobody."""

    def __init__(self) -> None:
        self._frames = FramesChanges(_presented)

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        if self.changed(device_id, items):
            notify_home_in(conn)

    def changed(self, device_id: str, items: Sequence[Read]) -> bool:
        """Whether `items` change a layer a Frame presents: the one rule, which the web process's mirror
        wakes Home by too (decision 0042)."""
        return any([item.subject == _FRAMES and self._frames.changed(device_id, item) for item in items])


__all__ = ["HOME_CHANNEL", "PresentingWakes", "notify_home_in"]
