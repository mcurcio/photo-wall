"""Night off and holds through the operator API (roadmap 2a; Power and the week, slice S2).

Every command goes through the routes the Power lane calls (`create_app` with Central's clock held
where the test puts it); every answer is read back through the Output document the worker's source
projects (`DisplayDocuments` on the same clock). The house is Europe/London; one Pi has two HDMI
ports: "living" on HDMI-A-1 follows Night off (23:00 to 07:00, every day), "hall" on HDMI-A-2 does
not. Each Frame's hold ends at its own next change (owner, 2026-10-12): "living" at Night off's
next off or on, "hall" at Night off's next on time (07:00).
"""
from __future__ import annotations

import asyncio
import uuid
from collections.abc import Mapping
from contextlib import nullcontext
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support.house_time import LONDON, at, set_house
from support.trial_bus import worker_trials
from test_display_identity import ADMIN, AUTH, _bind, _frame, enroll_pi

from central.app import create_app
from central.content_catalog.catalog import device_id_for_serial
from central.infra.display_store import DOCUMENT_STREAM, DisplayDocuments, DisplayWakes
from central.infra.node_link_store import PgLinkStores
from central.infra.power_store import POWER_POLICY, PgPower
from central.power.views import NightOffSave
from contracts.node_link import Pipe
from contracts.node_output import (
    OutputDocument,
    Power,
    decode_output_document,
    decode_set_time,
    output_document_key,
)

SERIAL = "pi-night-off"
LIVING, HALL = "living", "hall"
PORTS = {LIVING: "HDMI-A-1", HALL: "HDMI-A-2"}
NIGHT_OFF = "/v1/operator/power/night-off"
HOLDS = "/v1/operator/power/holds"
HOLD_LASTS = "/v1/operator/power/hold-lasts"


def local(text: str) -> float:
    return at(LONDON, text)


THREE_PM = local("2026-10-12T15:00")


class FixedClock:
    """Central's TransactionClock in this test: held where the test puts it."""

    def __init__(self, now: float) -> None:
        self.now = now

    def now_in(self, conn: Any) -> float:
        return self.now


def draft(*, off: str = "23:00", on: str = "07:00", days: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri",
                                                                             "sat", "sun"),
          frames: tuple[str, ...] = (LIVING,)) -> dict:
    return {"off": {"at": "clock", "time": off}, "on": {"at": "clock", "time": on}, "days": list(days),
            "frames": {"kind": "frames", "frame_ids": sorted(frames)}, "darkness": "display-off"}


class _InTransaction:
    """A Database whose every transaction is `conn`'s, so a save runs inside the test's."""

    def __init__(self, conn) -> None:
        self.conn = conn

    def transaction(self):
        return nullcontext(self.conn)


class House:
    """The test's house: the API on Central's fixed clock and each Frame's projected document."""

    def __init__(self, registry, client: TestClient, clock: FixedClock) -> None:
        self.registry, self.client, self.clock = registry, client, clock

    def save(self, revision: int, **values) -> Any:
        return self.client.put(NIGHT_OFF, headers=AUTH, json={"expected_revision": revision,
                                                              "night_off": draft(**values)})

    def hold(self, power: str, request_id: uuid.UUID) -> list[dict]:
        """The hold as Central answers it: one view per end, the earliest first."""
        response = self.client.post(f"/v1/operator/power/all-{power}", headers=AUTH,
                                    json={"request_id": str(request_id)})
        assert response.status_code == 201, response.text
        return response.json()

    def hold_lasts(self, setting: str) -> None:
        response = self.client.put(HOLD_LASTS, headers=AUTH, json={"hold_lasts": setting})
        assert (response.status_code, response.json()) == (200, {"hold_lasts": setting}), response.text

    def resume(self, *frame_ids: str) -> None:
        response = self.client.post("/v1/operator/power/resume", headers=AUTH, json={"frame_ids": list(frame_ids)})
        assert response.status_code == 204, response.text

    def holds(self) -> list[dict]:
        return self.client.get(HOLDS, headers=AUTH).json()

    def documents(self, pipe: Pipe = Pipe.FLEET) -> Mapping[str, bytes]:
        """Everything Central sends the Pi on the display line."""
        source = DisplayDocuments(PgLinkStores(self.registry.db), DisplayWakes(), times=self.clock,
                                  trials=worker_trials(self.registry.db)).source(
            SERIAL, pipe)
        return asyncio.run(source.documents(DOCUMENT_STREAM))

    def document(self, frame_id: str) -> OutputDocument:
        return decode_output_document(self.documents()[output_document_key(PORTS[frame_id])])

    def wanted(self, frame_id: str) -> tuple[Power, tuple[tuple[float, Power], ...]]:
        """The document's `now` and its first two set times (UTC seconds, power)."""
        power = self.document(frame_id).power
        return power.now, tuple((decode_set_time(change.at), change.power) for change in power.changes[:2])


