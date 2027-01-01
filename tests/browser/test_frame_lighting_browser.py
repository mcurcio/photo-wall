"""A Frame's Lighting tab: its mat depth, its lights (each one Frame's view of a room light, in lux
with its reference, and its room light's colour line as House › Lights says it) and its paper, live through the Frame's session, which the Position tab shares:
every edit carries the whole lighting with the position, Done saves both and Revert returns both.

The room lights are the real ones: the test sets them up through House › Lights' routes on the
production app (PUT /v1/operator/house/lights and /sensors), and a Sensor's reading through Central's
reporting port, so the editor's picker and references read them back. As in
test_console_frame_page_browser.py, a real session needs a Node presenting it, so a fake Central
answers the session routes (`LightingSessions`): an `edit` or `renew` body is read by Central's own
trial body reader (central/fleet/node_routes.py), so one without `lighting`, or whose lighting the
contract refuses, answers what Central answers (422 `node_trial_operation_invalid`); Save writes the
lighting with the
calibration through the real Registry's Save CAS, and the reload reads the Frame's lighting from the
real inventory.

Mutation probes: send `mat` instead of `lighting` (trialBodies.ts `draftBody`) ->
node_trial_operation_invalid, and the tracer case never reaches Done; give every light AtFull
(frame-lighting/model.ts `referenceFor`) -> the Sensor's light's reference case fails; replace
instead of append on Add -> the two-lights case saves one light.
"""

import os
import re

import pytest
from console_tasks import open_frame
from operator_harness import operator_server, sign_in
from playwright.sync_api import expect
from test_console_frame_page_browser import (
    FRAME,
    PRESENTED,
    FakeSessions,
    _bar,
    _seed,
    saved_lighting,
)
from test_frame_picture_browser import _off_thread

from central.fleet.models import NodeControlError, TrialRefused
from central.fleet.node_routes import _OPERATION, _trial_body
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.room_light_store import PgRoomLights
from central.room_light.model import SensorRef
from central.transaction_locks import acquire_runtime_locks
from contracts.frame_lighting import FRAME_LIGHTS_MAX, FrameLighting
from contracts.models import Calibration
from contracts.room_light import Measured

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

CONSOLE = {"X-Photo-Wall-Console": "1"}
PI = "pi"
SPOT = {"kind": "reported", "name": "Bookshelf spot",
        "reporter": {"source": "home-assistant", "address": "light.bookshelf"}, "colour": {"kind": "its-bulb", "typed_kelvin": 2700}}
DAYLIGHT = {"kind": "measured", "name": "Daylight", "sensor": "window-meter", "colour": {"kind": "typed", "kelvin": 6500}}
READING = 320.0


def put(page, origin, path, body):
    """One House › Lights write through the production app, as the signed-in console sends it."""
    response = page.request.put(origin + path, data=body, headers={**CONSOLE, "Origin": origin})
    assert response.ok, (path, response.status, response.text())
    return response.json()


def room_lights(page, origin, *, daylight_on=None):
    """The bookshelf spotlight (a light that reports itself), and with `daylight_on` (a device id) a
    Sensor wired to that Pi reading READING lux and the daylight it measures. Waits for the
    signed-in shell first: the writes ride its session cookie."""
    expect(page.get_by_role("navigation", name="Sections", exact=True)).to_be_visible()
    put(page, origin, "/v1/operator/house/lights/bookshelf-spot", SPOT)
    if daylight_on is not None:
        put(page, origin, "/v1/operator/house/sensors/window-meter",
            {"name": "Window meter", "at": {"source": PI, "address": daylight_on}})
        put(page, origin, "/v1/operator/house/lights/daylight", DAYLIGHT)


def record_reading(registry, device_id, lux):
    """The Pi's wired Sensor reads `lux`, through Central's reporting port (kept only while a Sensor
    names the Pi)."""
    lights = PgRoomLights(registry.db, PgHouseLock())
    _off_thread(lambda: lights.record_reading(SensorRef(source=PI, address=device_id), Measured(lux=lux)))


def _save(registry, calibration, lighting, expected_revision):
    """Central's Save: the trial's calibration and lighting through the Registry's Save CAS."""
    with registry.db.transaction() as conn:
        acquire_runtime_locks(conn)
        row = conn.execute("SELECT f.generation, f.configuration_revision, f.device_id, f.output_id, "
                           "p.authority_epoch FROM frames f "
                           "JOIN players p ON p.device_id=f.device_id WHERE f.id=%s", (FRAME,)).fetchone()
        registry.commit_calibration_trial_in(
            conn, frame_id=FRAME, device_id=row["device_id"], authority_epoch=row["authority_epoch"],
            output_id=row["output_id"], binding_generation=row["generation"],
            config_revision=row["configuration_revision"], calibration_revision=expected_revision,
            calibration=calibration, lighting=lighting, session_id=None, restored_from=None, by="console")


