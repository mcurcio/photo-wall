"""Central's Output documents and the Output report judge on real servers (roadmap 1b, slice C1).

A real hub on Fleet's generated configuration, a real Node bus, and the display line's session on
the shipped `DISPLAY_SLICE`. Central runs the worker's own composition of the fleet pipe:
`NodeLinks` over `PgLinkStores` with the `OutputReportJudge`, its documents from
`DisplayDocuments`. (1) The Node's desired bucket receives `output-HDMI-A-1` (its enrolled Output)
with standing on. (2) The session's Output report is recorded and judged onto its `outputs` row
(the Display recognised on the bound Frame, holding the size the report states). (3) A report from an Output Central had no row for
gives that Output a document within 3 s, carried by the judge's wake (`changed()`), not by a
reconcile: the link first settles (its reconcile after draining the session's `birth`), and no
reconcile runs between the report and the document (E-1B-C3-3). (4) Turning the bound Frame
(`Registry.turn_frame`, render redesign S2) puts its Output's document with the turn and the next
`change` on the Node within 3 s, carried by the command's wake, with no reconcile between. (5)
Unbinding the Frame brings that Output's document back to turn 0 within 3 s, likewise (the unbind's
wake). Each document names the Frame bound to its Output (decision 0034, S4b part 4, E1:
`OutputBinding`, None unbound), and its `change` rises on the bind, the turn (a new generation) and
the unbind, never on a report. Mutation probes: drop the judge's wake (step 3), or the `notify_nodes_in` call in
`turn_frame` (step 4): the document then waits for a reconcile, or the 3 s pass.
"""
from __future__ import annotations

import asyncio

from integration.bus_servers import hub_server, leaf_connections, node_server, until
from support.devices import node_of
from support.frames import frame_create
from support.heard_states import HeardStates
from support.trial_bus import worker_trials
from test_display_identity import enroll_pi

from appliance.display_host.bus import DISPLAY_COMPONENT, DISPLAY_SLICE, DISPLAY_VERSION
from central.content_catalog.catalog import device_id_for_serial
from central.coordination import OutputLossLedger
from central.db import DatabaseTransactionClock
from central.frame_lighting.paper_profiles import LUT_RECIPE_ID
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
from contracts.node_link import CENTRAL_WRITER, Pipe, account_id
from contracts.node_output import (
    BEST_DETECTED,
    SCHEMA_MAJOR,
    DisplayIdentity,
    DisplayMode,
    OutputBinding,
    OutputReport,
    Power,
    decode_output_document,
    encode_output_report,
    output_document_key,
    output_report_key,
)
from contracts.time import ManualClock
from nodeapi.hub import NodeLink
from nodeapi.node import NodeSession, Release

SERIAL = "serial-display-documents"
SECONDS = 30
IDENTITY = DisplayIdentity("XYM", 5475, "MNN", None)
MODES = (DisplayMode(1920, 1080, 60000, preferred=True),)


_LISTEN_PROBE = "no-such-device"   # only a wake of all moves its count


def _report(output_id: str) -> bytes:
    return encode_output_report(OutputReport(output_id, True, IDENTITY, MODES, (), None, None, None, None,
                                             (950, 540)))


