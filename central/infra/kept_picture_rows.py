"""What each of a Pi's displays is to keep (decision 0060), read from the rows Central stores: the Display's
stored picture (central/infra/picture_columns.py), its Frame's "Just for now" (frame_setup_rows.py) and the
identity last seen on the port. The document Central sends (display_store.py `output_documents`) and the
question which Pis have it (node_reach_store.py) read it alike."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from central.infra.frame_setup_rows import SETUP_COLUMNS, SETUP_JOIN, setup_hold
from central.infra.picture_columns import PICTURE_COLUMNS, stored_picture
from contracts.node_kept_pictures import KeptPicture
from contracts.node_output import OUTPUT_IDS, DisplayIdentity


def picture_to_keep(row: Mapping[str, Any], *, trying: int | None, now: float) -> KeptPicture | None:
    """What the display last seen on the port of `row` (its `output_id` and `display_identity`, the displays
    columns PICTURE_COLUMNS and SETUP_COLUMNS) keeps at `now`; None when none was, or it says nothing of
    itself. A hold that has ended is no hold."""
    identity = row["display_identity"]
    if row["output_id"] not in OUTPUT_IDS or identity is None or row["colour_temperature_kelvin"] is None:
        return None
    hold = setup_hold(row)
    return KeptPicture(row["output_id"], DisplayIdentity(*(identity[part] for part in ("maker", "product", "name", "serial"))), stored_picture(row),
                       None if hold is None or hold.until <= now else hold, trying)


def frame_pictures_in(conn: Any, now: float) -> dict[str, dict[str, KeptPicture]]:
    """device id -> Frame id -> what its display is to keep, for every Frame that has one on a Pi in use."""
    found: dict[str, dict[str, KeptPicture]] = {}
    for row in conn.execute(
            f"SELECT f.device_id, f.id AS frame_id, seen.output_id, seen.display_identity, {PICTURE_COLUMNS}, "  # noqa: S608
            f"{SETUP_COLUMNS} FROM frames f JOIN devices n ON n.device_id=f.device_id "
            "JOIN outputs seen ON seen.device_id=f.device_id AND seen.output_id=f.output_id "
            f"JOIN displays d ON d.id=seen.display_id {SETUP_JOIN} WHERE n.retired_at IS NULL "
            "ORDER BY f.device_id, f.id").fetchall():
        kept = picture_to_keep(row, trying=None, now=now)
        if kept is not None:
            found.setdefault(row["device_id"], {})[row["frame_id"]] = kept
    return found


__all__ = ["frame_pictures_in", "picture_to_keep"]
