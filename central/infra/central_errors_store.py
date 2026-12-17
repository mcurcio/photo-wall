"""Central's errors over PostgreSQL: `PgCentralErrors` implements central/central_errors/ports.py
CentralErrors from what Central already keeps, never a copy. What is in doubt is room lights'
(central/infra/room_light_store.py), which Frames name each light the house's
(central/frame_lighting/ports.py HouseLock), what to do each source's adapter's (`SourceAdvice`,
composed by central/app.py). What each Player said of them (`impeded_reports_in`, an input of a Frame's
status) is the newest value of its Player line's IMPEDED_KEY (contracts/node_impeded.py), as the Player
states it (central/infra/node_link_latest.py).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from central.central_errors.compose import in_doubt
from central.central_errors.ports import SourceAdvice
from central.central_errors.views import CentralErrorsView
from central.db import Database
from central.frame_lighting.ports import HouseLock
from central.infra.node_link_latest import latest_values_in
from central.infra.room_light_rows import lights_in
from central.infra.room_light_store import colour_sensors_in, facts_in, sensors_in
from central.infra.transactions import PgTransaction
from central.room_light.model import Source
from contracts.node_impeded import IMPEDED_KEY, ImpededFrames, decode_impeded
from contracts.node_state import PLAYER_LINE
from nodeapi.buffers import state_prefix, state_stream

PLAYER_STATE_STREAM: Final = state_stream(PLAYER_LINE)
IMPEDED_SUBJECT: Final = state_prefix(PLAYER_LINE) + IMPEDED_KEY


class PgCentralErrors:
    """CentralErrors over one Database."""

    def __init__(self, db: Database, house: HouseLock, advice: Mapping[Source, SourceAdvice]) -> None:
        """`advice`: each reporting source's SourceAdvice, by its source name."""
        self._db = db
        self._house = house
        self._advice = dict(advice)

    def in_doubt(self) -> CentralErrorsView:
        with self._db.transaction() as conn:
            naming = self._house.naming_within(PgTransaction(conn)).lights
            lights, sensors, colour_sensors, facts = lights_in(conn), sensors_in(conn), colour_sensors_in(conn), facts_in(conn)
        return in_doubt(lights, sensors, colour_sensors, facts, naming, self._advice)



def impeded_reports_in(conn: Any) -> dict[str, ImpededFrames]:
    """device id -> what its Player last said on IMPEDED_KEY, for every enrolled Player's device
    that said anything, in the caller's transaction, the whole wall in one
    statement (a Frame's status, central/infra/frame_status_store.py). A removed key reads as no
    Frame impeded; a record that does not decode is absent (logged)."""
    reports: dict[str, ImpededFrames] = {}
    for latest in latest_values_in(conn, PLAYER_LINE, IMPEDED_KEY):
        report = ImpededFrames(frames=()) if latest.removed else latest.decoded(decode_impeded, "impeded report")
        if report is not None:
            reports[latest.device_id] = report
    return reports


__all__ = ["IMPEDED_SUBJECT", "PLAYER_STATE_STREAM", "PgCentralErrors", "impeded_reports_in"]
