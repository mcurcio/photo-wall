"""When a release, a deployment, a Node's version, Install or reboot changed, or a fetch of a file
a deployment is made of ended, well or not (central/infra/outcomes.py): its
writer notifies in the same transaction (`notify_releases_in`). Central's hub state and FleetHub's look, which
moves a running Install on, wake on it (central/node_bus_wiring.py), never a timer of their own."""
from __future__ import annotations

from typing import Any, Final

RELEASES_CHANNEL: Final = "photo_wall_releases"   # payload: empty


def notify_releases_in(conn: Any) -> None:
    """Wake whoever LISTENs RELEASES_CHANNEL when the caller's transaction commits (nothing when it
    rolls back, a savepoint's included)."""
    conn.execute("SELECT pg_notify(%s, '')", (RELEASES_CHANNEL,))


__all__ = ["RELEASES_CHANNEL", "notify_releases_in"]
