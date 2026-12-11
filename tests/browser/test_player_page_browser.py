"""The Hardware list and a Pi's one page against real node records (console DDD §9-§10, beads B1
to B3; Console by Domain E1 U1; one-pi-page S3: the Software and screens page folded into it, its
photo app under Software and its Boot under Connection › Details).

The CI-gated fleet browser suite (R11): the production app on the loopback harness with node
management mounted (`operator_server`), the box's boot offer through
Central's real boot service, its host line recorded through Central's real link store (decision
0034) and a real Registry Player enrolled on the same device. It proves the device-keyed join,
the node read (only on an open Pi page), the facts' labels and their Unknowns, the per-section
error boundary and the retired `#/equipment`, `#/players` and `#/players/<id>` bookmarks (no
aliases); and (B2,
one-pi-page S1) Reboot the Pi from the Pi page's header against Central's real reboot owner: Home's
dialog, the request frozen at the press and re-sent unchanged after a lost answer, one POST for a
double click, the Reboots section's words, and (R0) the one send rule: another outstanding request
refuses the press without a POST. The app operations (Stage app, the Qualified
fallback) and the old path's device facts (sessions, App Manager, the App Effect Broker) are gone
(S4c-2a-iii), and so is Display Host's exchange per Output (S4c-2a-iv).

Every assertion is behavioural (role, text, outcome).
"""

import json
import os
import re
from uuid import uuid4

import pytest
from console_tasks import connect, current_hash, go, hardware_list, open_pi
from operator_harness import (
    drive_poll,
    operator_server,
    report_readiness,
)
from playwright.sync_api import expect
from support.frames import frame_create
from support.pi_reboots import StatingNode, ask_reboot, reboot_queue, run_queued
from test_fleet_attempts import BOOT_ID, DEVICE_ID, SERIAL
from test_node_boot import cold_setup
from test_node_fleet_hosts import on_line
from test_registry import enroll

from contracts.node_boot import NodeBootRequestV2
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_state import BIRTH_KEY, HOST_METRICS_KEY

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

NAME = f"Pi {SERIAL[-6:]}"
DEVICE_READ = f"**/v1/operator/node/devices/{DEVICE_ID}"
HOSTS_READ = "/v1/operator/node/hosts"


class Box:
    """One netbooted box on its current boot: Central's boot offer for it (the Boot section's claim)
    and, once it reports, its host line as Central's link store records it (decision 0034)."""

    def __init__(self, registry, *, enrolled=True):
        self.registry = registry
        boots, _ = cold_setup(registry)
        self.offer = boots.offer(NodeBootRequestV2(SERIAL, BOOT_ID, "a" * 64))
        self.sequence = 0
        self.player_id = enroll(registry, count=1, device_id=DEVICE_ID)[0]["player_id"] if enrolled else None

    def host_sample(self):
        """One put of Host Management's metrics on its line, its birth (the line's start) first."""
        if self.sequence == 0:
            on_line(self.registry, SERIAL, BIRTH_KEY, b"{}", 1)
        self.sequence += 1
        metrics = (HostMetricV2("uptime", self.sequence, "seconds"),)
        on_line(self.registry, SERIAL, HOST_METRICS_KEY, encode_host_metrics_state(HostMetricsState(metrics)),
                self.sequence + 1)


def _node_reads(page):
    """Every node read the pages send, in order, except the shell's fleet host read (HOSTS_READ)."""
    sent = []
    page.on("request", lambda request: sent.append(request.url)
            if "/v1/operator/node/" in request.url and HOSTS_READ not in request.url else None)
    return sent


def _details(region):
    """Open a section's Details (its evidence) unless it is open; returns the section."""
    toggle = region.get_by_role("button", name="Details", exact=True)
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    return region


def _connection(page):
    return page.get_by_role("region", name="Connection", exact=True)


def _software(page):
    return page.get_by_role("region", name="Software", exact=True)


def _layer(page, layer):
    """One software layer's rows: the photo app under the Software section's Details."""
    return _details(_software(page)).get_by_role("group", name=layer, exact=True)


def _boot(page):
    """The Boot facts, under the Connection section's Details."""
    return _details(_connection(page)).get_by_role("group", name="Boot", exact=True)


def _host(page):
    """Host Management's line rows, under the Connection section's Details."""
    return _details(_connection(page)).get_by_role("group", name="Host Management", exact=True)


