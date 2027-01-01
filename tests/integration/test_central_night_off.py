"""Night off keeps on the Pi's own clock while Central is away (Power and the week, A7), on real
servers.

A real hub on Fleet's generated configuration, a real Node bus, and the display line's session on
the shipped `DISPLAY_SLICE`. Central runs the worker's fleet pipe (`NodeLinks` over `PgLinkStores`,
documents from `DisplayDocuments` on a fixed clock, reports judged by `OutputReportJudge`); the Pi
runs its power controller (the real `OutputPowerController` over the fake `ddcutil` harness, a
fake clock with both readings) fed by the display host's own `document_feed` and reporting through
`BusReportSink`. The house is Europe/London; Night off is 23:00 to 07:00 on every Frame.

At 16:00 Central writes the document and its links stop. The Pi's clock reaches 23:00 and it turns
the display off by itself; the links start again (Central at 23:01), the judge records the Pi's
report for Central's new document, and the Frame's Why says wanted off, because Night off, the Pi
carrying out the timetable's off, Resting. The links stop again, and the Pi turns the display on at
07:00, and off three weeks later, on times it works out itself. Then All on is pressed on the Pi's own page
(decision 0061): it holds at once, and is Central's hold once the links are back.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi.testclient import TestClient
from integration.bus_servers import hub_server, leaf_connections, node_server, until
from node.display.test_display_power_methods import Clock, Curtain, Display, ddc
from support.devices import node_of
from support.frames import frame_create
from support.house_time import LONDON, at, set_house
from support.node_statements import port_state
from support.trial_bus import worker_trials
from test_display_identity import ADMIN, AUTH, enroll_pi

from appliance.display_host.bus import (
    BusKeptPicturesSink,
    BusPowerSetupSink,
    BusPressSink,
    BusReportSink,
    HoldMethod,
    display_session,
)
from appliance.display_host.external_switch import ExternalSwitches
from appliance.display_host.output_power import OutputPowerController
from appliance.display_host.presses import FilePressStore, Presses
from appliance.display_host.runner import document_feed
from appliance.page import runner as page_runner
from appliance.page.central import CentralCheck
from appliance.page.view import NodeClock
from central.app import create_app
from central.coordination import OutputLossLedger
from central.frame_lighting.paper_profiles import LUT_RECIPE_ID
from central.infra import display_store
from central.infra.display_store import (
    REPORT_STREAM,
    DisplayDocuments,
    DisplayWakes,
    OutputReportJudge,
)
from central.infra.frame_lighting_store import PgFrameLighting
from central.infra.node_link_store import PgLinkStores
from central.infra.node_links import NodeLinks
from central.registry import Registry
from contracts.node_link import Pipe, account_id
from contracts.node_output import InForceKind, Power, PowerResult, decode_output_report
from contracts.node_ports import encode_port_state, port_state_key
from contracts.time import ManualClock

SERIAL = "serial-night-off"
OUTPUT = "HDMI-A-1"
SECONDS = 30
FOUR_PM = at(LONDON, "2026-10-12T16:00")
ELEVEN_PM = at(LONDON, "2026-10-12T23:00")
SEVEN_AM = at(LONDON, "2026-10-13T07:00")
THREE_WEEKS_ON = at(LONDON, "2026-11-03T23:30")


class CentralClock:
    """Central's TransactionClock in this test: fixed where the test puts it."""

    def __init__(self, now: float) -> None:
        self.now = now

    def now_in(self, conn: Any) -> float:
        return self.now


class NotUnderTest:
    """The picture controller, the screen turns and the regions of the display host's document
    feed: not under test here."""

    def document(self, output_id, document) -> None:
        return None

    def keeps(self, kept) -> None:
        return None


def _stored_report(database) -> Any:
    with database.transaction() as conn:
        row = conn.execute("SELECT display_report AS report FROM outputs WHERE output_id=%s", (OUTPUT,)).fetchone()
    if row is None or row["report"] is None:
        return None
    return decode_output_report(json.dumps(row["report"]).encode())


def _latest_change(database) -> int:
    with database.transaction() as conn:
        return conn.execute("SELECT document_change FROM outputs WHERE output_id=%s",
                            (OUTPUT,)).fetchone()["document_change"]


