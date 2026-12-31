"""The lamp tables a display setup run measures (decision 0041 §5; migration 143 `lamp_tables`), read
by the room-lights document as each light's dimming response. One read, shared by the display setup
store (which writes them) and the room-light store (which reads them), so neither imports the other.

A light nobody measured may have a dimming found by eye (`lamp_dimming`, decision 0048: its light at a
stated level is level ^ power); a measured table stands before it.

The response is a lamp's own: its shape (the share of its full light at each level) is the same at
every Frame, so the document, the same for every Pi, takes each light's newest table from any Frame.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from central.actor import Actor
from central.display_setup.model import LampTable, lamp_of


def lamp_tables_in(conn: Any, frame_id: str | None = None) -> dict[str, LampTable]:
    """Each room light's table at `frame_id` (when None: each light's newest, from any Frame)."""
    if frame_id is None:
        rows = conn.execute("SELECT DISTINCT ON (light_id) light_id, lamp FROM lamp_tables"
                            " ORDER BY light_id, at DESC").fetchall()
    else:
        rows = conn.execute("SELECT light_id, lamp FROM lamp_tables WHERE frame_id=%s", (frame_id,)).fetchall()
    return {row["light_id"]: lamp_of(row["light_id"], row["lamp"]) for row in rows}


def dimming_changed_in(conn: Any, frame_id: str, powers: Mapping[str, float]) -> bool:
    """Whether `write_dimming_in` would change anything."""
    stored = conn.execute("SELECT light_id, power, frame_id FROM lamp_dimming WHERE frame_id=%s OR light_id=ANY(%s)",
                          (frame_id, list(powers))).fetchall()
    return {(row["light_id"], row["power"], row["frame_id"]) for row in stored} != {
        (light, power, frame_id) for light, power in powers.items()}


def write_dimming_in(conn: Any, frame_id: str, powers: Mapping[str, float], *, now: float, by: Actor) -> None:
    """The dimming found by eye at the Frame is `powers` and nothing else; a light another Frame found
    takes this newer one."""
    conn.execute("DELETE FROM lamp_dimming WHERE frame_id=%s AND NOT light_id=ANY(%s)", (frame_id, list(powers)))
    for light, power in powers.items():
        conn.execute(
            "INSERT INTO lamp_dimming (light_id, power, frame_id, created_at, created_by, changed_at, changed_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (light_id) DO UPDATE SET power=EXCLUDED.power, "
            "frame_id=EXCLUDED.frame_id, changed_at=EXCLUDED.changed_at, changed_by=EXCLUDED.changed_by",
            (light, power, frame_id, now, by, now, by))


def measured_responses_in(conn: Any) -> dict[str, Callable[[float], float]]:
    """Each measured light's response: stated brightness share (0..1) -> share of its full light."""
    return {light_id: (lambda share, table=table: table.share(share * 100.0))
            for light_id, table in lamp_tables_in(conn).items()}


def responses_in(conn: Any) -> dict[str, Callable[[float], float]]:
    """Every light's known response: measured, else found by eye."""
    found = {row["light_id"]: (lambda share, power=float(row["power"]): max(0.0, share) ** power)
             for row in conn.execute("SELECT light_id, power FROM lamp_dimming").fetchall()}
    return {**found, **measured_responses_in(conn)}


__all__ = ["dimming_changed_in", "lamp_tables_in", "measured_responses_in", "responses_in", "write_dimming_in"]
