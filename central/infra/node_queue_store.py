"""What Central's database knows of a Frame's queue (central/node_queues/ports.py QueueFacts): whose it is, and each
photo's two ids. It reads, and writes nothing."""
from __future__ import annotations

from collections.abc import Collection, Mapping

from central.actor import Actor
from central.db import Database
from central.infra.operator_session_store import operator_names_in
from central.infra.photo_library_store import WANTED_POOL
from central.node_queues.model import QueuePhoto
from central.node_queues.ports import QueueFrame
from central.photo_library.model import SourceQuery

_IN_A_SOURCE = ("FROM photo_pool_rows r JOIN photo_pools p USING (pool_key) JOIN library_assets a USING (asset_id) "
                f"WHERE a.connection_ref=%s AND r.outcome='in_pool' AND {WANTED_POOL} ")


class PgQueueFacts:
    def __init__(self, db: Database) -> None:
        self._db = db

    def frame(self, frame_id: str) -> QueueFrame | None:
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT f.device_id,s.query->>'connection_ref' AS library FROM frames f "
                "LEFT JOIN own_shows o ON o.device_id=f.device_id "
                "LEFT JOIN media_sources s ON s.source_ref=o.source_ref WHERE f.id=%s", (frame_id,)).fetchone()
        return None if row is None else QueueFrame(device_id=row["device_id"], library=row["library"])

    def library_ids(self, library: str, asset_ids: Collection[str]) -> Mapping[str, str]:
        with self._db.transaction() as conn:
            rows = conn.execute(f"SELECT DISTINCT r.asset_id,r.upstream_id::text AS upstream_id {_IN_A_SOURCE}"  # noqa: S608
                                "AND a.kind='image' AND r.asset_id=ANY(%s)", (library, list(asset_ids))).fetchall()
        return {row["asset_id"]: row["upstream_id"] for row in rows}

    def photos(self, library: str, library_ids: Collection[str]) -> Mapping[str, QueuePhoto]:
        with self._db.transaction() as conn:
            rows = conn.execute("SELECT DISTINCT r.asset_id,r.upstream_id::text AS upstream_id,"  # noqa: S608
                                f"a.taken_at,a.width,a.height {_IN_A_SOURCE}AND a.upstream_id=ANY(%s::uuid[])",
                                (library, list(library_ids))).fetchall()
        return {row["upstream_id"]: QueuePhoto(asset_id=row["asset_id"], taken_at=row["taken_at"], width=row["width"],
                                               height=row["height"]) for row in rows}

    def source(self, source_ref: str) -> SourceQuery | None:
        with self._db.transaction() as conn:
            row = conn.execute("SELECT query FROM media_sources WHERE source_ref=%s AND head AND NOT deleted "
                               "AND query IS NOT NULL", (source_ref,)).fetchone()
        return None if row is None else SourceQuery.model_validate(row["query"])

    def names(self, actors: Collection[Actor]) -> Mapping[Actor, str]:
        with self._db.transaction() as conn:
            return operator_names_in(conn, actors)


__all__ = ["PgQueueFacts"]
