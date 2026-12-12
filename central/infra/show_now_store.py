"""Show now's I/O beside the Runtime (decision 0036, As built: slice 3): each chosen Frame's next off
instant, read from the power policy and the house's time in one READ ONLY transaction
(`power_policy_in`, `house_time_in`, central/power/timetable.py `frame_timetable`), and settings #84 and
#86, the one `singletons` document 'everyday_defaults' (`EverydayDefaults`), written through
`Singleton` with its audit fields and only when it changes. Implements
central/show_now_routes.py `ShowNowStore`."""
from __future__ import annotations

from typing import Final

from central.actor import Actor
from central.db import Database, TransactionClock
from central.infra.house_store import house_time_in
from central.infra.power_store import power_policy_in
from central.infra.singletons import Singleton
from central.power.timetable import frame_timetable
from central.show_now import EverydayDefaults
from contracts.node_output import Power

EVERYDAY_DEFAULTS: Final[Singleton[EverydayDefaults]] = Singleton("everyday_defaults", EverydayDefaults)


class PgShowNow:
    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def night_offs(self, frame_ids: tuple[str, ...], now: float) -> dict[str, float | None]:
        """Each Frame's first change to off after `now` in its timetable (None: none in it)."""
        with self._db.read_snapshot() as conn:
            policy, house = power_policy_in(conn, now), house_time_in(conn)
        offs: dict[str, float | None] = {}
        for frame_id in frame_ids:
            timetable = frame_timetable(frame_id, policy, house, now)
            offs[frame_id] = next((change.at for change in timetable.changes if change.power is Power.OFF), None)
        return offs

    def defaults(self) -> EverydayDefaults:
        with self._db.read_snapshot() as conn:
            stored = EVERYDAY_DEFAULTS.read_in(conn)
        return EverydayDefaults() if stored is None else stored.value

    def save_defaults(self, defaults: EverydayDefaults, *, by: Actor) -> EverydayDefaults:
        with self._db.transaction() as conn:
            return EVERYDAY_DEFAULTS.write_in(conn, defaults, by=by, times=self._times).value


__all__ = ["EVERYDAY_DEFAULTS", "PgShowNow"]