def test_the_pi_keeps_night_off_while_central_is_away(database, tmp_path, monkeypatch):
    """Mutation probe (P-central-flips): make the Pi act only on `now` (ignore `changes`) -> no off
    while Central is stopped."""
    registry = Registry(database, ManualClock(FOUR_PM), lighting=PgFrameLighting(LUT_RECIPE_ID))
    set_house(database, LONDON)
    player = enroll_pi(registry, SERIAL)
    registry.create_frame(frame_create("bedroom"), by="console")
    registry.bind("bedroom", node_of(registry, player), OUTPUT, expected_generation=0, by="console")
    with database.transaction() as conn:   # Night off on every Frame (the seed chose the Frames there were)
        conn.execute("""UPDATE singletons SET document = jsonb_set(document, '{night_off,frames}', '{"kind": "all-frames"}') WHERE name = 'power_policy'""")

    display = Display(tmp_path)
    pi_clock = Clock()
    pi_clock.wall = FOUR_PM
    monkeypatch.setattr(page_runner, "node_clock", lambda: NodeClock(now=pi_clock.wall, started=FOUR_PM))
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    hold = HoldMethod()
    session = display_session("sha256:night-off-test", url=node.client_url, hold=hold)
    power = OutputPowerController({adapter.method: adapter for adapter in (ddc(display),)},
                                  BusReportSink(session), pi_clock, Curtain(), ExternalSwitches(lambda _switches: None))
    presses = Presses(power, pi_clock, FilePressStore(tmp_path), BusPressSink(session).put_press)
    hold.serve(presses.press, session)
    central_clock = CentralClock(FOUR_PM)
    monkeypatch.setattr(display_store, "_CLOCK", central_clock)      # when Central hears of a press
    hub.start()
    node.start()

    async def run(client: TestClient) -> None:
        session.start()
        assert await asyncio.to_thread(session.wait_attached, 15)
        session.desired.on_change(document_feed(power, NotUnderTest(), NotUnderTest(), NotUnderTest(), NotUnderTest(),
                                                    NotUnderTest(), presses, BusPowerSetupSink(session), BusKeptPicturesSink(session),
                                                    session.desired.get))
        power.start()
        power.output(OUTPUT, connected=True, identity=None, modes=())
        session.state.put(port_state_key(OUTPUT), encode_port_state(port_state(OUTPUT)))

        async def linked():
            return account_id(SERIAL) in leaf_connections(hub)
        await until(linked, 15, "the Node's leaf links")
        wakes = DisplayWakes()
        stores = PgLinkStores(database, {REPORT_STREAM: OutputReportJudge(wakes, losses=OutputLossLedger())})

        async def looked() -> str:
            """The Pi's own page now."""
            return (await page_runner.draw(CentralCheck(lambda: None, lambda _origin: False), url=node.client_url)).decode()

        async def reported(wanted_change):
            """Central's links run until the judge has recorded the Pi's report for the document Central holds."""
            async def answered():
                report = _stored_report(database)
                return report if report is not None and wanted_change(report) else None
            return await central_runs(answered)

        async def central_runs(happened):
            """Central's links run until `happened`; then they stop (Central goes away)."""
            links = NodeLinks(Pipe.FLEET, hub.client_url, stores, DisplayDocuments(stores, wakes, times=central_clock,
                                                                                trials=worker_trials(database)))
            stop = asyncio.Event()
            running = asyncio.create_task(links.run(stop))
            try:
                await links.track([SERIAL])
                return await until(happened, SECONDS, "what Central waits for of the Pi")
            finally:
                stop.set()
                await asyncio.wait_for(running, SECONDS)

        # 16:00: Central writes the timetable (on now, off at 23:00, on at 07:00, ...) and goes away.
        first = await reported(lambda report: report.in_force is not None)
        assert (first.in_force.kind, first.in_force.power) == (InForceKind.TIMETABLE, Power.ON)
        written = _latest_change(database)

        # 23:00 on the Pi's own clock, Central away: the Pi turns the display off by itself.
        pi_clock.wall = ELEVEN_PM

        async def off():
            report = power.report(OUTPUT)
            return report if report.in_force is not None and report.in_force.power is Power.OFF else None
        carried = await until(off, SECONDS, "the Pi's off at 23:00")
        assert (carried.in_force.kind, carried.result) == (InForceKind.TIMETABLE, PowerResult.CONFIRMED)
        assert display.power == "standby"
        assert _latest_change(database) == written           # nothing new came from Central

        # 23:01: Central is back; its document rises (off now) and the Pi answers it without a write.
        central_clock.now = ELEVEN_PM + 60
        registry.clock.advance(central_clock.now - registry.clock.utc())
        await reported(lambda report: report.for_change > written and report.in_force is not None)
        why = (await asyncio.to_thread(client.get, "/v1/operator/frames/bedroom/why", headers=AUTH)).json()
        assert why["power"]["wanted"] == "off" and why["power"]["because"] == "night-off"
        assert why["power"]["until"] == "2026-10-13T07:00"
        pi_says = why["power"]["pi_says"]
        assert (pi_says["kind"], pi_says["power"], pi_says["since"]) == ("timetable", "off", "2026-10-12T23:00")
        assert why["power"]["resting"] is True

        # Central away again: 07:00 on the Pi's clock turns the display on.
        pi_clock.wall = SEVEN_AM

        async def on():
            report = power.report(OUTPUT)
            return report if report.in_force.power is Power.ON else None
        await until(on, SECONDS, "the Pi's on at 07:00")
        assert display.power == "on"

        # Three weeks more without Central, past the 7 days of times its document holds: the Pi works Night
        # off out itself from the setup it holds (decision 0059), a clock change in between.
        pi_clock.wall = THREE_WEEKS_ON
        await until(off, SECONDS, "the Pi's off three weeks on")
        assert display.power == "standby"
        assert power.report(OUTPUT).in_force.kind is InForceKind.TIMETABLE

        # Central still away, a person presses All on, on this Pi's own page (decision 0061).
        assert await page_runner.press(Power.ON, url=node.client_url)
        await until(on, SECONDS, "the Pi's on, pressed on its page")
        page = await looked()
        assert "Held on until" in page and "Central has not heard of the last press yet" in page
        writes = len(display.writes())

        # Central is back and takes it up as its own hold; nothing changes on the wall as it does.
        central_clock.now = THREE_WEEKS_ON + 60
        registry.clock.advance(central_clock.now - registry.clock.utc())

        async def taken():
            return "has not heard" not in await looked()
        await central_runs(taken)
        [hold] = (await asyncio.to_thread(client.get, "/v1/operator/power/holds", headers=AUTH)).json()
        assert (hold["power"], hold["frame_ids"], hold["source"]["kind"], hold["started_at"]) == (
            "on", ["bedroom"], "pi", THREE_WEEKS_ON)
        assert (display.power, len(display.writes())) == ("on", writes)
        assert "Held on until" in await looked()

    try:
        with TestClient(create_app(database, registry.clock, ADMIN, run_scheduler=False, media_times=central_clock)) as client:
            asyncio.run(run(client))
    finally:
        power.stop()
        session.stop()
        node.stop()
        hub.stop()