@pytest.fixture
def house(registry):
    set_house(registry.db, LONDON)
    player = enroll_pi(registry, SERIAL)
    for frame_id, port in PORTS.items():
        _bind(registry, _frame(registry, frame_id), player, port)
    clock = FixedClock(THREE_PM)
    with TestClient(create_app(registry.db, registry.clock, ADMIN, run_scheduler=False, media_times=clock)) as client:
        subject = House(registry, client, clock)
        assert subject.save(1).status_code == 200            # Night off on "living" only
        yield subject


def test_all_off_holds_each_frame_until_its_own_next_change_and_the_newest_hold_wins(house):
    """Owner, 2026-10-12: "Each Frame's hold ends at its own next change; a Frame with no Night off
    holds until 07:00 tomorrow".

    Mutation probe (P-house-wide-end): end every Frame's hold at Night off's next on or off time ->
    "hall" is back on at 23:00."""
    by_end = house.hold("off", uuid.uuid4())
    assert [(held["power"], held["frame_ids"], held["until"]) for held in by_end] == [
        ("off", [LIVING], "2026-10-12T23:00"), ("off", [HALL], "2026-10-13T07:00")]
    assert len({held["hold_id"] for held in by_end}) == 1
    assert by_end[0]["until_at"] == local("2026-10-12T23:00") and by_end[0]["started_at"] == THREE_PM
    assert house.holds() == by_end
    # "living": held off, then Night off from 23:00 (no change), on at 07:00.
    assert house.wanted(LIVING) == (Power.OFF, ((local("2026-10-13T07:00"), Power.ON),
                                                (local("2026-10-13T23:00"), Power.OFF)))
    # "hall", outside Night off, is held to Night off's next on time, then back to on.
    assert house.wanted(HALL) == (Power.OFF, ((local("2026-10-13T07:00"), Power.ON),))

    house.clock.now = local("2026-10-12T15:05")
    newest = house.hold("on", uuid.uuid4())
    assert {hold["hold_id"] for hold in house.holds()} == {newest[0]["hold_id"]}
    assert house.wanted(LIVING) == (Power.ON, ((local("2026-10-12T23:00"), Power.OFF),
                                               (local("2026-10-13T07:00"), Power.ON)))
    assert house.wanted(HALL) == (Power.ON, ())

    house.clock.now = local("2026-10-12T23:00") + 1        # living's hold ended: Night off resumes
    assert [hold["frame_ids"] for hold in house.holds()] == [[HALL]]
    assert house.wanted(LIVING) == (Power.OFF, ((local("2026-10-13T07:00"), Power.ON),
                                                (local("2026-10-13T23:00"), Power.OFF)))
    house.clock.now = local("2026-10-13T07:00") + 1
    assert house.holds() == []
    assert house.wanted(HALL) == (Power.ON, ())


def test_resume_schedule_ends_a_hold_at_once_and_wakes_every_node(house):
    device = device_id_for_serial(SERIAL)
    wakes = DisplayWakes()

    async def woken_by(command) -> None:
        listening = asyncio.create_task(wakes.listen(house.registry.db.dsn))
        try:
            seen = await asyncio.wait_for(wakes.after(device, wakes.count(device)), 5)   # it listens
            await asyncio.to_thread(command)
            await asyncio.wait_for(wakes.after(device, seen), 5)
        finally:
            listening.cancel()

    asyncio.run(woken_by(lambda: house.hold("off", uuid.uuid4())))
    assert house.wanted(LIVING)[0] is Power.OFF
    asyncio.run(woken_by(lambda: house.resume(LIVING)))
    assert house.wanted(LIVING) == (Power.ON, ((local("2026-10-12T23:00"), Power.OFF),
                                               (local("2026-10-13T07:00"), Power.ON)))
    assert [hold["frame_ids"] for hold in house.holds()] == [[HALL]]
    assert house.wanted(HALL)[0] is Power.OFF
    asyncio.run(woken_by(lambda: house.hold("on", uuid.uuid4())))
    asyncio.run(woken_by(lambda: house.save(2, off="22:00")))
    asyncio.run(woken_by(lambda: house.hold_lasts("until-resumed")))      # a press on a Pi's own page follows it
    house.resume(LIVING, HALL, "nowhere")          # a Frame with no hold is no error
    assert house.holds() == []


def test_the_same_request_twice_makes_one_hold_that_keeps_its_start(house):
    """Mutation probe (P-idempotent): drop the `hold_id <>` guard -> the double tap restarts
    `started_at`."""
    request = uuid.uuid4()
    first = house.hold("off", request)
    house.clock.now = THREE_PM + 2
    again = house.hold("off", request)
    assert again == first
    assert [(hold["hold_id"], hold["started_at"], hold["frame_ids"]) for hold in house.holds()] == [
        (str(request), THREE_PM, [LIVING]), (str(request), THREE_PM, [HALL])]