def test_the_tracer_reaches_a_pi_page_from_the_list_with_standing_and_host_age(page, registry):
    box = Box(registry)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin, "hardware")
        row = hardware_list(page).get_by_role("table", name="Not driving a Frame", exact=True).get_by_role(
            "row").filter(has=page.get_by_role("link", name=NAME, exact=True))
        expect(row).to_contain_text("Standing: Feeds no Frame")
        page.wait_for_timeout(200)
        assert sent == [], "the Hardware list read node records"

        pi = open_pi(page, NAME)
        expect(pi).to_contain_text("Standing: Feeds no Frame")
        # The age is the database's clock less the host line's record (decision 0034).
        expect(_host(page)).to_contain_text(
            re.compile(r"Last reported: Host Management last reported \d+ s ago"))
        assert any(url.endswith(f"/v1/operator/node/devices/{DEVICE_ID}") for url in sent)
        # Leaving the page stops its node read.
        go(page, "wall")
        count = len(sent)
        page.wait_for_timeout(300)
        assert len(sent) == count


def test_the_photo_app_is_under_software_and_nothing_of_the_old_path_is_left(page, registry):
    """S4c-2a-iii and 2a-iv, one-pi-page S3: the Software section says when the photo app was last
    heard, with the Player app's layer under its Details; the Boot facts name the host line's start
    under Connection's Details; and nothing of the old path is left: no App section, no Stage app,
    no Qualified fallback, no App Manager, App Effect Broker or Display Host row. Mutation probe:
    restore an App section on the Pi page -> its region is found, fails."""
    box = Box(registry)
    report_readiness(registry, box.player_id)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, NAME)
        expect(_software(page)).to_contain_text(re.compile(r"Photo app: last heard \d+ s ago"))
        expect(_layer(page, "Player app")).to_contain_text("Player app last reported")
        for gone in ("App Manager", "App Effect Broker", "Display Host"):
            expect(page.get_by_role("main").get_by_role("group", name=gone, exact=True)).to_have_count(0)
        expect(_boot(page)).to_contain_text("Host line: Host Management reported line start epoch")
        main = page.get_by_role("main")
        expect(page.get_by_role("region", name="App", exact=True)).to_have_count(0)
        expect(main.get_by_role("button", name=re.compile("^Stage app"))).to_have_count(0)
        expect(main.get_by_role("button", name=re.compile("^Begin qualifying"))).to_have_count(0)
        expect(main).not_to_contain_text("Qualified fallback")
        expect(main).not_to_contain_text("App operations")


def test_a_missing_field_reads_unknown_naming_it(page, registry):
    box = Box(registry)
    box.host_sample()

    def without_host_value(route):
        data = route.fetch().json()
        data["host"]["received_at"] = None
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    page.route(DEVICE_READ, without_host_value)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, NAME)
        expect(_host(page)).to_contain_text(
            "Last reported: Unknown: host.received_at not served")


def test_a_malformed_read_blanks_one_section_only(page, registry):
    box = Box(registry)
    box.host_sample()

    def drifted(route):
        data = route.fetch().json()
        data["boot_claims"] = 5  # payload drift: a list became a number
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    page.route(DEVICE_READ, drifted)
    with operator_server(registry.db, registry.clock) as origin:
        # The page's clock is held: a next read would try the section again (its reset key), closing
        # its Details.
        connect(page, origin, paused_at=registry.clock.utc())
        player = open_pi(page, NAME)
        # The Boot facts render under Connection's Details: opening them, once the drifted read has
        # landed, throws inside that section.
        expect(_connection(page)).to_contain_text("Read from Central at")
        _connection(page).get_by_role("button", name="Details", exact=True).click()
        expect(_connection(page).get_by_role("alert")).to_have_text(
            "This section could not be shown. The rest of the page is current.")
        # The other sections, the page and the console stay up.
        expect(_layer(page, "Player app")).to_contain_text("Last reported")
        expect(player).to_contain_text("Standing: Feeds no Frame")
        expect(page.get_by_role("region", name="HDMI ports", exact=True)).to_contain_text("HDMI 1")
        go(page, "hardware")
        expect(hardware_list(page).get_by_role("link", name=NAME, exact=True)).to_be_visible()


