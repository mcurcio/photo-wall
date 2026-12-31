"""Coordination's reads of the stored plan offers (`plan_offers`), each offer's document read and parsed
once. Rare reads elsewhere (a photo's fetch, a lost Output, a wall action, the readiness diagnostics)
read the table themselves.

An offer is written once and never changed, and it stays while a Player may still play it: under an
hour-long turn some seventeen are held, each some ten kilobytes. Coordination asks for them many times a
minute (every planning pass, settle, status, delivery and readiness), so a process keeps each offer it
read, by the row's version: PostgreSQL's `xmin` and `ctid`, the transaction that wrote the row as it
stands and where (two writes in one transaction are two places). Each read asks the table which offers
there are and at which version, in the caller's transaction, and fetches only the documents it does not
hold at that version. The table stays the one source: an offer deleted there is not answered, and one
rewritten there (by hand) has another version and is read again.

What is kept is what the table holds: `unexpired_in`, every planning pass's read, lists the whole table
and drops the rest.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from central.infra.node_players import ENROLLED_PLAYERS
from contracts.models import Plan

LOG = logging.getLogger(__name__)

_Key = tuple[str, int, int]         # the player, its authority epoch, the offer's revision
_COLUMNS = ("o.player_id,o.authority_epoch,o.revision,o.created_at,o.valid_until,o.xmin::text||o.ctid::text AS version")


@dataclass(frozen=True, slots=True)
class StoredOffer:
    """One stored offer. `plan`: None when its document no longer reads (a shape an earlier release
    wrote). `groups`: each member layer's cue group."""

    player_id: str
    authority_epoch: int
    revision: int
    created_at: float
    valid_until: float
    plan: Plan | None
    groups: Mapping[str, str]


class PlanOffers:
    """One per process that reads offers (module docstring). Every method reads in the caller's
    transaction and takes no lock; safe from any thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[_Key, tuple[str, StoredOffer]] = {}      # by key: the version, the offer

    def __len__(self) -> int:
        """How many offers are held in memory."""
        with self._lock:
            return len(self._held)

    def unexpired_in(self, conn: Any, now: float) -> tuple[StoredOffer, ...]:
        """Every offer valid past `now`, by revision."""
        rows = conn.execute(f"SELECT {_COLUMNS} FROM plan_offers o ORDER BY o.revision").fetchall()
        offers = self._read(conn, [row for row in rows if row["valid_until"] > now])
        stored = {_key(row) for row in rows}
        with self._lock:
            self._held = {key: held for key, held in self._held.items() if key in stored}
        return offers

    def expired_in(self, conn: Any, now: float) -> tuple[StoredOffer, ...]:
        """Every offer no longer valid at `now`."""
        return self._read(conn, conn.execute(
            f"SELECT {_COLUMNS} FROM plan_offers o WHERE o.valid_until<=%s", (now,)).fetchall())

    def since_in(self, conn: Any, player_id: str, epoch: int, revision: int) -> tuple[StoredOffer, ...]:
        """The session's offers at or past `revision`, expired or not, by revision."""
        return self._read(conn, conn.execute(
            f"SELECT {_COLUMNS} FROM plan_offers o WHERE o.player_id=%s AND o.authority_epoch=%s "
            "AND o.revision>=%s ORDER BY o.revision", (player_id, epoch, revision)).fetchall())

    def up_to_in(self, conn: Any, player_id: str, epoch: int, revision: int, now: float) -> tuple[StoredOffer, ...]:
        """The session's offers up to `revision` valid past `now`, newest first."""
        return self._read(conn, conn.execute(
            f"SELECT {_COLUMNS} FROM plan_offers o WHERE o.player_id=%s AND o.authority_epoch=%s "
            "AND o.revision<=%s AND o.valid_until>%s ORDER BY o.revision DESC",
            (player_id, epoch, revision, now)).fetchall())

    def named_in(self, conn: Any, player_id: str, epoch: int, revision: int) -> StoredOffer | None:
        """The session's offer of that revision."""
        return self._one(conn, conn.execute(
            f"SELECT {_COLUMNS} FROM plan_offers o WHERE o.player_id=%s AND o.authority_epoch=%s "
            "AND o.revision=%s", (player_id, epoch, revision)).fetchall())

    def latest_in(self, conn: Any, player_id: str, epoch: int) -> StoredOffer | None:
        """The session's newest offer, expired or not."""
        return self._one(conn, conn.execute(
            f"SELECT {_COLUMNS} FROM plan_offers o WHERE o.player_id=%s AND o.authority_epoch=%s "
            "ORDER BY o.revision DESC LIMIT 1", (player_id, epoch)).fetchall())

    def current_in(self, conn: Any, now: float) -> tuple[StoredOffer, ...]:
        """Each enrolled Player's newest offer in its current epoch, where that one is valid past `now`."""
        return self._read(conn, conn.execute(
            f"SELECT o.* FROM {ENROLLED_PLAYERS} "  # noqa: S608
            f"JOIN LATERAL (SELECT {_COLUMNS} FROM plan_offers o WHERE o.player_id=p.id "
            "AND o.authority_epoch=p.authority_epoch ORDER BY o.revision DESC LIMIT 1) o ON TRUE "
            "WHERE o.valid_until>%s", (now,)).fetchall())

    def _one(self, conn: Any, rows: list[Mapping[str, Any]]) -> StoredOffer | None:
        return next(iter(self._read(conn, rows)), None)

    def _read(self, conn: Any, rows: list[Mapping[str, Any]]) -> tuple[StoredOffer, ...]:
        """The offers `rows` name, in their order: those held at the row's version, the rest read now.
        One deleted since `rows` was read is left out."""
        with self._lock:
            found = {_key(row): held for row in rows
                     if (held := self._held.get(_key(row))) is not None and held[0] == row["version"]}
        missing = [_key(row) for row in rows if _key(row) not in found]
        if missing:
            players, epochs, revisions = zip(*missing, strict=True)
            read = {_key(row): (row["version"], _offer(row)) for row in conn.execute(
                f"SELECT {_COLUMNS},o.manifest,o.groups FROM plan_offers o JOIN "
                "unnest(%s::text[],%s::int[],%s::bigint[]) AS w(player_id,authority_epoch,revision) "
                "USING (player_id,authority_epoch,revision)",
                (list(players), list(epochs), list(revisions))).fetchall()}
            found.update(read)
            with self._lock:
                self._held.update(read)
        return tuple(found[_key(row)][1] for row in rows if _key(row) in found)


def _key(row: Mapping[str, Any]) -> _Key:
    return row["player_id"], row["authority_epoch"], row["revision"]


def _offer(row: Mapping[str, Any]) -> StoredOffer:
    try:
        plan = Plan.model_validate(row["manifest"])
    except ValidationError:
        # Left out alone, wherever it is read; its Player is offered a fresh revision. Never the content.
        LOG.warning("plan_offers: a stored offer no longer validates; leaving it out")
        plan = None
    return StoredOffer(player_id=row["player_id"], authority_epoch=row["authority_epoch"],
                       revision=row["revision"], created_at=row["created_at"],
                       valid_until=row["valid_until"], plan=plan, groups=row["groups"])


__all__ = ["PlanOffers", "StoredOffer"]