def test_a_nodes_output_documents_and_reports_cross_the_display_line(database, tmp_path, monkeypatch):
    reconciles: list[float] = []
    reconcile = NodeLink.reconcile

    async def counted(self):
        epochs = await reconcile(self)
        reconciles.append(asyncio.get_running_loop().time())
        return epochs
    monkeypatch.setattr(NodeLink, "reconcile", counted)
    registry = Registry(database, ManualClock(1000), lighting=PgFrameLighting(LUT_RECIPE_ID))
    player = enroll_pi(registry, SERIAL)
    with database.transaction() as conn:   # one enrolled Output only: HDMI-A-2 has no `outputs` row
        conn.execute("DELETE FROM outputs WHERE device_id=(SELECT device_id FROM players WHERE id=%s) AND output_id='HDMI-A-2'", (player,))
    registry.create_frame(frame_create("kitchen"), by="console")
    registry.bind("kitchen", node_of(registry, player), "HDMI-A-1", expected_generation=0, by="console")
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    display = NodeSession(DISPLAY_COMPONENT, DISPLAY_SLICE,
                          Release(DISPLAY_VERSION, "sha256:display-test", {DISPLAY_COMPONENT: SCHEMA_MAJOR}),
                          url=node.client_url)
    hub.start()
    node.start()

    def rows(sql: str, params=()) -> list[dict]:
        with database.transaction() as conn:
            return conn.execute(sql, params).fetchall()

    async def run() -> None:
        display.start()
        assert await asyncio.to_thread(display.wait_attached, 15)

        async def linked():
            return account_id(SERIAL) in leaf_connections(hub)
        await until(linked, 15, "the Node's leaf links")
        wakes = DisplayWakes()
        # Registry writes (turn_frame, unbind) wake the source by NOTIFY, as the worker hears it:
        # listen here too. A connect wakes all, so a key nobody holds counts the connect alone.
        connects = wakes.count(_LISTEN_PROBE)
        listening = asyncio.create_task(wakes.listen(database.dsn))
        heard = HeardStates()   # what the link drained (it stores no state value, decision 0042)
        stores = PgLinkStores(database, heard.judges({REPORT_STREAM: OutputReportJudge(wakes, losses=OutputLossLedger())}))
        links = NodeLinks(Pipe.FLEET, hub.client_url, stores, 
                         DisplayDocuments(stores, wakes, times=DatabaseTransactionClock(), trials=worker_trials(database)))
        stop = asyncio.Event()
        running = asyncio.create_task(links.run(stop))
        try:
            await links.track([SERIAL])

            # (1) The enrolled Output's document, its timetable on, reaches the Node's desired view.
            async def held(output_id: str):
                found = display.desired.get(output_document_key(output_id))
                return (found is not None and found.writer == CENTRAL_WRITER
                        and decode_output_document(found.value))
            document = await until(lambda: held("HDMI-A-1"), SECONDS, "output-HDMI-A-1 on the Node")
            assert (document.change, document.power.now, document.power.test, document.method) == (
                1, Power.ON, None, BEST_DETECTED)
            assert display.desired.get(output_document_key("HDMI-A-2")) is None
            [frame] = rows("SELECT generation, configuration_revision FROM frames WHERE id='kitchen'")
            bound = OutputBinding("kitchen", frame["generation"], frame["configuration_revision"])
            assert document.binding == bound                     # the bound Frame, as the Registry holds it

            # (2) The Node's report is recorded and judged: the Display on the bound Frame.
            display.state.put(output_report_key("HDMI-A-1"), _report("HDMI-A-1"))

            async def judged():
                found = rows("SELECT o.connected, d.frame_id, d.width_mm, d.height_mm FROM outputs o "
                             "JOIN displays d "
                             "ON d.id=o.display_id WHERE o.device_id=(SELECT device_id FROM players WHERE id=%s) AND o.output_id='HDMI-A-1'", (player,))
                return found or None
            [seen] = await until(judged, SECONDS, "the report judged onto the Output row")
            assert (seen["connected"], seen["frame_id"]) == (True, "kitchen")
            assert (seen["width_mm"], seen["height_mm"]) == (950, 540)   # the Display's size, from the bus
            recorded = [row for row in heard.rows(device_id_for_serial(SERIAL), REPORT_STREAM)
                        if row["subject"].endswith(".output-HDMI-A-1")]
            assert [row["data"] for row in recorded] == [_report("HDMI-A-1")]

            # (3) A report from an Output with no row: its document follows the judge's wake, once
            # the link settled (its reconcile after draining the session's birth), so no reconcile
            # can carry it.
            async def settled():
                return len(reconciles) >= 2
            await until(settled, SECONDS, "the link's reconcile after the session's birth")
            reconciled = len(reconciles)
            display.state.put(output_report_key("HDMI-A-2"), _report("HDMI-A-2"))
            await until(lambda: held("HDMI-A-2"), 3, "output-HDMI-A-2 on the Node after its report")
            assert len(reconciles) == reconciled   # the judge's wake carried it, not a reconcile

            # (4) A turn reaches the Node through turn_frame's wake, not a reconcile.
            await asyncio.wait_for(wakes.after(_LISTEN_PROBE, connects), SECONDS)   # LISTEN is on
            before = await held("HDMI-A-1")
            assert (before.change, before.turn, before.binding) == (1, 0, bound)   # the report raised nothing
            assert (await held("HDMI-A-2")).binding is None                           # no Frame on HDMI-A-2
            [kitchen] = [frame for frame in registry.inventory().frames if frame.id == "kitchen"]
            turned = registry.turn_frame("kitchen", 90, expected_generation=kitchen.generation, by="console")
            assert turned["changed"] is True

            async def hanging(turn: int):
                document = await held("HDMI-A-1")
                return document if document and document.turn == turn else None
            document = await until(lambda: hanging(90), 3, "output-HDMI-A-1 turned 90 on the Node")
            assert document.change == 2
            [frame] = rows("SELECT generation, configuration_revision FROM frames WHERE id='kitchen'")
            assert frame["generation"] == turned["generation"] > bound.generation
            assert document.binding == OutputBinding("kitchen", frame["generation"], frame["configuration_revision"])
            assert len(reconciles) == reconciled   # turn_frame's wake carried it, not a reconcile

            # (5) Unbinding the Frame leaves its Output unturned, through the unbind's wake.
            registry.unbind("kitchen", expected_generation=turned["generation"], by="console")
            document = await until(lambda: hanging(0), 3, "output-HDMI-A-1 back to turn 0 on the Node")
            assert (document.change, document.binding) == (3, None)
            assert len(reconciles) == reconciled   # the unbind's wake carried it, not a reconcile
            assert not running.done()
        finally:
            stop.set()
            listening.cancel()
            await asyncio.wait_for(running, SECONDS)

    try:
        asyncio.run(run())
    finally:
        display.stop()
        node.stop()
        hub.stop()