def test_the_boot_section_holds_node_records_only(page, registry):
    box = Box(registry)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, NAME)
        boot = _boot(page)
        expect(boot).to_contain_text("Host line: Host Management reported line start epoch")
        expect(boot).to_contain_text(
            f"Node boot offer: Issued for boot {BOOT_ID}, not proof the Pi booted")
        expect(boot.locator("p[data-truth]")).to_have_count(2)
        # No V1 boot record, no kernel command line advice: every Pi boots by node path.
        expect(boot).not_to_contain_text("deprecated")
        expect(boot.get_by_role("note")).to_have_count(0)


def test_a_failed_device_read_keeps_its_rows_marked_refresh_failed(page, registry):
    box = Box(registry)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, paused_at=registry.clock.utc())
        open_pi(page, NAME)
        host = _host(page)
        last = re.compile(r"Host Management last reported \d+ s ago")
        expect(host).to_contain_text(last)
        page.route(DEVICE_READ, lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"error": "boom"}'))
        with page.expect_response(DEVICE_READ):
            drive_poll(page)
        expect(_connection(page)).to_contain_text("the last read failed")
        expect(host).to_contain_text(last)


def test_a_reboot_render_error_leaves_the_header_and_health_standing(page, registry):
    """Reboots, on the Pi's page, sits behind its own boundary."""
    box = Box(registry)
    box.host_sample()

    def drifted(route):
        data = route.fetch().json()
        data["reboot_commands"] = 5  # payload drift: only Reboots reads this list
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    page.route(DEVICE_READ, drifted)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        pi = open_pi(page, NAME)
        header = pi.locator("header")
        expect(pi.get_by_role("region", name="Reboots", exact=True).get_by_role("alert")).to_have_text(
            "This section could not be shown. The rest of the page is current.")
        expect(header.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        expect(header).to_contain_text("Standing: Feeds no Frame")
        expect(page.get_by_role("region", name="Health", exact=True)).to_contain_text(
            "Host Management: Host Management last reported")


def test_health_follows_reboot_from_the_fleet_host_read_and_link_keeps_only_the_receipt(page, registry):
    """The Pi's page: HDMI ports, Health (from Central's real fleet host read), Light (the Pi's light
    sensor), Software, Reboots, Connection and the Danger zone; Health's raw disclosure holds the
    sample's lines; Connection's Details keep Host Management's "Last reported" and its line's start."""
    box = Box(registry)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        pi = open_pi(page, NAME)
        sections = pi.locator("section[aria-label]").evaluate_all("(all) => all.map((s) => s.ariaLabel)")
        assert sections == ["Player", "HDMI ports", "Health", "Light", "Software", "Reboots", "Connection", "Danger zone"], \
            sections
        health = page.get_by_role("region", name="Health", exact=True)
        # Health's age is the database's clock less its host line's record (decision 0034).
        expect(health).to_contain_text(re.compile(r"Host Management: Host Management last reported \d+ s ago"))
        health.get_by_role("button", name="Every reported metric", exact=True).click()
        expect(health.get_by_role("list", name="Every reported metric", exact=True)).to_contain_text(
            "uptime: 1 seconds (host sampler)")
        host = _host(page)
        expect(host).to_contain_text(re.compile(r"Last reported: Host Management last reported \d+ s ago"))
        expect(host).to_contain_text("Line start epoch")
        expect(host).not_to_contain_text("uptime")
        expect(host).not_to_contain_text("visible pixels")


def test_a_box_seen_only_at_boot_is_listed_not_enrolled(page, registry):
    box = Box(registry, enrolled=False)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin, "hardware")
        row = hardware_list(page).get_by_role("table", name="Not driving a Frame", exact=True).get_by_role(
            "row").filter(has=page.get_by_role("link", name=NAME, exact=True))
        expect(row).to_contain_text("Standing: Seen at boot, not enrolled")
        page.wait_for_timeout(200)
        assert sent == []
        open_pi(page, NAME)
        expect(_host(page)).to_contain_text("Host Management last reported")
        # Not enrolled: no Software and no Light; the HDMI ports section says why there are none.
        expect(_software(page)).to_have_count(0)
        expect(page.get_by_role("region", name="Light", exact=True)).to_have_count(0)
        expect(page.get_by_role("region", name="HDMI ports", exact=True)).to_have_text(re.compile(
            "The photo app has not reported its HDMI ports yet. It does once the Pi has started."))


