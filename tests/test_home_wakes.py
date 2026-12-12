"""Home hears the commit that stored a Frame's newly presented layer (decision 0039, central/infra/home_wakes.py
`PresentingWakes`, as the worker wires it), so its tile changes by an event, not by the 5 s read; and nothing that
presents the same wakes it.

Mutation probe: compare whole reports instead of the projection -> the light moving on the wall wakes Home.
"""
from __future__ import annotations

from collections.abc import Mapping

import psycopg
import pytest
from support.devices import seed_device
from support.node_statements import frame_report, player_state, says

from central.content_catalog.catalog import device_id_for_serial
from central.infra.display_store import DisplayWakes
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.home_wakes import HOME_CHANNEL
from central.infra.node_link_store import RecordJudge
from central.infra.room_light_store import PgRoomLights
from central.node_bus_wiring import record_judges
from contracts.layers import PlayerReason
from contracts.node_player import APPS_LINE, PLAYER_STATE_KEY, encode_player_state
from contracts.node_state import (
    FRAMES_KEY,
    PLAYER_LINE,
    FrameReport,
    FrameReports,
    Presenting,
    encode_frame_reports,
)

pytestmark = pytest.mark.db

SERIAL, OTHER = "10000000d4a3e136", "10000000d4a3e137"
FRAMES = (PLAYER_LINE, FRAMES_KEY)


class Heard:
    """One LISTEN on Home's channel."""

    def __init__(self, dsn: str) -> None:
        self._conn = psycopg.connect(dsn, autocommit=True)
        self._conn.execute(f'LISTEN "{HOME_CHANNEL}"')

    def since(self) -> int:
        """How many NOTIFYs came since the last look."""
        return len(list(self._conn.notifies(timeout=.2)))

    def close(self) -> None:
        self._conn.close()


@pytest.fixture
def heard(registry):
    with registry.db.transaction() as conn:
        for serial in (SERIAL, OTHER):
            seed_device(conn, device_id_for_serial(serial), serial)
    listening = Heard(registry.db.dsn)
    yield listening
    listening.close()


def _judges(registry) -> Mapping[str, RecordJudge]:
    """Central's judges, as its worker wires them."""
    return record_judges(DisplayWakes(), PgRoomLights(registry.db, PgHouseLock()))


def _presents(assignment_id: str | None, *, light_lux: float | None = None, **changes) -> FrameReport:
    presenting = None if assignment_id is None else Presenting(
        assignment_id=assignment_id, asset_id="photo-" + assignment_id, since=900.0, window=(0, 0, 1, 1), aspect=16 / 9)
    return frame_report("hall", light_lux=light_lux, presenting=presenting, **changes)


def _frames(*reports: FrameReport) -> bytes:
    return encode_frame_reports(FrameReports(frames=reports))


def test_notifies_only_when_a_presented_layer_changes(registry, heard):
    judges = _judges(registry)
    says(registry, SERIAL, *FRAMES, _frames(_presents("a-1", light_lux=40.0)), judges)
    assert heard.since() == 1                       # nothing kept of it yet
    for lux in (41.0, 180.5, None):                 # the light moves on the wall; the photo stays
        says(registry, SERIAL, *FRAMES, _frames(_presents("a-1", light_lux=lux)), judges)
    says(registry, SERIAL, *FRAMES, _frames(_presents("a-1", continuing_since=960.0)), judges)
    assert heard.since() == 0
    says(registry, SERIAL, *FRAMES, _frames(_presents("a-2")), judges)
    assert heard.since() == 1
    says(registry, SERIAL, *FRAMES, _frames(_presents("a-2")), judges)
    assert heard.since() == 0                       # a repeated value
    says(registry, SERIAL, *FRAMES, _frames(_presents(None, showing=False, not_drawn=PlayerReason.NO_PLAN)), judges)
    assert heard.since() == 1                       # it presents nothing now
    says(registry, SERIAL, *FRAMES, _frames(_presents(None, showing=True)), judges)
    assert heard.since() == 0                       # showing again, still no photo: Home serves the same
    says(registry, OTHER, *FRAMES, _frames(_presents("b-1")), judges)
    assert heard.since() == 1                       # another Node's first statement
    says(registry, SERIAL, *FRAMES, _frames(_presents(None, showing=True)), judges)
    says(registry, SERIAL, APPS_LINE, PLAYER_STATE_KEY, encode_player_state(player_state()), judges)
    assert heard.since() == 0                       # another Node's line keeps nothing of this one's