def test_a_position_trial_crosses_the_display_line_and_its_presentation_lets_save_keep_it(
        database, tmp_path):
    """Decision 0034, S4b part 3, on real servers: a trial begun through the operator route reaches the
    Pi's desired view as `trial-HDMI-A-1` (the worker's source, woken by the route's NOTIFY), its
    leases as durations; the Pi's `trial-HDMI-A-1` state put is judged onto the trial
    (`TrialReportJudge`, after the Output report judge) and Save keeps it. Mutation probe 3.1: never
    write `trial-<port>` -> the desired view lacks it -> RED."""
    from fastapi.testclient import TestClient
    from support.position import PORTRAIT_ON_WIDE, save_position
    from support.trial_bus import draw
    from test_registry import ADMIN

    from central.app import create_app
    from central.fleet.node_bus_presence import record_presence_in
    from central.fleet.node_calibration import TrialReportJudge
    from central.infra.node_link_store import AllJudges
    from contracts.node_calibration import (
        PresentedTrial,
        TrialReport,
        decode_trial_document,
        encode_trial_report,
        trial_document_key,
        trial_report_key,
    )

    registry = Registry(database, ManualClock(1000), lighting=PgFrameLighting(LUT_RECIPE_ID))
    player = enroll_pi(registry, SERIAL)
    registry.create_frame(frame_create("kitchen"), by="console")
    registry.bind("kitchen", node_of(registry, player), "HDMI-A-1", expected_generation=0, by="console")
    save_position(registry, "kitchen", PORTRAIT_ON_WIDE)
    device = device_id_for_serial(SERIAL)
    with database.transaction() as conn:   # Central's hub holds the Pi's fleet link (FleetHub's look)
        record_presence_in(conn, {device: True}, 1000.0)
    draw(registry, device)                  # the Player draws the Frame at its binding
    hub = hub_server(tmp_path, [SERIAL])
    node = node_server(tmp_path, SERIAL, hub)
    display = NodeSession(DISPLAY_COMPONENT, DISPLAY_SLICE,
                          Release(DISPLAY_VERSION, "sha256:display-test", {DISPLAY_COMPONENT: SCHEMA_MAJOR}),
                          url=node.client_url)
    hub.start()
    node.start()
    app = create_app(database, registry.clock, ADMIN, run_scheduler=False, media_times=DatabaseTransactionClock())
    headers = {"Authorization": "Bearer " + ADMIN}
    path = "/v1/operator/frames/kitchen/calibration-trials"

    def presented_sequence() -> int | None:
        with database.transaction() as conn:
            return conn.execute("SELECT presented_sequence FROM frame_trials WHERE state='active'").fetchone()[
                "presented_sequence"]

    async def run(client: TestClient) -> None:
        display.start()
        assert await asyncio.to_thread(display.wait_attached, 15)

        async def linked():
            return account_id(SERIAL) in leaf_connections(hub)
        await until(linked, 15, "the Node's leaf links")
        wakes = DisplayWakes()
        listening = asyncio.create_task(wakes.listen(database.dsn))
        stores = PgLinkStores(database, {REPORT_STREAM: AllJudges(
            OutputReportJudge(wakes, losses=OutputLossLedger()), TrialReportJudge())})
        links = NodeLinks(Pipe.FLEET, hub.client_url, stores,
                          DisplayDocuments(stores, wakes, times=DatabaseTransactionClock(), trials=worker_trials(database)))
        stop = asyncio.Event()
        running = asyncio.create_task(links.run(stop))
        try:
            await links.track([SERIAL])
            display.state.put(output_report_key("HDMI-A-1"), _report("HDMI-A-1"))

            async def connected():
                with database.transaction() as conn:
                    return conn.execute("SELECT connected FROM outputs WHERE device_id=(SELECT device_id FROM players WHERE id=%s) AND output_id='HDMI-A-1'",
                                        (player,)).fetchone()["connected"] is True
            await until(connected, SECONDS, "the Output's report judged connected")

            async def output_document():
                found = display.desired.get(output_document_key("HDMI-A-1"))
                return None if found is None else decode_output_document(found.value)
            before_save = await until(output_document, SECONDS, "output-HDMI-A-1 on the Node")

            begun = await asyncio.to_thread(client.post, path, headers=headers)
            assert begun.status_code == 200, begun.text

            async def handed():
                found = display.desired.get(trial_document_key("HDMI-A-1"))
                document = None if found is None else decode_trial_document(found.value)
                return document if document is not None and document.trial is not None else None
            document = await until(handed, SECONDS, "trial-HDMI-A-1 on the Node")
            trial = document.trial
            assert str(trial.trial_id) == begun.json()["trial_id"]
            assert 0 < trial.idle_ms <= 5000 and trial.idle_ms <= trial.hard_ms <= 110_000

            display.state.put(trial_report_key("HDMI-A-1"), encode_trial_report(TrialReport("HDMI-A-1", PresentedTrial(
                trial.trial_id, trial.generation, trial.sequence, trial.candidate_sha256))))

            async def judged():
                return presented_sequence() == 1
            await until(judged, SECONDS, "the trial's presentation judged")
            saved = await asyncio.to_thread(client.post, f"{path}/{trial.trial_id}", headers=headers,
                                            json={"operation": "save", "expected_sequence": 1})
            assert saved.status_code == 200, saved.text
            assert saved.json()["state"] == "saved"

            # The Save raised the Frame's configuration revision: the Output document names it, at
            # the next change (decision 0034, S4b part 4, E1).
            with database.transaction() as conn:
                frame = conn.execute("SELECT generation, configuration_revision FROM frames "
                                     "WHERE id='kitchen'").fetchone()
            revised = OutputBinding("kitchen", frame["generation"], frame["configuration_revision"])

            async def revised_on_the_node():
                document = await output_document()
                return document if document is not None and document.binding == revised else None
            document = await until(revised_on_the_node, SECONDS, "output-HDMI-A-1 at the saved revision")
            assert document.change == before_save.change + 1
        finally:
            stop.set()
            listening.cancel()
            await asyncio.wait_for(running, SECONDS)

    try:
        with TestClient(app) as client:
            asyncio.run(run(client))
    finally:
        display.stop()
        node.stop()
        hub.stop()
