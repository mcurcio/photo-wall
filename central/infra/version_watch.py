"""The watch of Nodes on a version they have not run well on yet (decision 0053): the scheduler's
`versions` step. While every Node's version is proven it asks one small question and stops there; while a
Node is being judged it asks the scheduler to come back in LOOK_SECONDS, whatever else is due. How
long a Node has stood as it does is counted by this process while it watches, so what nobody saw (Central
was down, a look failed) is never counted."""
from __future__ import annotations

from collections.abc import Callable
from typing import Final
from uuid import UUID

from central.db import Database, DatabaseTransactionClock, TransactionClock
from central.fleet.fleet_look import fleet_look_in
from central.fleet.models import FleetError
from central.fleet.version_proof import Standing, standing, verdict
from central.infra.player_versions import PgPlayerVersions, unproven_in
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

    def step(self) -> float | None:
        """The scheduler's step: one look, and in how many seconds the next is wanted (None: nothing is
        being judged, so the scheduler's own time does)."""
        self.look()
        if self._looked_at is None or all(stands is Standing.NOT_JUDGED for _, stands, _ in self._held.values()):
            return None
        return max(0.0, self._looked_at + LOOK_SECONDS - self._clock.monotonic())

    def look(self) -> int:
        """How many Nodes it proved or put back."""
        now = self._clock.monotonic()
        if self._looked_at is not None:
            if now - self._looked_at < LOOK_SECONDS:
                return 0
            if now - self._looked_at > GAP_SECONDS:
                self._held.clear()
        with self._db.read_snapshot() as conn:
            unproven = unproven_in(conn)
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
        # Only a look that went through counts as watching; one that failed is made again at once.
        self._held, self._looked_at = held, now
        return done


__all__ = ["VersionWatch"]
