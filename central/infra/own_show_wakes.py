"""Waking the sender of the Nodes' own shows (central/infra/own_show_sender.py) from app code, in the caller's
transaction. Its own module, so each store that holds a part of a setup (a source, the Never show list, the
photo fit, a library's key) wakes it without an import cycle."""
from __future__ import annotations

from typing import Any, Final

OWN_SHOWS_CHANNEL: Final = "photo_wall_own_shows"     # payload: empty; what an own show is made of changed


def notify_own_shows_in(conn: Any) -> None:
    """Wake the sender when the caller's transaction commits."""
    conn.execute("SELECT pg_notify(%s, '')", (OWN_SHOWS_CHANNEL,))


__all__ = ["OWN_SHOWS_CHANNEL", "notify_own_shows_in"]
