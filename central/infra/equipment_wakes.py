"""When the equipment changed: which Nodes are enrolled, which Frame each Output carries, what a Frame is
called or where it hangs, or which switch is a display's. Its writers are few and all Central's own: the Registry's equipment writes (a bind,
an unbind, a move, a turn, a retirement), an enrolment, a Frame made, named or removed, a display's power
settings (display_store.py `set_power_settings`), and a Node with a
serial recorded for the first time (central/fleet/device_fence.py). Each notifies in its own transaction, so
PostgreSQL sends it only when that commits.

What is built from the equipment waits here and nowhere else: FleetHub's look, Central's state on its hub and
each process's watch of every Node (central/node_bus_wiring.py, central/app.py). None of them is built from a
plan, a grant or a Player's readiness, whose commits have a channel of their own
(central/infra/player_state_wakes.py) and come many times a minute while the wall plays."""
from __future__ import annotations

from typing import Any, Final

EQUIPMENT_CHANNEL: Final = "photo_wall_equipment"     # payload: empty


def notify_equipment_if_written_in(conn: Any) -> None:
    """Wake whoever waits on the equipment when the caller's transaction commits, if it wrote anything (it
    holds a transaction id); nothing for one that only read."""
    conn.execute("SELECT pg_notify(%s, '') WHERE pg_current_xact_id_if_assigned() IS NOT NULL",
                 (EQUIPMENT_CHANNEL,))


__all__ = ["EQUIPMENT_CHANNEL", "notify_equipment_if_written_in"]