def test_a_retired_player_page_reads_no_node_records(page, registry):
    box = Box(registry)
    box.host_sample()
    registry.retire(box.player_id, by="console")
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin)
        page.evaluate("(route) => { window.location.hash = route; }", f"#/hardware/{DEVICE_ID}")
        player = page.locator("main > section:not([hidden])")
        expect(player).to_contain_text("Standing: Retired")
        expect(_connection(page)).to_contain_text("Not read: this Pi is retired")
        expect(player.get_by_role("button", name=re.compile("^Retire"))).to_have_count(0)
        expect(player.get_by_role("button", name="Reboot the Pi", exact=True)).to_have_count(0)
        page.wait_for_timeout(300)
        assert sent == []


def test_the_retired_list_bookmarks_land_on_home(page, registry):
    # No aliases (owner rule): the Equipment and Players lists' bookmarks, and a Pi's old Software and
    # screens page's, are unknown routes, which land where every unknown route does; the sidebar's
    # Fleet group is Hardware.
    enroll(registry, count=1)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        for bookmark in ("#/equipment", "#/players", f"#/players/{DEVICE_ID}"):
            page.goto(origin + "/console" + bookmark)
            expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
            assert current_hash(page) == "#/home"
        nav = page.get_by_role("navigation", name="Sections", exact=True)
        for gone in ("Equipment", "Players", "Software and screens"):
            expect(nav.get_by_role("link", name=gone, exact=True)).to_have_count(0)
        expect(nav.get_by_role("list", name="Fleet", exact=True).get_by_role("link")).to_have_text(
            ["Hardware", "Releases"])


# --- Reboot the Pi (console DDD §10; one-pi-page S1): the header's action, Home's dialog and flow,
# the Reboots section.

REBOOTS = f"**/v1/operator/node/devices/{DEVICE_ID}/reboots"
SOON = 15_000                       # ms: the progress reads the Pi every 2 s, the page every 5 s
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
OUTSTANDING = "Another reboot request for this Player is outstanding; close this dialog and review it."


def _node_server(registry):
    """Central's operator server, and the box's Node online and stating its boot: a reboot names it."""
    _node_states(registry)
    return operator_server(registry.db, registry.clock)


def _node_states(registry):
    reboot_queue(registry.db)   # the reboot route queues RebootPi; the tables hold the worker's heartbeat too
    StatingNode(registry.db, registry.clock, SERIAL, DEVICE_ID).states()


def _asks(registry) -> int:
    """The operator's reboot asks Central recorded (central/fleet/pi_reboot.py)."""
    with registry.db.transaction() as conn:
        return conn.execute("SELECT count(*) AS n FROM events WHERE kind='link-action' "
                            "AND body->>'kind'='reboot-asked'").fetchone()["n"]


def _reboot_posts(page):
    """The body of every reboot request the page sends, in order."""
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith("/reboots") else None)
    return sent


def _lose_first_response(page):
    """The first reboot request reaches Central (its effect is kept) but its answer is lost."""
    state = {"lost": False}

    def handle(route):
        if state["lost"]:
            route.fallback()
            return
        state["lost"] = True
        route.fetch()
        route.fulfill(status=502, body="")

    page.route(REBOOTS, handle)


class _HeldDeviceRead:
    """Serve the device read as last fetched once frozen: a read that has not arrived yet.

    `freeze()` returns only once the page holds a read fetched before it and no fetch is in
    flight, so a read already on its way to Central cannot arrive after the test moves
    Central on (its clock, another page's commit) and overtake the frozen one.
    """

    def __init__(self, page):
        self.page, self.on, self.body, self.in_flight, self.served = page, False, None, 0, 0
        page.route(DEVICE_READ, self._handle)

    def _handle(self, route):
        if self.on and self.body is not None:
            self.served += 1
            route.fulfill(status=200, content_type="application/json", body=self.body)
            return
        self.in_flight += 1
        try:
            response = route.fetch()
            self.body = response.text()
            route.fulfill(response=response)
        finally:
            self.in_flight -= 1

    def freeze(self, timeout_ms=15_000):
        self.on, self.served = True, 0
        waited = 0
        while self.in_flight or not self.served:
            assert waited < timeout_ms, "no held device read was served"
            self.page.wait_for_timeout(50)
            waited += 50

    def release(self):
        self.on = False


def _actions(page, name=NAME):
    """The Pi header's actions: Restart app (when it feeds a Frame) and Reboot the Pi."""
    return page.get_by_role("group", name=f"Actions for {name}", exact=True)


def _reboots(page):
    """The Reboots section: every reboot Central recorded for the Pi."""
    return page.get_by_role("region", name="Reboots", exact=True)


