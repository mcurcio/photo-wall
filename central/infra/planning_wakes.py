"""When what a planning pass can place changed on the media's side: a prepared copy made, or a photo's
key content measured. The commit that recorded it notifies (`notify_planning_input_in`), so Central's
scheduler plans with it when it lands, not at its next renewal step (the bench of 2026-12-13: a Run that
started while its Scene's copies were being made held stand-ins past the copies' arrival). PostgreSQL
sends the NOTIFY only when the transaction commits.

Only the scheduler listens (central/app.py): a Player's session socket waits on its own channel
(central/infra/player_state_wakes.py), and the pass the wake starts offers it whatever changed."""
from __future__ import annotations

from typing import Any, Final

PLANNING_INPUTS_CHANNEL: Final = "photo_wall_planning_inputs"     # payload: empty


def notify_planning_input_in(conn: Any) -> None:
    """Wake the scheduler when the caller's transaction commits: a planning pass may now place what
    it could not."""
    conn.execute("SELECT pg_notify(%s, '')", (PLANNING_INPUTS_CHANNEL,))


__all__ = ["PLANNING_INPUTS_CHANNEL", "notify_planning_input_in"]