class LightingSessions(FakeSessions):
    """FakeSessions whose Save keeps the lighting and whose bodies are checked as Central reads
    them; `lightings` lists every lighting the page sent, in order."""

    def __init__(self, page, registry):
        self.lightings = []
        super().__init__(page, registry)

    def _refuse(self, route, operation, body, refused: NodeControlError):
        self.sent.append(operation)
        self.bodies.append(body)
        route.fulfill(status=refused.status, json={"error": refused.code})

    def _answer(self, route):
        body = route.request.post_data_json or {}
        operation = body.get("operation", "begin")
        if "lighting" in body:
            self.lightings.append(body["lighting"])
        if operation in ("edit", "renew"):
            try:   # Central's own reader of the body: its refusal, at its status
                _trial_body(_OPERATION, route.request.post_data_buffer or b"")
            except NodeControlError as refused:
                self._refuse(route, operation, body, refused)
                return
        if operation == "save" and self.row is not None and self.row["state"] == "active":
            self._save(route)
            return
        super()._answer(route)

    def _save(self, route):
        self.sent.append("save")
        self.bodies.append(route.request.post_data_json or {})
        if self.row["presented_sequence"] != self.row["sequence"]:
            route.fulfill(status=409, json={"error": "trial_latest_not_presented"})
            return
        try:
            _save(self.registry, Calibration.model_validate(self.row["calibration"]),
                  FrameLighting.model_validate(self.row["lighting"]), self.row["calibration_revision"])
        except TrialRefused as error:
            route.fulfill(status=409, json={"error": error.code})
            return
        self.row.update(state="saved", saved_calibration=self._saved(), saved_lighting=self.row["lighting"])
        route.fulfill(json=dict(self.row, touched_at=1000.0, hard_expires_at=1000.0 + self.window))


@pytest.fixture
def sessions(page, registry):
    return LightingSessions(page, registry)


def lighting_group(page):
    """The Lighting tab's region."""
    return page.get_by_role("region", name="Lighting", exact=True)


def light_group(page, number):
    return lighting_group(page).get_by_role("group", name=f"Light {number}", exact=True)


def wait_for_lighting(page, sessions, check):
    """Waits until a lighting the page sent passes `check`; returns it."""
    for _ in range(50):
        sent = [lighting for lighting in sessions.lightings if check(lighting)]
        if sent:
            return sent[-1]
        page.wait_for_timeout(100)
    raise AssertionError((sessions.lightings, list(zip(sessions.sent, sessions.bodies))[-5:]))


