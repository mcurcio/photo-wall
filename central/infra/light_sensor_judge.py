"""The Pi light sensor's adapter: a `RecordJudge` for the host line's state bucket, which reads each
Pi's wired light sensor (contracts/room_light.py LIGHT_SENSOR_KEY) as it is recorded and hands it to
room lights as a reading of the reference (PI_SOURCE, the Node's device id): HostCore states the
sensor, so the Node's Player has no part in it.

Each reading, and each value that is not a reading (kept in the one refusal log, `events`), is
recorded in a savepoint of its own (`RoomLightReports.record_reading_within`, `record_refused_within`), so a
failure rolls back only that word and is logged: the host line's record always commits. The record
stays the source: `missed_readings_in` names each Pi whose newest recorded reading its facts have not
taken, and the room-lights document (and a House › Lights save) takes them before it is built.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from typing import Any, Final

from central.central_errors.ports import Reference
from central.fleet.node_names import NodeName
from central.infra.node_link_latest import latest_values_in
from central.infra.transactions import PgTransaction
from central.room_light.model import DoubtReason, ReportRefusal, SensorRef
from central.room_light.ports import RoomLightReports
from contracts.room_light import (
    LIGHT_SENSOR_KEY,
    Reading,
    decode_light_sensor,
)
from nodeapi.buffers import KV_OPERATION_HEADER, state_prefix, state_stream
from nodeapi.pull import Read

log = logging.getLogger(__name__)

PI_SOURCE: Final = "pi"                         # a Pi's sensor reference: (PI_SOURCE, its device id)
HOST_LINE: Final = "host"
HOST_STATE_STREAM: Final = state_stream(HOST_LINE)
_SUBJECT: Final = state_prefix(HOST_LINE) + LIGHT_SENSOR_KEY
_NODE: Final = re.compile(r"device-[0-9a-f]{64}")


def is_node(address: str) -> bool:
    """Whether `address` has a Node's device id's form (contracts/equipment.py): the check a reference with PI_SOURCE takes before it
    is saved on a Sensor."""
    return _NODE.fullmatch(address) is not None


class LightSensorJudge:
    """Records each newly recorded light-sensor value of a Pi's host line as that Pi's reading."""

    def __init__(self, reports: RoomLightReports) -> None:
        self._reports = reports

    def judge_in(self, conn: Any, device_id: str, stream: str, items: tuple[Read, ...]) -> None:
        if stream != HOST_STATE_STREAM:
            return
        values = [item for item in items
                  if item.subject == _SUBJECT and not (item.headers or {}).get(KV_OPERATION_HEADER)]
        if not values:
            return
        tx = PgTransaction(conn)
        for item in values:
            try:
                try:
                    reading = decode_light_sensor(item.data)
                except ValueError:
                    self._reports.record_refused_within(tx, PI_SOURCE, device_id, ReportRefusal.UNREADABLE)
                    continue
                self._reports.record_reading_within(tx, SensorRef(source=PI_SOURCE, address=device_id),
                                                    reading.reading)
            except Exception:   # only this word rolled back; the host line's record still commits
                log.exception("light sensor value not recorded: device=%s seq=%s", device_id, item.token.seq)


def missed_readings_in(conn: Any) -> tuple[tuple[str, Reading], ...]:
    """(device id, reading) for each Pi, not retired, whose newest recorded light-sensor value is a reading
    its facts (room_light_facts, kind 'reading', PI_SOURCE) were not heard at or after: heard before
    that record, or never (no Sensor named it then, or a facts write within HEARD_WRITE_SECONDS left
    `heard_at` as it was: judging it again writes nothing). A value that is not a reading, or a
    removed key, takes nothing (the judge logged the refusal)."""
    heard = {row["address"]: float(row["heard_at"]) for row in conn.execute(
        "SELECT address, heard_at FROM room_light_facts WHERE kind='reading' AND source=%s",
        (PI_SOURCE,)).fetchall()}
    missed: list[tuple[str, Reading]] = []
    for latest in latest_values_in(conn, HOST_LINE, LIGHT_SENSOR_KEY, of_players=False):
        if heard.get(latest.device_id, float("-inf")) >= latest.recorded_at or latest.removed:
            continue
        try:
            missed.append((latest.device_id, decode_light_sensor(latest.data).reading))
        except ValueError:
            continue
    return tuple(missed)


class PiMeterAdvice:
    """SourceAdvice (central/central_errors/ports.py) for PI_SOURCE references (the address is the
    Pi's device id): its reading can't be read -> install the current release on it; any other doubt
    (it can't tell; a Pi's meter has no link of its own to close) -> check its light meter."""

    def __init__(self, names: Callable[[], Mapping[str, NodeName]]) -> None:
        """`names` reads what every Node is called now (central/fleet/node_names.py)."""
        self._names = names

    def what_to_do(self, reference: Reference, reason: DoubtReason) -> str:
        if reason == DoubtReason.CANT_READ:
            return f"Install the current release on {self.called(reference)}"
        return f"Check the light meter on {self.called(reference)}"

    def called(self, reference: Reference) -> str:
        named = self._names().get(reference.address)
        return "a Node Central no longer knows" if named is None else named.called


__all__ = ["HOST_STATE_STREAM", "PI_SOURCE", "LightSensorJudge", "PiMeterAdvice", "is_node", "missed_readings_in"]
