"""The PostgreSQL `AssetRecords` (tables `assets` and `asset_references`, migration 021; audit
fields 121b, every write here by "central").

Every method runs inside the caller's transaction (`pg_connection(tx)`), so it blocks: call it
from a worker thread.

An asset row, once created, is never deleted here, and its produced facts are never cleared:
`retire` deletes only the reference. They are write-once for every content-keyed kind; a kind not
`keyed_by_content` (a library thumbnail) has them replaced by a later production.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from psycopg.types.json import Jsonb

from central.infra.planning_wakes import notify_planning_input_in
from central.infra.transactions import pg_connection
from central.kernel.assets import (
    Asset,
    AssetKey,
    AssetKind,
    AssetReady,
    AssetReference,
    MediaReady,
    OriginLocator,
)
from central.kernel.handling import ProducedFactsConflict
from central.kernel.transactions import Transaction
from contracts.time import Clock

_REFERENCE_COLUMNS = ("locator_url", "locator_sha256", "locator_size",
                      "expected_size", "expected_sha256")


def _reference(row: dict[str, Any]) -> AssetReference:
    return AssetReference(
        owner=row["owner"],
        locator=OriginLocator(row["locator_url"], sha256=row["locator_sha256"],
                              size=row["locator_size"]),
        expected_size=row["expected_size"],
        expected_sha256=row["expected_sha256"],
    )


def _produced(row: dict[str, Any]) -> AssetReady | None:
    """The produced facts; a media variant's carry its media facts (`produced_detail`, 087)."""
    if row["produced_sha256"] is None:
        return None
    detail = row.get("produced_detail")
    if detail is not None:
        because = detail.get("converted_because")
        return MediaReady(size=row["produced_size"], sha256=row["produced_sha256"], **{
            **detail, "converted_because": None if because is None else tuple(because)})
    return AssetReady(size=row["produced_size"], sha256=row["produced_sha256"])


def _detail(facts: AssetReady) -> Jsonb | None:
    """What a richer result adds to size and digest, stored beside them."""
    if not isinstance(facts, MediaReady):
        return None
    values = asdict(facts)
    del values["size"], values["sha256"]
    return Jsonb(values)


class PgAssetRecords:
    """Implements `central.kernel.ports.AssetRecords`."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock

    def get(self, tx: Transaction, key: AssetKey) -> Asset | None:
        conn = pg_connection(tx)
        row = conn.execute(
            "SELECT produced_size, produced_sha256, produced_detail, last_served_at FROM assets "
            "WHERE kind=%s AND identity=%s",
            (key.kind.value, key.identity),
        ).fetchone()
        if row is None:
            return None
        refs = conn.execute(
            "SELECT owner, locator_url, locator_sha256, locator_size, expected_size, "
            "expected_sha256 FROM asset_references WHERE kind=%s AND identity=%s "
            "ORDER BY created_at DESC, owner DESC",
            (key.kind.value, key.identity),
        ).fetchall()
        if not refs:  # a row whose references were all retired is not an asset
            return None
        return Asset(key=key, references=tuple(_reference(ref) for ref in refs),
                     produced=_produced(row), last_served_at=row["last_served_at"])

    def reference(self, tx: Transaction, key: AssetKey, ref: AssetReference) -> bool:
        conn = pg_connection(tx)
        now = self._clock.utc()
        conn.execute(
            "INSERT INTO assets (kind, identity, created_at, created_by, changed_at, changed_by) "
            "VALUES (%s, %s, %s, 'central', %s, 'central') ON CONFLICT (kind, identity) DO NOTHING",
            (key.kind.value, key.identity, now, now),
        )
        changed = ", ".join(f"{column} = EXCLUDED.{column}"
                            for column in (*_REFERENCE_COLUMNS, "changed_at", "changed_by"))
        differs = " OR ".join(f"asset_references.{column} IS DISTINCT FROM EXCLUDED.{column}"
                              for column in _REFERENCE_COLUMNS)
        cursor = conn.execute(
            "INSERT INTO asset_references (kind, identity, owner, locator_url, locator_sha256, "
            "locator_size, expected_size, expected_sha256, created_at, created_by, changed_at, changed_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'central', %s, 'central') "
            f"ON CONFLICT (kind, identity, owner) DO UPDATE SET {changed} WHERE {differs}",
            (key.kind.value, key.identity, ref.owner, ref.locator.url, ref.locator.sha256,
             ref.locator.size, ref.expected_size, ref.expected_sha256, now, now),
        )
        return cursor.rowcount == 1

    def retire(self, tx: Transaction, key: AssetKey, owner: str) -> None:
        pg_connection(tx).execute(
            "DELETE FROM asset_references WHERE kind=%s AND identity=%s AND owner=%s",
            (key.kind.value, key.identity, owner),
        )

    def record_produced(self, tx: Transaction, key: AssetKey, facts: AssetReady) -> None:
        conn = pg_connection(tx)
        # Write-once only where the key fixes the bytes; an identity-keyed kind takes the new
        # facts, so a regenerated file after a purge never wedges its record.
        written = conn.execute(
            "UPDATE assets SET produced_size=%s, produced_sha256=%s, produced_detail=%s, changed_at=%s, "
            "changed_by='central' WHERE kind=%s AND identity=%s AND (produced_sha256 IS NULL OR NOT %s)",
            (facts.size, facts.sha256, _detail(facts), self._clock.utc(), key.kind.value, key.identity,
             key.kind.keyed_by_content),
        ).rowcount
        if written:
            if key.kind is AssetKind.MEDIA_VARIANT:   # a pass may now place the photo it was made for
                notify_planning_input_in(conn)
            return
        row = conn.execute(
            "SELECT produced_size, produced_sha256, produced_detail FROM assets "
            "WHERE kind=%s AND identity=%s",
            (key.kind.value, key.identity),
        ).fetchone()
        if row is None:
            return  # absent -> no-op
        recorded = _produced(row)
        if recorded != facts:
            raise ProducedFactsConflict(f"{key}: recorded {recorded}, given {facts}")

    # `last_served_at` is the database server's clock, written and compared by the database
    # alone: a reader on one host and the cache cleaner on another never compare their clocks.
    # A read is no change of the record: its audit fields stay.
    def touch_served(self, tx: Transaction, key: AssetKey) -> None:
        pg_connection(tx).execute(
            "UPDATE assets SET last_served_at=EXTRACT(EPOCH FROM clock_timestamp()) "
            "WHERE kind=%s AND identity=%s",
            (key.kind.value, key.identity),
        )

    def served_within(self, tx: Transaction, key: AssetKey, seconds: float) -> bool:
        return pg_connection(tx).execute(
            "SELECT 1 FROM assets WHERE kind=%s AND identity=%s "
            "AND last_served_at >= EXTRACT(EPOCH FROM clock_timestamp()) - %s",
            (key.kind.value, key.identity, seconds),
        ).fetchone() is not None
