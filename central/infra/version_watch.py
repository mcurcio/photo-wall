"""The watch of Nodes on a version they have not run well on yet (decision 0053): the scheduler's
`versions` step. While every Node's version is proven it asks one small question and stops there. How
long a Node has stood as it does is counted by this process while it watches, so what nobody saw (Central
was down, a look failed) is never counted."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final
from uuid import UUID

from central.content_catalog.deployment import parse_node_deployment
from central.db import Database, DatabaseTransactionClock, TransactionClock
from central.fleet.fleet_look import fleet_look_in
from central.fleet.models import FleetError
from central.fleet.version_proof import Standing, standing, verdict
from central.infra.player_versions import PgPlayerVersions
from central.scheduler import SchedulerFacts
from contracts.time import Clock

LOOK_SECONDS: Final = 15.0     # the least time between two looks, however often the scheduler ticks
GAP_SECONDS: Final = 60.0      # looks further apart than this are not one watch


class VersionWatch:
    def __init__(self, db: Database, clock: Clock, versions: PgPlayerVersions, scheduler: Callable[[], SchedulerFacts],
                 *, times: TransactionClock = DatabaseTransactionClock()) -> None:
        self._db, self._clock, self._versions, self._scheduler, self._times = db, clock, versions, scheduler, times
        self._looked_at: float | None = None
        self._held: dict[str, tuple[UUID, Standing, float]] = {}      # device: its version, how it stands, since

    def look(self) -> int:
        """How many Nodes it proved or put back."""
        now = self._clock.monotonic()
        if self._looked_at is not None:
            if now - self._looked_at < LOOK_SECONDS:
                return 0
            if now - self._looked_at > GAP_SECONDS:
                self._held.clear()
        self._looked_at = now
        with self._db.read_snapshot() as conn:
            unproven = _unproven_in(conn)
            nodes = {} if not unproven else {node.device_id: node for node in fleet_look_in(
                conn, self._scheduler(), now=self._times.now_in(conn)).nodes}
        held, done = {}, 0
        for device_id, (deployment, version) in unproven.items():
            node = nodes.get(device_id)
            if node is None:
                continue
            stands = standing(node.layers, version, under_way=node.under_way)
            before = self._held.get(device_id)
            since = before[2] if before is not None and before[:2] == (deployment, stands) else now
            held[device_id] = (deployment, stands, since)
            found = verdict(stands, now - since)
            if found is None:
                continue
            try:
                done += (self._versions.proved(device_id, deployment) if found == "proven"
                         else self._versions.go_back(device_id, deployment, found))
            except FleetError:       # its fence is held: the next look does it
                continue
        self._held = held
        return done


def _unproven_in(conn: Any) -> dict[str, tuple[UUID, str]]:
    """device -> its chosen version and how the Node would state it (its base's tag), for each Node that
    has not run well on it yet."""
    return {row["device_id"]: (row["deployment_id"], parse_node_deployment(bytes(row["deployment_document"])).base.tag)
            for row in conn.execute(
                "SELECT d.device_id, d.deployment_id, r.deployment_document FROM devices d "
                "JOIN node_releases r ON r.deployment_id = d.deployment_id "
                "WHERE d.retired_at IS NULL AND d.proven_deployment_id IS DISTINCT FROM d.deployment_id").fetchall()}


__all__ = ["VersionWatch"]
