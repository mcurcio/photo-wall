"""When a Player's state may have changed, so Central's session socket pushes it then and only then
(2026-11-16: the socket re-read and re-sent an unchanged state every half second, each a delivery
under the fleet-wide Coordination lock). Event-driven, never a timer.

The event: a transaction that holds the Coordination lock and wrote (`notify_if_written_in`, the
last statement of the Coordinator's and the Registry's writing transactions). Everything a
Player's state is projected from (its configuration, plan offers, grants, revocations, the
Identify cue, its enrollment) is written under that lock, so its commit is the one moment a state
can change. A transaction that wrote nothing (a read of an unchanged state) notifies nothing,
so a delivery that wakes a socket never wakes it again. PostgreSQL sends the NOTIFY only when the
transaction commits; one rolled back sends none. Every Central process hears it on its own LISTEN
(central/infra/commit_wakes.py `CommitWakes`), whichever process wrote; the scheduler hears it too.

Each woken socket reads its Player's state again and sends it only when its delivery changed. The
Player never polls (decision 0034): the LISTEN wakes every socket on each (re)connect, since a
NOTIFY sent while none listened is lost.
"""
from __future__ import annotations

from typing import Any, Final

PLAYER_STATE_CHANNEL: Final = "photo_wall_player_state"     # payload: empty (every Player)


def notify_if_written_in(conn: Any) -> None:
    """Wake every Central's Player state sockets when the caller's transaction commits, if it
    wrote anything (it holds a transaction id); nothing for a transaction that only read."""
    conn.execute("SELECT pg_notify(%s, '') WHERE pg_current_xact_id_if_assigned() IS NOT NULL",
                 (PLAYER_STATE_CHANNEL,))


__all__ = ["PLAYER_STATE_CHANNEL", "notify_if_written_in"]
