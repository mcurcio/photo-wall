"""A Node and its Player, joined in one place (decision 0038, step 4).

Central's records of an HDMI port and the Frame bound to it belong to the Node (`device_id`). Its
Player is a program on it, one to one (`players.device_id` is unique), and only what is the Player's
own hangs off the Player: its enrolment, session, plans, readiness and losses. A reader that has a
port or a Frame and must name the Player, or has a Player and needs its ports, asks here.
"""
from __future__ import annotations

from typing import Any, Final

# After a table or alias holding a Node's `device_id`, `.format(table=<it>)` joins the Node's
# enrolled (not retired) Player as `p`; all NULL when it has none.
NODE_S_PLAYER: Final = "LEFT JOIN players p ON p.device_id = {table}.device_id AND p.retired_at IS NULL"
# The same, its retired Player included: the inventory lists a retired Player's ports under it.
NODE_S_PLAYER_OR_RETIRED: Final = "LEFT JOIN players p ON p.device_id = {table}.device_id"


def player_of_node_in(conn: Any, device_id: str) -> str | None:
    """The Node's enrolled (not retired) Player; None when it has none."""
    row = conn.execute("SELECT id FROM players WHERE device_id=%s AND retired_at IS NULL", (device_id,)).fetchone()
    return None if row is None else row["id"]


def node_of_player_in(conn: Any, player_id: str) -> str | None:
    """The Player's Node, retired or not (it never changes); None for an unknown Player."""
    row = conn.execute("SELECT device_id FROM players WHERE id=%s", (player_id,)).fetchone()
    return None if row is None else row["device_id"]


__all__ = ["NODE_S_PLAYER", "NODE_S_PLAYER_OR_RETIRED", "node_of_player_in", "player_of_node_in"]