def _ask_reboot(page, name=NAME):
    """Press the header's Reboot the Pi: Home's confirm dialog, not yet answered, once the
    progress's own node read has landed (the request is frozen from it at the press)."""
    node_read = lambda response: (response.request.method == "GET"      # noqa: E731
                                  and response.url.endswith(f"/node/devices/{DEVICE_ID}"))
    with page.expect_response(node_read, timeout=SOON):
        _actions(page, name).get_by_role("button", name="Reboot the Pi", exact=True).click()
    dialog = page.get_by_role("dialog", name=f"Reboot {name}?", exact=True)
    expect(dialog).to_be_visible()
    return dialog


def _confirm(dialog):
    """Press the dialog's Reboot the Pi. A press before the progress's node read landed says so and
    sends nothing, so it is pressed again."""
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Pi's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def _progress(page, name=NAME):
    title = f"Rebooting {name}"
    return (page.get_by_role("main").get_by_role("group", name=title, exact=True),
            page.get_by_role("main").get_by_role("list", name=title, exact=True))


def test_reboot_the_pi_confirms_naming_its_frames_and_a_recorded_reboot_is_requested(page, registry):
    box = Box(registry)
    registry.create_frame(frame_create("lobby", x_mm=100, y_mm=100), by="console")
    registry.bind("lobby", box.player_id, "HDMI-A-1", expected_generation=0, by="console")
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        connect(page, origin)
        open_pi(page, NAME)
        expect(_reboots(page)).to_contain_text("No reboot recorded for this Pi.", timeout=SOON)
        dialog = _ask_reboot(page)
        # It blacks every Frame the Pi feeds and cannot be taken back: the dialog says so, by name.
        expect(dialog).to_contain_text("Every Frame this Pi feeds goes dark")
        expect(dialog).to_contain_text("It cannot be taken back.")
        assert sent == []
        _confirm(dialog)
        progress, steps = _progress(page)
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(rf"Requested\s*{TIME}$"), re.compile(r"Accepted by the Pi\s*Now$"),
             re.compile(r"Showing again\s*Not yet$")], timeout=SOON)
        # One ask of a Pi at a time: the header's action waits while it has not ended (Restart Player
        # waits too: tests/browser/test_pi_asks_browser.py; this Pi's Node says nothing of its Player).
        expect(_actions(page).get_by_role("button", name="Reboot the Pi", exact=True)).to_be_disabled()
        row = _reboots(page).get_by_role("listitem").first
        expect(row).to_contain_text("Requested · delivery unknown", timeout=SOON)
        row.get_by_role("button", name="Details").click()
        expect(row).to_contain_text(f"Command{sent[0]['command_id']}")
        assert len(sent) == 1
        assert set(sent[0]) == {"command_id", "reason"} and sent[0]["reason"].startswith("console/")
    assert _asks(registry) == 1


def test_a_lost_answer_is_retried_with_the_identical_body(page, registry):
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        _lose_first_response(page)
        connect(page, origin)
        open_pi(page, NAME)
        dialog = _ask_reboot(page)
        expect(dialog).to_contain_text("The Pi restarts")
        confirm = dialog.get_by_role("button", name="Reboot the Pi", exact=True)
        # A press before the progress's node read landed says so and sends nothing: press again.
        lost = re.compile("Central did not answer. Check this after the next refresh.")
        for _ in range(10):
            confirm.click()
            try:
                expect(dialog.get_by_role("status")).to_have_text(lost, timeout=1500)
                break
            except AssertionError:
                expect(dialog.get_by_role("status")).to_contain_text("Still reading this Pi's state from Central.")
        expect(dialog.get_by_role("status")).to_have_text(lost, timeout=SOON)
        # Pressed again: the body frozen at the first press, which Central answers as already recorded.
        confirm.click()
        expect(dialog).to_have_count(0, timeout=SOON)
        expect(_progress(page)[1]).to_be_visible()
        assert len(sent) == 2 and sent[0] == sent[1]
    assert _asks(registry) == 1


def test_a_double_click_on_the_confirm_sends_one_post(page, registry):
    """R1: the dialog's confirm, double-clicked, sends one reboot request (the dialog's busy and the
    per-device guard inside `sendReboot`, tests/test_console_fleet_commands.py)."""
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        connect(page, origin)
        open_pi(page, NAME)
        dialog = _ask_reboot(page)
        page.wait_for_timeout(300)
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).dblclick()
        expect(dialog).to_have_count(0, timeout=SOON)
        expect(_progress(page)[1]).to_be_visible()
        page.wait_for_timeout(500)
        assert len(sent) == 1
    assert _asks(registry) == 1


