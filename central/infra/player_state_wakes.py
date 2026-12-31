"""When a Player's state may have changed, so Central's session socket pushes it then and only then
(2026-11-16: the socket re-read and re-sent an unchanged state every half second, each a delivery
under the fleet-wide Coordination lock). Event-driven, never a timer.

The event: a transaction that holds the Coordination lock and wrote (`notify_if_written_in`, the
last statement of the Coordinator's and the Registry's writing transactions). Everything a
Player's state is projected from (its configuration, plan offers, grants, revocations,
its enrollment) is written under that lock, so its commit is the one moment a state
can change. A transaction that wrote nothing (a read of an unchanged state) notifies nothing,
so a delivery that wakes a socket never wakes it again. PostgreSQL sends the NOTIFY only when the
transaction commits; one rolled back sends none. Every Central process hears it on its own LISTEN
(central/infra/commit_wakes.py `CommitWakes`), whichever process wrote.

The scheduler hears it too, but for what a tick of its own wrote (`BY_THE_TICK`): a tick plans over the
Runtime it just moved on, and planning the same wall again a second later finds nothing more to do. The
exception, a Player that tick left out and the next one may serve, it says itself, by when to tick next
(central/coordination.py `Advance.wake_at`).

Each woken socket reads its Player's state again and sends it only when its delivery changed. The
Player never polls (decision 0034): the LISTEN wakes every socket on each (re)connect, since a
NOTIFY sent while none listened is lost.
"""
from __future__ import annotations

from typing import Any, Final

from central.actor import Actor

PLAYER_STATE_CHANNEL: Final = "photo_wall_player_state"     # payload: empty, or BY_THE_TICK
BY_THE_TICK: Final = "tick"     # the scheduler's own tick wrote it: every reader but the scheduler wakes


def notify_if_written_in(conn: Any, *, by: Actor | None = None) -> None:
    """Wake every Central's Player state sockets when the caller's transaction commits, if it
    wrote anything (it holds a transaction id); nothing for a transaction that only read. `by`: who
    wrote it, as its audit fields say; the scheduler's own writes say so (`BY_THE_TICK`)."""
    conn.execute("SELECT pg_notify(%s, %s) WHERE pg_current_xact_id_if_assigned() IS NOT NULL",
                 (PLAYER_STATE_CHANNEL, BY_THE_TICK if by == "scheduler" else ""))


__all__ = ["BY_THE_TICK", "PLAYER_STATE_CHANNEL", "notify_if_written_in"]
