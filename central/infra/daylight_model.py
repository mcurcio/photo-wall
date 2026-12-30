"""Daylight as a modelled Sensor (decision 0041 §6): with no light sensor at a window, the virtual
sun a display setup run learned stands in for one.

A Sensor named (DAYLIGHT_SOURCE, <frame id>) in House › Lights reads the daylight on that Frame's grey
card: the clear-sky samples its runs kept (`daylight_samples`) fitted as a virtual sun
(central/display_setup/daylight.py), its estimate for the sun now, shrunk toward the typical light
for this sun as its spread grows. Every RETENTION_EVERY the scheduler's `daylight-model` step records
each such Sensor's estimate as its reading (`RoomLightReports.record_reading`), so a window measured
by it takes the modelled light through the same path a real sensor's reading takes. Nothing is
recorded while nothing is learned or the house has no place; the Sensor then keeps its last reading,
or reads as not reported. No weather source yet: the estimate carries the wider spread.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Final

from central.db import Database
from central.display_setup.daylight import estimate, learned, shrunk, sun_position
from central.infra.display_setup_store import daylight_samples_in
from central.infra.house_store import house_time_in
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
        if place is None:
            return 0
        now = self._now()
        elevation, azimuth = sun_position(place.latitude, place.longitude, now)
        recorded = 0
        for frame, kept in samples.items():
            lux = shrunk(estimate(learned(kept), elevation, azimuth, None))
            if lux is None:
                continue
            self._reports.record_reading(SensorRef(source=DAYLIGHT_SOURCE, address=frame), Measured(lux=min(lux, LUX_MAX)))
            recorded += 1
        return recorded


__all__ = ["DAYLIGHT_SOURCE", "DaylightModel", "is_frame_address"]