def test_a_reboot_the_pi_did_not_take_reads_not_delivered_and_may_be_asked_again(page, registry):
    """The worker runs the queued reboot (the real handler; this Pi has no link to answer): the
    progress stops at "Accepted by the Pi" with no link (this is the Pi's own page), the Reboots
    section reads Not delivered, and once the progress is put away Reboot the Pi is offered again."""
    Box(registry)
    with _node_server(registry) as origin:
        connect(page, origin)
        open_pi(page, NAME)
        _confirm(_ask_reboot(page))
        progress, steps = _progress(page)
        expect(_reboots(page)).to_contain_text("Requested · delivery unknown", timeout=SOON)
        run_queued(registry.db, DEVICE_ID, delivered=False)
        failed = progress.get_by_role("alert")
        expect(failed).to_contain_text(f"{NAME}: Not back.", timeout=SOON)
        expect(failed).to_contain_text("The reboot stopped at “Accepted by the Pi”")
        expect(failed.get_by_role("link")).to_have_count(0)
        # The Pi feeds no Frame: its third step is its start, never its Frames.
        expect(steps.get_by_role("listitem").nth(2)).to_have_text(re.compile(r"Started again\s*Not yet$"))
        expect(_reboots(page)).to_contain_text(
            "Not delivered: the Pi had no connection to Central or did not answer", timeout=SOON)
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(steps).to_have_count(0)
        expect(_actions(page).get_by_role("button", name="Reboot the Pi", exact=True)).to_be_enabled()


def test_an_accepted_reboot_reads_in_the_reboots_section_with_its_details(page, registry):
    Box(registry)
    command = uuid4()
    _node_states(registry)
    ask_reboot(registry.db, registry.clock, DEVICE_ID, command, reason="operator:fixture")
    run_queued(registry.db, DEVICE_ID, delivered=True)
    with _node_server(registry) as origin:
        connect(page, origin)
        open_pi(page, NAME)
        row = _reboots(page).get_by_role("listitem").first
        expect(row).to_contain_text("Accepted by the Pi", timeout=SOON)
        expect(row).to_contain_text(re.compile(rf"answered {TIME}"))
        row.get_by_role("button", name="Details").click()
        expect(row).to_contain_text(f"Command{command}")
        expect(row).to_contain_text("Reasonoperator:fixture")
        # Accepted is a settled answer, so a new request may be made.
        expect(_actions(page).get_by_role("button", name="Reboot the Pi", exact=True)).to_be_enabled()
        expect(page.get_by_role("main")).not_to_contain_text("ubsequent boot")


def test_another_request_outstanding_is_refused_at_the_press_and_sends_nothing(page, registry):
    """The request is frozen at the press from the progress's newest node read: once that read lists
    another page's outstanding request, the confirm answers in Central's own words for it and no
    request is sent."""
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        connect(page, origin)
        open_pi(page, NAME)
        dialog = _ask_reboot(page)
        # Another tab's request, recorded by Central's real reboot owner after the dialog opened.
        ask_reboot(registry.db, registry.clock, DEVICE_ID, uuid4())
        registry.clock.advance(5)
        listed = lambda response: (response.request.method == "GET"      # noqa: E731
                                   and response.url.endswith(f"/node/devices/{DEVICE_ID}")
                                   and len(response.json()["reboot_commands"]) == 1)
        page.wait_for_event("response", listed, timeout=SOON)
        page.wait_for_timeout(2500)       # both node reads (the progress's every 2 s) list it
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        expect(dialog.get_by_role("status")).to_have_text(OUTSTANDING)
        assert sent == []
    assert _asks(registry) == 1


def test_centrals_outstanding_fence_reads_as_changed(page, registry):
    """A 409 node_reboot_outstanding (another page's request committed after this page's newest
    read) is worded as the console's own refusal is, never as a refusal of this Pi."""
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        held = _HeldDeviceRead(page)
        connect(page, origin)
        open_pi(page, NAME)
        dialog = _ask_reboot(page)
        held.freeze()  # the other page's commit lands after this page's newest read
        ask_reboot(registry.db, registry.clock, DEVICE_ID, uuid4())
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        expect(dialog.get_by_role("status")).to_have_text(OUTSTANDING)
        assert len(sent) == 1
    assert _asks(registry) == 1