def done(page):
    bar = _bar(page)
    expect(bar.get_by_role("status")).to_have_text(PRESENTED)
    bar.get_by_role("button", name="Done", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()


def add_close_light(page, room_light="Bookshelf spot"):
    """Add a light, make it a Close light of `room_light`; returns its group."""
    lighting = lighting_group(page)
    lighting.get_by_role("button", name="Add a light", exact=True).click()
    count = lighting.get_by_role("group", name=re.compile(r"^Light \d$")).count()
    light = light_group(page, count)
    light.get_by_role("radio", name="Close light", exact=True).click()
    light.get_by_role("combobox", name="Room light", exact=True).select_option(label=room_light)
    return light


def test_a_close_lights_lux_rides_the_session_done_keeps_it_and_revert_puts_it_back(page, registry, sessions):
    """Acceptance C2 tracer: on the Lighting tab, add a close light of the bookshelf spot and type its
    lux, 800: the session's next edit carries `lighting` (with the position) holding that lux, read
    at full ({"kind": "at-full"}); Done saves it, and after a reload the tab shows it. A later lux of
    1200, reverted, puts the saved 800 back and saves nothing. Moving to Position and back keeps the
    session.

    Mutation: send `mat` instead of `lighting` -> node_trial_operation_invalid, Done never comes."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        room_lights(page, origin)
        open_frame(page, FRAME, "lighting")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        light = add_close_light(page)
        # Its room light's colour line, as House › Lights says it: the bulb has not stated a colour yet.
        expect(light).to_contain_text("Its colour: Typed 2,700 K until its bulb says")
        number = lighting_group(page).get_by_role("group", name=re.compile(r"^Light \d$")).count()
        light.get_by_role("spinbutton", name="Lux at the Frame", exact=True).fill("800")
        sent = wait_for_lighting(page, sessions, lambda lighting: any(
            each["kind"] == "close" and each["lux"] == 800 for each in lighting["lights"]))
        close = next(each for each in sent["lights"] if each["kind"] == "close")
        assert (close["light"], close["reference"]) == ("bookshelf-spot", {"kind": "at-full"}), close
        edit = sessions.bodies[sessions.sent.index("edit")]
        assert set(edit) == {"operation", "expected_sequence", "calibration", "lighting"}, edit
        assert any(each["lux"] == 800 for each in sessions.row["lighting"]["lights"])  # the trial view
        began = sessions.count("begin")
        open_frame(page, FRAME, "position")
        open_frame(page, FRAME, "lighting")
        assert sessions.count("begin") == began            # one session for both tabs
        done(page)
        saved = saved_lighting(registry)
        assert [(each.kind, each.light, each.lux) for each in saved.lights][-1] == ("close", "bookshelf-spot", 800)

        page.reload()
        open_frame(page, FRAME, "lighting")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        lux = light_group(page, number).get_by_role("spinbutton", name="Lux at the Frame", exact=True)
        expect(lux).to_have_value("800")
        expect(_bar(page).get_by_role("button", name="Done", exact=True)).to_be_disabled()  # nothing changed

        lux.fill("1200")
        wait_for_lighting(page, sessions, lambda lighting: any(each["lux"] == 1200 for each in lighting["lights"]))
        _bar(page).get_by_role("button", name="Revert", exact=True).click()
        expect(lux).to_have_value("800")
        assert saved_lighting(registry) == saved


def test_a_light_a_sensor_measures_is_read_at_the_sensors_reading(page, registry, sessions):
    """Acceptance C2: a close light of daylight, which a Pi's Sensor measures and which reads 320 lx,
    is sent with the reference {"kind": "at-reading", "lux": 320}; typing what the Sensor read when
    measuring, 250, sends that instead, and Done keeps it.

    Mutation: AtFull for every light -> the first reference is at-full."""
    _seed(registry)
    device_id = registry.inventory().frames[0].device_id
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        room_lights(page, origin, daylight_on=device_id)
        record_reading(registry, device_id, READING)   # kept once its Sensor names the Pi (decision 0034)
        open_frame(page, FRAME, "lighting")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        light = add_close_light(page, "Daylight")
        expect(light.get_by_role("button", name="Use its reading now (320 lx)", exact=True)).to_be_visible()
        expect(light).to_contain_text("Its colour: Typed 6,500 K")
        wait_for_lighting(page, sessions, lambda lighting: any(
            each["light"] == "daylight" and each["reference"] == {"kind": "at-reading", "lux": READING}
            for each in lighting["lights"]))

        light.get_by_role("spinbutton", name="Its Sensor read", exact=True).fill("250")
        wait_for_lighting(page, sessions, lambda lighting: any(
            each["light"] == "daylight" and each["reference"] == {"kind": "at-reading", "lux": 250}
            for each in lighting["lights"]))
        done(page)
        reference = [each.reference for each in saved_lighting(registry).lights][-1]
        assert reference.model_dump(mode="json") == {"kind": "at-reading", "lux": 250}


def test_a_light_just_added_is_sent_once_and_its_sensors_reading_can_then_be_kept(page, registry, sessions):
    """A light just added (the page writes no `tint`, Central answers `tint: null`) is one change: the
    page sends it once, then only keeps the session, so the Frame's word for it counts and Done keeps
    it. So is the Sensor's reading typed next, 48,000 for 74,000.

    Mutation: compare the draft with Central's answer instead of with what was sent (liveAdjustment.js
    `heldBy`) -> an edit every tick, and Done is never offered."""
    _seed(registry)
    device_id = registry.inventory().frames[0].device_id
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        room_lights(page, origin, daylight_on=device_id)
        record_reading(registry, device_id, READING)
        open_frame(page, FRAME, "lighting")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        light = add_close_light(page, "Daylight")
        read = light.get_by_role("spinbutton", name="Its Sensor read", exact=True)
        for lux in (74000, 48000):
            read.fill(str(lux))
            wait_for_lighting(page, sessions, lambda sent, lux=lux: sent["lights"][-1]["reference"] == {
                "kind": "at-reading", "lux": lux})
            edits = sessions.count("edit")
            page.wait_for_timeout(2000)                 # four ticks
            assert sessions.count("edit") == edits, sessions.sent
            done(page)
            assert saved_lighting(registry).lights[-1].reference.lux == lux


def test_two_lights_keep_their_order_and_the_paper_rides_with_them(page, registry, sessions):
    """Two close lights of the spot and the Matte preset: kept in order and saved with the paper; Add
    stops at the Frame's most lights.

    Mutation: replace instead of append on Add -> one light saved."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        room_lights(page, origin)
        open_frame(page, FRAME, "lighting")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        before = len(saved_lighting(registry).lights)
        add_close_light(page).get_by_role("spinbutton", name="Lux at the Frame", exact=True).fill("500")
        add_close_light(page).get_by_role("spinbutton", name="Lux at the Frame", exact=True).fill("250")
        lighting = lighting_group(page)
        lighting.get_by_role("button", name="Matte (1.6)", exact=True).click()
        wait_for_lighting(page, sessions, lambda sent: len(sent["lights"]) == before + 2
                          and sent["lights"][-1]["lux"] == 250 and sent["paper"]["ink_density"] == 1.6)
        done(page)
        saved = saved_lighting(registry)
        assert [each.lux for each in saved.lights][-2:] == [500, 250]
        assert saved.paper.ink_density == 1.6

        add = lighting.get_by_role("button", name="Add a light", exact=True)
        while lighting.get_by_role("group", name=re.compile(r"^Light \d+$")).count() < FRAME_LIGHTS_MAX:
            add.click()
        expect(add).to_be_disabled()
        expect(lighting).to_contain_text(f"A Frame takes up to {FRAME_LIGHTS_MAX} lights.")
