"""Daylight as a modelled Sensor (decision 0041 §6): with no light sensor at a window, the virtual
sun a display setup run learned stands in for one.

A Sensor named (DAYLIGHT_SOURCE, <frame id>) in House › Lights reads the daylight on that Frame's
card: what a person matched by eye by day (decision 0048) and the samples its measured runs kept
(`daylight_samples`), as one virtual sun (central/frame_setup/daylight.py `daylight_now`: today's match
moved with the sun, else 0041's estimate shrunk toward the typical sky, else a guess that leans dull). Every RETENTION_EVERY the scheduler's `daylight-model` step records
each such Sensor's estimate as its reading (`RoomLightReports.record_reading`), so a window measured
by it takes the modelled light through the same path a real sensor's reading takes. Nothing is
recorded while no setup was made at the Frame or the house has no place; the Sensor then keeps its last reading,
or reads as not reported. No weather source yet: the estimate carries the wider spread.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any, Final

from central.db import Database
from central.display_setup.daylight import sun_position
from central.frame_setup.daylight import daylight_now
from central.frame_setup.model import Match
from central.frame_setup.work_out import work_out
from central.infra.display_setup_store import daylight_samples_in
from central.infra.frame_setup_rows import dimming_elsewhere_in, matches_in
from central.infra.house_store import house_time_in
from central.infra.lamp_tables import measured_responses_in
from central.infra.room_light_store import named_in
from central.room_light.model import SensorRef
from central.room_light.ports import RoomLightReports
from contracts.room_light import LUX_MAX, Measured

log = logging.getLogger(__name__)

DAYLIGHT_SOURCE: Final = "daylight-model"
_FRAME: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")


def is_frame_address(address: str) -> bool:
    """Whether `address` has a Frame id's form (the check a daylight Sensor's address takes)."""
    return _FRAME.fullmatch(address) is not None


def _matches_at(conn: Any, frame_id: str) -> tuple[Match, ...]:
    """The standing matches at the Frame on the Display it shows on now."""
    row = conn.execute("SELECT o.display_id FROM frames f JOIN outputs o ON o.device_id=f.device_id "
                       "AND o.output_id=f.output_id WHERE f.id=%s", (frame_id,)).fetchone()
    return () if row is None or row["display_id"] is None else matches_in(conn, frame_id, row["display_id"])


class DaylightModel:
    """The scheduler's `daylight-model` step (module rules)."""

    def __init__(self, db: Database, reports: RoomLightReports, now: Callable[[], float] = time.time) -> None:
        self._db = db
        self._reports = reports
        self._now = now

    def record(self) -> int:
        """Record each daylight Sensor's estimate now; the number recorded."""
        with self._db.transaction() as conn:
            place = house_time_in(conn).place
            frames = [reference.address for reference in named_in(conn, DAYLIGHT_SOURCE)
                      if isinstance(reference, SensorRef)]
            samples = {frame: daylight_samples_in(conn, frame) for frame in frames}
            matches = {frame: _matches_at(conn, frame) for frame in frames}
            responses = measured_responses_in(conn)
            dimming = {frame: dimming_elsewhere_in(conn, responses, but=frame) for frame in frames}
        if place is None:
            return 0
        now = self._now()
        recorded = 0
        for frame, kept in samples.items():
            if not kept and not matches[frame]:
                continue
            worked = work_out(matches[frame], responses=responses, dimming=dimming[frame], fixed=None, modelled=None)
            lux = daylight_now(() if worked is None else worked.daylight, kept,
                               lambda at: sun_position(place.latitude, place.longitude, at), now)
            self._reports.record_reading(SensorRef(source=DAYLIGHT_SOURCE, address=frame), Measured(lux=min(lux, LUX_MAX)))
            recorded += 1
        return recorded


__all__ = ["DAYLIGHT_SOURCE", "DaylightModel", "is_frame_address"]
