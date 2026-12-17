"""The lamp tables a display setup run measures (decision 0041 §5; migration 142 `lamp_tables`), read
by the room-lights document as each light's dimming response. One read, shared by the display setup
store (which writes them) and the room-light store (which reads them), so neither imports the other.

The response is a lamp's own: its shape (the share of its full light at each level) is the same at
every Frame, so the document, the same for every Pi, takes each light's newest table from any Frame.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from central.display_setup.model import LampTable, lamp_of


def lamp_tables_in(conn: Any, frame_id: str | None = None) -> dict[str, LampTable]:
    """Each room light's table at `frame_id` (when None: each light's newest, from any Frame)."""
    if frame_id is None:
        rows = conn.execute("SELECT DISTINCT ON (light_id) light_id, lamp FROM lamp_tables"
                            " ORDER BY light_id, at DESC").fetchall()
    else:
        rows = conn.execute("SELECT light_id, lamp FROM lamp_tables WHERE frame_id=%s", (frame_id,)).fetchall()
    return {row["light_id"]: lamp_of(row["light_id"], row["lamp"]) for row in rows}


def responses_in(conn: Any) -> dict[str, Callable[[float], float]]:
    """Each measured light's response: stated brightness share (0..1) -> share of its full light."""
    return {light_id: (lambda share, table=table: table.share(share * 100.0))
            for light_id, table in lamp_tables_in(conn).items()}


__all__ = ["lamp_tables_in", "responses_in"]
