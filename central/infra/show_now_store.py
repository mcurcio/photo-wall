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
from central.infra.singletons import Singleton
from central.show_now import EverydayDefaults

EVERYDAY_DEFAULTS: Final[Singleton[EverydayDefaults]] = Singleton("everyday_defaults", EverydayDefaults)


class PgShowNow:
    def __init__(self, db: Database, *, times: TransactionClock) -> None:
        self._db, self._times = db, times

    def night_offs(self, frame_ids: tuple[str, ...], now: float) -> dict[str, float | None]:
        ...

    def defaults(self) -> EverydayDefaults:
        ...

    def save_defaults(self, defaults: EverydayDefaults, *, by: Actor) -> EverydayDefaults:
        ...


__all__ = ["EVERYDAY_DEFAULTS", "PgShowNow"]
