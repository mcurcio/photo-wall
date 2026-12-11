"""A Node and its Player, joined in one place (decision 0038, step 4).

Central's records of an HDMI port and the Frame bound to it belong to the Node (`device_id`). Its
Player is a program on it, one to one (`players.device_id` is unique), and only what is the Player's
own hangs off the Player: its enrolment, session, plans, readiness and losses. A reader that has a
port or a Frame and must name the Player, or has a Player and needs its ports, asks here.

The one home of "enrolled and not retired": a Node is retired, and its Player with it, in
`devices.retired_at` alone (step 8). A reader that takes a row lock locks the Player's row and never
the Node's (`FOR UPDATE OF p`, `FOR SHARE OF p`): a retirement writes the Node's row first.

A writer of a Node's ports and Frames (the Output report judge, a bind, an enrolment) holds the Node's
row first (`hold_node_in`), after the Node's fence and before `frames`, `players` or `outputs`, so two
of them take those rows one after the other and never in opposite orders.
"""
from __future__ import annotations

from typing import Any, Final, Literal

_PLAYERS: Final = "players p JOIN devices node ON node.device_id = p.device_id"
# After FROM, or in brackets after JOIN: every Player whose Node is not retired, as `p`.
ENROLLED_PLAYERS: Final = f"{_PLAYERS} AND node.retired_at IS NULL"
# After a table or alias holding a Node's `device_id`, `.format(table=<it>)` joins the Node's
# enrolled (not retired) Player as `p`; all NULL when it has none, and for a retired Node.
NODE_S_PLAYER: Final = f"LEFT JOIN ({ENROLLED_PLAYERS}) ON p.device_id = {{table}}.device_id"


def every_player_in(conn: Any) -> list[dict[str, Any]]:
    """Every Player, a retired Node's too, as the inventory lists it: `retired_at` is its Node's."""
    return conn.execute("SELECT p.id,p.device_id,p.authority_epoch,p.registered_at,p.last_seen,node.retired_at,"  # noqa: S608
                        f"p.health FROM {_PLAYERS} ORDER BY p.registered_at,p.id").fetchall()


def player_of_node_in(conn: Any, device_id: str) -> str | None:
    """The Node's enrolled (not retired) Player; None when it has none."""
    row = conn.execute(f"SELECT p.id FROM {ENROLLED_PLAYERS} WHERE p.device_id=%s", (device_id,)).fetchone()  # noqa: S608
    return None if row is None else row["id"]


def node_of_player_in(conn: Any, player_id: str) -> str | None:
    """The Player's Node, retired or not (it never changes); None for an unknown Player."""
    row = conn.execute("SELECT device_id FROM players WHERE id=%s", (player_id,)).fetchone()
    return None if row is None else row["device_id"]


def hold_node_in(conn: Any, device_id: str, lock: Literal["FOR NO KEY UPDATE", "FOR SHARE"] = "FOR NO KEY UPDATE") -> bool:
    """Whether the Node is known and not retired, its `devices` row held (`lock`) when it is: the first row
    lock of every writer of its ports and Frames (module docstring)."""
    return conn.execute(f"SELECT 1 FROM devices WHERE device_id=%s AND retired_at IS NULL {lock}",  # noqa: S608
                        (device_id,)).fetchone() is not None


__all__ = ["ENROLLED_PLAYERS", "NODE_S_PLAYER", "every_player_in", "hold_node_in", "node_of_player_in",
           "player_of_node_in"]
