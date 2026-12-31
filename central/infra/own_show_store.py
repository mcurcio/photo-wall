"""The Nodes' own shows over PostgreSQL (decision 0063; migration 171): `PgOwnShows` is the one writer of
`own_shows`, and `setups_in` works out what each Node's Content is to hold.

Only the worker calls `setups_in`: it reads the photo library's key, which goes to a Node in a method call
(central/infra/own_show_sender.py) and nowhere else."""
from __future__ import annotations

import logging
from collections.abc import Collection
from typing import Any, Final

from central.actor import Actor
from central.db import Database, TransactionClock
from central.infra.display_store import (
    DISPLAY_SIZE_COLUMNS,
    DISPLAY_SIZE_JOIN,
    POSITION_COLUMNS,
    SEEN_DISPLAY_JOIN,
    frame_outputs_in,
)
from central.infra.fit_settings_store import PgFitSettings
from central.infra.house_store import house_time_in
from central.infra.node_link_latest import latest_values_in, stated_values
from central.infra.node_players import ENROLLED_PLAYERS, hold_node_in
from central.installation_repository import output_binding
from central.own_shows.model import (
    OWN_FADE_SECONDS,
    OwnShowChoice,
    OwnShowHeld,
    OwnShowRefused,
    OwnShowView,
)
from central.photo_library.model import SourceQuery
from central.photo_library.own_show import OwnFrame, OwnLibrary, OwnShowSetup
from central.wall_plan.fit import fit_target
from contracts.own_show import (
    CONTENT_LINE,
    CONTENT_STATUS_KEY,
    ContentStatus,
    decode_content_status,
)

log = logging.getLogger(__name__)

OWN_SHOWS_CHANNEL: Final = "photo_wall_own_shows"     # payload: empty; what an own show is made of changed


def notify_own_shows_in(conn: Any) -> None:
    """Wake the sender when the caller's transaction commits."""
    conn.execute("SELECT pg_notify(%s, '')", (OWN_SHOWS_CHANNEL,))


def content_stated_in(conn: Any, device_id: str | None = None) -> dict[str, tuple[float, ContentStatus]]:
    """What each enrolled Node's Content last stated and when Central heard it, by device id; absent while it
    has stated nothing."""
    return stated_values(latest_values_in(conn, CONTENT_LINE, CONTENT_STATUS_KEY, device_id=device_id, of_players=False),
                         decode_content_status, "content status")


def nodes_showing_in(conn: Any, source_refs: Collection[str]) -> tuple[str, ...]:
    """The enrolled Nodes whose own show is one of these source revisions."""
    return tuple(row["device_id"] for row in conn.execute(
        "SELECT o.device_id FROM own_shows o JOIN devices d ON d.device_id=o.device_id AND d.retired_at IS NULL "
        "WHERE o.source_ref=ANY(%s) ORDER BY o.device_id", (list(source_refs),)).fetchall())


def revise_source_in(conn: Any, source_refs: Collection[str], source_ref: str, *, by: Actor, now: float) -> None:
    """A source saved again: its Nodes show the new revision."""
    conn.execute("UPDATE own_shows SET source_ref=%s,changed_at=%s,changed_by=%s WHERE source_ref=ANY(%s)",
                 (source_ref, now, by, list(source_refs)))
    notify_own_shows_in(conn)


def forget_node_in(conn: Any, device_id: str) -> None:
    """A Node retired: it has no show of its own any more."""
    conn.execute("DELETE FROM own_shows WHERE device_id=%s", (device_id,))