def test_a_hold_until_resumed_survives_every_scheduled_change(house):
    """The setting is set beside All off and All on (#90), and a hold already in force keeps its
    end. It lives in the one power policy document with Night off (decision 0034, migration 118),
    whose revision is Night off's, so a change raises it: an editor open on Night off reloads."""
    assert house.client.get(HOLD_LASTS, headers=AUTH).json() == {"hold_lasts": "next-scheduled-change"}
    before = house.hold("off", uuid.uuid4())
    house.hold_lasts("until-resumed")
    assert house.client.get(NIGHT_OFF, headers=AUTH).json()["night_off"]["revision"] == 3
    assert house.holds() == before
    (held,) = house.hold("on", uuid.uuid4())
    assert (held["frame_ids"], held["until_at"], held["until"]) == ([HALL, LIVING], None, None)
    for moment in ("2026-10-12T23:30", "2026-10-13T07:30", "2026-10-15T23:30"):
        house.clock.now = local(moment)
        assert house.wanted(LIVING) == (Power.ON, ()), moment
        assert [hold["hold_id"] for hold in house.holds()] == [held["hold_id"]]
    house.resume(LIVING)
    assert house.wanted(LIVING)[0] is Power.OFF       # 23:30: Night off again
    assert house.client.put(HOLD_LASTS, headers=AUTH, json={"hold_lasts": "forever"}).status_code == 422
    assert house.client.get(HOLD_LASTS).status_code == 401


def test_an_expired_hold_reads_as_gone_with_no_reaper(house):
    house.hold("off", uuid.uuid4())
    house.clock.now = local("2026-10-13T07:00")
    assert house.holds() == []
    with house.registry.db.transaction() as conn:   # still stored: the next command deletes it
        assert conn.execute("SELECT count(*) AS n FROM power_holds").fetchone()["n"] == 2
    house.hold("on", uuid.uuid4())
    with house.registry.db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM power_holds WHERE power='off'").fetchone()["n"] == 0


def test_night_off_saves_refuse_a_stale_revision_no_days_and_an_unknown_frame(house):
    """Mutation probe (P-revision): skip the revision check -> the stale save is stored."""
    stored = house.client.get(NIGHT_OFF, headers=AUTH).json()
    assert stored["night_off"]["revision"] == 2
    for response, status, code in (
            (house.save(1, off="21:00"), 409, "changed"),
            (house.save(2, days=()), 422, "no-days"),
            (house.save(2, frames=(LIVING, "nowhere")), 422, "unknown-frame"),
            (house.client.put(NIGHT_OFF, headers=AUTH, json={"expected_revision": 2, "night_off": {
                **draft(), "off": {"at": "sunset", "offset_minutes": 0}}}), 422, "needs-place")):
        assert (response.status_code, response.json()) == (status, {"error": code})
    assert house.client.get(NIGHT_OFF, headers=AUTH).json() == stored

    saved = house.save(2, off="22:00")
    assert saved.status_code == 200
    assert saved.json()["night_off"]["revision"] == 3 and saved.json()["next_off"] == "2026-10-12T22:00"
    assert house.wanted(LIVING) == (Power.ON, ((local("2026-10-12T22:00"), Power.OFF),
                                               (local("2026-10-13T07:00"), Power.ON)))


def test_deleting_a_chosen_frame_drops_it_from_night_off_so_the_next_save_is_accepted(house):
    """Night off's chosen Frames never name a deleted Frame (`forget_frame_in`, in the delete's
    transaction): the editor sends the list it read, and a stale id would refuse every save.

    Mutation probe: skip `forget_frame_in` in the Registry's delete -> the save is refused
    "unknown-frame"."""
    _frame(house.registry, "den")
    assert house.save(2, frames=(LIVING, "den")).status_code == 200
    deleted = house.client.delete("/v1/operator/frames/den", headers=AUTH)
    assert deleted.status_code == 200, deleted.text
    stored = house.client.get(NIGHT_OFF, headers=AUTH).json()["night_off"]
    assert (stored["frames"], stored["revision"]) == ({"kind": "frames", "frame_ids": [LIVING]}, 4)
    shown = stored["frames"]["frame_ids"]
    assert house.save(4, off="22:00", frames=tuple(shown)).status_code == 200


def test_an_equal_night_off_save_writes_nothing_and_keeps_its_revision(house):
    """Decision 0034 (S2b #2): the power policy document is written only when it changes. An equal
    save in one transaction takes no transaction id and wakes no Node; through the API it answers
    the same revision, so the editor stays current.
    Mutation probe: an unconditional upsert in `Singleton.write_in` -> an id is assigned."""
    with house.registry.db.transaction() as conn:
        before = POWER_POLICY.read_in(conn)
        save = NightOffSave(expected_revision=2, night_off=draft())
        PgPower(_InTransaction(conn), times=house.clock).save_night_off(save, by="api-token")
        assert conn.execute("SELECT pg_current_xact_id_if_assigned() AS x").fetchone()["x"] is None
    assert (before.revision, before.created_by, before.changed_by) == (2, "unknown", "api-token")
    again = house.save(2)
    assert (again.status_code, again.json()["night_off"]["revision"]) == (200, 2)


def test_a_hold_records_who_pressed_it(house):
    house.hold("off", uuid.uuid4())
    with house.registry.db.transaction() as conn:
        rows = conn.execute("SELECT created_at, created_by, changed_at, changed_by FROM power_holds"
                            ).fetchall()
    assert [tuple(row.values()) for row in rows] == [(THREE_PM, "api-token", THREE_PM, "api-token")] * 2