class PgOwnShows:
    """central.own_shows.ports OwnShows."""

    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def own_show(self, device_id: str) -> OwnShowView:
        with self._db.transaction() as conn:
            return self._view_in(conn, device_id)

    def keep(self, device_id: str, choice: OwnShowChoice, *, by: Actor) -> OwnShowView:
        with self._db.transaction() as conn:
            if not hold_node_in(conn, device_id, "FOR SHARE"):
                raise OwnShowRefused("unknown-node", 404)
            if conn.execute("SELECT 1 FROM media_sources WHERE source_ref=%s AND head AND NOT deleted "
                            "AND query IS NOT NULL FOR SHARE", (choice.source_ref,)).fetchone() is None:
                raise OwnShowRefused("unknown-source", 422)
            now = self._times.now_in(conn)
            conn.execute(
                "INSERT INTO own_shows(device_id,source_ref,seconds,created_at,created_by,changed_at,changed_by) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(device_id) DO UPDATE SET source_ref=EXCLUDED.source_ref,"
                "seconds=EXCLUDED.seconds,changed_at=EXCLUDED.changed_at,changed_by=EXCLUDED.changed_by "
                "WHERE (own_shows.source_ref,own_shows.seconds) IS DISTINCT FROM (EXCLUDED.source_ref,EXCLUDED.seconds)",
                (device_id, choice.source_ref, choice.seconds, now, by, now, by))
            notify_own_shows_in(conn)
            return self._view_in(conn, device_id)

    def stop(self, device_id: str) -> OwnShowView:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM own_shows WHERE device_id=%s", (device_id,))
            notify_own_shows_in(conn)
            return self._view_in(conn, device_id)

    @staticmethod
    def _view_in(conn: Any, device_id: str) -> OwnShowView:
        row = conn.execute(
            "SELECT o.source_ref,o.seconds,s.name FROM devices d LEFT JOIN own_shows o ON o.device_id=d.device_id "
            "LEFT JOIN media_sources s ON s.source_ref=o.source_ref WHERE d.device_id=%s AND d.retired_at IS NULL",
            (device_id,)).fetchone()
        if row is None:
            raise OwnShowRefused("unknown-node", 404)
        choice = None if row["source_ref"] is None else OwnShowChoice(source_ref=row["source_ref"], seconds=row["seconds"])
        _, status = content_stated_in(conn, device_id).get(device_id, (None, None))
        return OwnShowView(
            device_id=device_id, choice=choice, source_name=row["name"],
            held=None if status is None else OwnShowHeld(state=status.state, photos=status.photos,
                                                         told=(status.setup is None) == (choice is None)))


def setups_in(conn: Any) -> dict[str, OwnShowSetup]:
    """What each enrolled Node with an own show and a Frame to show it on is to hold, by device id. One whose
    source or library cannot be read has none, and is logged. It holds the library's key."""
    rows = conn.execute(
        "SELECT o.device_id,o.seconds,p.id AS player_id,s.query,c.connection_ref,c.url,c.api_key,c.immich_user "  # noqa: S608
        f"FROM own_shows o JOIN ({ENROLLED_PLAYERS}) ON p.device_id=o.device_id "
        "JOIN media_sources s ON s.source_ref=o.source_ref "
        "LEFT JOIN library_connections c ON c.connection_ref=s.query->>'connection_ref' "
        "ORDER BY o.device_id").fetchall()
    if not rows:
        return {}
    frames = _frames_in(conn, [row["device_id"] for row in rows])
    never: dict[str, list[str]] = {}
    for listed in conn.execute("SELECT connection_ref,upstream_id FROM never_show ORDER BY upstream_id").fetchall():
        never.setdefault(listed["connection_ref"], []).append(str(listed["upstream_id"]))
    fit, zone = PgFitSettings.fit_settings_in(conn), house_time_in(conn).zone
    found = {}
    for row in rows:
        device_id = row["device_id"]
        if device_id not in frames:
            continue                                                       # it feeds no Frame that is known
        if row["api_key"] is None:
            log.warning("own show of %s: its photo library has no address and key", device_id)
            continue
        user = row["immich_user"]
        try:
            found[device_id] = OwnShowSetup(
                player_id=row["player_id"], frames=tuple(frames[device_id]),
                query=SourceQuery.model_validate(row["query"]),
                library=OwnLibrary(connection_ref=row["connection_ref"], base_url=row["url"], api_key=row["api_key"],
                                   bound_user=None if user is None else user["user_ref"]),
                never=tuple(never.get(row["connection_ref"], ())), fit=fit, crop_limit=fit.crop_limit, zone=zone,
                seconds=row["seconds"], lead=OWN_FADE_SECONDS)
        except ValueError:                                                 # never its text: it can hold the key
            log.warning("own show of %s: its source could not be read", device_id)
    return found


def _frames_in(conn: Any, device_ids: list[str]) -> dict[str, list[OwnFrame]]:
    """Each Node's Frames whose shape is known, as Central places them now."""
    outputs = {frame.frame_id: frame for frame in frame_outputs_in(conn)}
    found: dict[str, list[OwnFrame]] = {}
    for row in conn.execute(
            f"SELECT f.*,{POSITION_COLUMNS},{DISPLAY_SIZE_COLUMNS} FROM frames f "  # noqa: S608
            f"{SEEN_DISPLAY_JOIN} {DISPLAY_SIZE_JOIN} WHERE f.device_id=ANY(%s) ORDER BY f.device_id,f.output_id",
            (device_ids,)).fetchall():
        target = fit_target(outputs[row["id"]])
        if target is not None:
            found.setdefault(row["device_id"], []).append(OwnFrame(binding=output_binding(row), target=target))
    return found


__all__ = ["OWN_SHOWS_CHANNEL", "PgOwnShows", "content_stated_in", "forget_node_in", "nodes_showing_in", "notify_own_shows_in",
           "revise_source_in", "setups_in"]
