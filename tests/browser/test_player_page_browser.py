"""The Hardware list and a Node's one page against real node records (decision 0038, steps 5 and 6).

The CI-gated fleet browser suite (R11): the production app on the loopback harness with node
management mounted (`operator_server`), the box's boot offer through
Central's real boot service, its host line recorded through Central's real link store (decision
0034) and a real Registry Player enrolled on the same device. It proves the device-keyed join,
the node read (only on an open Node's page), where each fact stands, the per-section error boundary and
the retired `#/equipment`, `#/players` and `#/players/<id>` bookmarks (no aliases); and Reboot the Node
from the Node's section against Central's real reboot owner: the one dialog, the request frozen at the
press and re-sent unchanged after a lost answer, one POST for a double click, the section's words for the
newest one, and (R0) the one send rule: another outstanding request refuses the press without a POST.

Every assertion is behavioural (role, text, outcome).
"""

import json
import os
import re
from uuid import uuid4

import pytest
from console_tasks import connect, current_hash, frame_name, go, hardware_list, open_node, visit
from operator_harness import (
    drive_poll,
    operator_server,
    report_readiness,
)
from playwright.sync_api import expect
from support.devices import node_of
from support.frames import frame_create
from support.pi_reboots import (
    BOOT,
    NEXT_BOOT,
    StatingNode,
    ask_reboot,
    install_reboot,
    reboot_queue,
    run_queued,
)
from test_fleet_attempts import BOOT_ID, DEVICE_ID, SERIAL
from test_node_boot import cold_setup
from test_node_fleet_hosts import on_line
from test_registry import enroll

from central.fleet.pi_reboot import NODE_REBOOT_SECONDS
from contracts.node_boot import NodeBootRequestV2
from contracts.node_observation import HostMetricsState, HostMetricV2, encode_host_metrics_state
from contracts.node_state import HOST_METRICS_KEY

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

NAME = f"Node {SERIAL[-6:]}"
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
        """One put of Host Management's metrics on its line."""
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
    toggle = region.get_by_role("button", name=re.compile(r"^Details of ")).first
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    expect(toggle).to_have_attribute("aria-expanded", "true")
    return region


def _node(page):
    """The Node section: what the Node says of itself, its newest reboot, and its records under Details."""
    return page.get_by_role("region", name="Node", exact=True)


def _player(page):
    return page.get_by_role("region", name="Player", exact=True)


def _listed(page):
    return hardware_list(page).get_by_role("table", name="Feeds no Frame", exact=True).get_by_role(
        "row").filter(has=page.get_by_role("link", name=NAME, exact=True))


def test_the_tracer_reaches_a_node_from_the_list_and_only_its_page_reads_its_records(page, registry):
    Box(registry).host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin, "hardware")
        expect(_listed(page)).to_be_visible()
        page.wait_for_timeout(200)
        assert sent == [], "the Hardware list read node records"

        open_node(page, NAME)
        expect(_details(_node(page))).to_contain_text(re.compile(r"Stated (\w+ )?\d\d:\d\d"))
        assert any(url.endswith(f"/v1/operator/node/devices/{DEVICE_ID}") for url in sent)
        # Leaving the page stops its node read.
        go(page, "wall")
        count = len(sent)
        page.wait_for_timeout(300)
        assert len(sent) == count


def test_each_fact_stands_in_its_own_layer_and_nothing_of_the_old_path_is_left(page, registry):
    """The page's sections are its layers (decision 0038); when the Player was last heard and the last
    boot offer are evidence, under Details. Mutation probe: give the readings a section of their own
    again -> the sections differ, fails."""
    box = Box(registry)
    report_readiness(registry, box.player_id)
    box.host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        node_page = open_node(page, NAME)
        sections = node_page.locator("section[aria-label]").evaluate_all("(all) => all.map((s) => s.ariaLabel)")
        assert sections == ["Node", "Player", "HDMI 1", "Light Sensor", "Everyday photos", "Log", "Danger zone"], sections
        expect(_node(page)).not_to_contain_text("uptime")
        expect(_details(_player(page))).to_contain_text(re.compile(r"Last heard: \d+ s ago"))
        node = _details(_node(page))
        expect(node).to_contain_text(f"Last boot offer: given for start {BOOT_ID}")
        node.get_by_role("button", name="Every reported value", exact=True).click()
        expect(node.get_by_role("list", name="Every reported value", exact=True)).to_contain_text(
            "uptime: 1 seconds")
        main = page.get_by_role("main")
        expect(main.get_by_role("button", name=re.compile("^(Stage app|Begin qualifying)"))).to_have_count(0)
        for gone in ("Qualified fallback", "Host Management", "App Manager", "Photo app", "photo app"):
            expect(main).not_to_contain_text(gone)


def test_a_malformed_read_blanks_one_section_only(page, registry):
    """The Node section, which words the newest reboot, sits behind its own boundary."""
    Box(registry).host_sample()
    _node_states(registry)

    def drifted(route):
        data = route.fetch().json()
        data["reboot"] = {"state": "late"}  # payload drift: no steps
        route.fulfill(status=200, content_type="application/json", body=json.dumps(data))

    page.route(DEVICE_READ, drifted)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        node_page = open_node(page, NAME)
        expect(_node(page).get_by_role("alert")).to_have_text(
            "This section could not be shown. The rest of the page is current.")
        # The other sections, the page and the console stay up.
        expect(node_page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        expect(_details(_player(page))).to_contain_text("Enrolled")
        expect(page.get_by_role("region", name="Danger zone", exact=True)).to_be_visible()
        go(page, "hardware")
        expect(hardware_list(page).get_by_role("link", name=NAME, exact=True)).to_be_visible()


def test_a_failed_device_read_keeps_what_it_last_read(page, registry):
    Box(registry).host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, paused_at=registry.clock.utc())
        open_node(page, NAME)
        node = _details(_node(page))
        offer = f"Last boot offer: given for start {BOOT_ID}"
        expect(node).to_contain_text(offer)
        page.route(DEVICE_READ, lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"error": "boom"}'))
        with page.expect_response(DEVICE_READ):
            drive_poll(page)
        expect(node).to_contain_text(offer)


def test_a_box_seen_only_at_boot_is_listed_and_says_no_player_enrolled(page, registry):
    Box(registry, enrolled=False).host_sample()
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin, "hardware")
        expect(_listed(page)).to_be_visible()
        page.wait_for_timeout(200)
        assert sent == []
        open_node(page, NAME)
        expect(_details(_player(page))).to_contain_text("No Player has enrolled on this Node.")
        # No Player, so no light Sensor is read; the ports say why there are none.
        expect(page.get_by_role("region", name="Light Sensor", exact=True)).to_have_count(0)
        expect(page.get_by_role("region", name="HDMI ports", exact=True)).to_contain_text(
            "It has not reported its HDMI ports yet. It does once it has started.")


def test_a_retired_nodes_page_reads_no_node_records(page, registry):
    box = Box(registry)
    box.host_sample()
    registry.retire(node_of(registry, box.player_id), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        sent = _node_reads(page)
        connect(page, origin)
        visit(page, f"#/hardware/{DEVICE_ID}")
        main = page.get_by_role("main")
        expect(main).to_contain_text("Not read: this Node is retired")
        expect(main).to_contain_text("Retired")
        expect(main.get_by_role("button", name=re.compile("^(Retire|Reboot)"))).to_have_count(0)
        main.get_by_role("button", name="Details", exact=True).click()
        expect(main).to_contain_text(f"Device id: {DEVICE_ID}")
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
        expect(nav.get_by_role("list", name="Set up", exact=True).get_by_role("link")).to_have_text(
            ["Wall", "Hardware", "Releases"])


# --- Reboot the Node: the Node section's action, the one dialog and flow (decision 0038).

REBOOTS = f"**/v1/operator/node/devices/{DEVICE_ID}/reboots"
SOON = 15_000                       # ms: the progress reads the Pi every 2 s, the page every 5 s
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
OUTSTANDING = "Another reboot of this Node is already on its way."


def _node_server(registry):
    """Central's operator server, and the box's Node online and stating its boot: a reboot names it."""
    _node_states(registry)
    return operator_server(registry.db, registry.clock)


def _node_states(registry) -> StatingNode:
    reboot_queue(registry.db)   # the reboot route queues RebootPi; the tables hold the worker's heartbeat too
    node = StatingNode(registry.db, registry.clock, SERIAL, DEVICE_ID)
    node.states(wrong=())
    return node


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


def _reboot(page):
    return _node(page).get_by_role("button", name="Reboot the Node", exact=True)


def _ask_reboot(page, name=NAME):
    """Press Reboot the Node: its confirm dialog, not yet answered, once the
    progress's own node read has landed (the request is frozen from it at the press)."""
    node_read = lambda response: (response.request.method == "GET"      # noqa: E731
                                  and response.url.endswith(f"/node/devices/{DEVICE_ID}"))
    with page.expect_response(node_read, timeout=SOON):
        _reboot(page).click()
    dialog = page.get_by_role("dialog", name=f"Reboot {name}?", exact=True)
    expect(dialog).to_be_visible()
    return dialog


def _confirm(dialog):
    """Press the dialog's Reboot the Node. A press before the progress's node read landed says so and
    sends nothing, so it is pressed again."""
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Node's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def _progress(page, name=NAME):
    title = f"Rebooting {name}"
    return (page.get_by_role("main").get_by_role("group", name=title, exact=True),
            page.get_by_role("main").get_by_role("list", name=title, exact=True))


def test_reboot_the_pi_confirms_naming_its_frames_and_a_recorded_reboot_is_requested(page, registry):
    box = Box(registry)
    registry.create_frame(frame_create("lobby", x_mm=100, y_mm=100), by="console")
    registry.bind("lobby", node_of(registry, box.player_id), "HDMI-A-1", expected_generation=0, by="console")
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        connect(page, origin)
        open_node(page, "lobby Node")
        expect(_node(page)).to_contain_text("Healthy", timeout=SOON)
        dialog = _ask_reboot(page, "lobby Node")
        # It blacks every Frame the Pi feeds and cannot be taken back: the dialog says so, by name.
        expect(dialog).to_contain_text(f"Every Frame it feeds goes dark for a few minutes: {frame_name(registry, 'lobby')}.")
        expect(dialog).to_contain_text("It cannot be taken back.")
        assert sent == []
        _confirm(dialog)
        progress, steps = _progress(page, "lobby Node")
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(rf"Asked\s*{TIME}$"), re.compile(r"Accepted\s*Now$"),
             re.compile(r"Online again\s*Not yet$")], timeout=SOON)
        # One ask of a Pi at a time: the header's action waits while it has not ended (Restart Player
        # waits too: tests/browser/test_pi_asks_browser.py; this Pi's Node says nothing of its Player).
        expect(_reboot(page)).to_be_disabled()
        # Its steps are drawn once, in the Node's section, whose Details hold the record.
        expect(_details(_node(page))).to_contain_text(f"Request: {sent[0]['command_id']}", timeout=SOON)
        expect(_node(page).get_by_role("list")).to_have_count(1)
        assert len(sent) == 1
        assert set(sent[0]) == {"command_id", "reason"} and sent[0]["reason"].startswith("console/")
    assert _asks(registry) == 1


def test_a_lost_answer_is_retried_with_the_identical_body(page, registry):
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        _lose_first_response(page)
        connect(page, origin)
        open_node(page, NAME)
        dialog = _ask_reboot(page)
        expect(dialog).to_contain_text("It takes a few minutes. It cannot be taken back.")
        confirm = dialog.get_by_role("button", name="Reboot the Node", exact=True)
        # A press before the progress's node read landed says so and sends nothing: press again.
        lost = re.compile("Central did not answer. Check this after the next refresh.")
        for _ in range(10):
            confirm.click()
            try:
                expect(dialog.get_by_role("status")).to_have_text(lost, timeout=1500)
                break
            except AssertionError:
                expect(dialog.get_by_role("status")).to_contain_text("Still reading this Node's state from Central.")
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
        open_node(page, NAME)
        dialog = _ask_reboot(page)
        page.wait_for_timeout(300)
        dialog.get_by_role("button", name="Reboot the Node", exact=True).dblclick()
        expect(dialog).to_have_count(0, timeout=SOON)
        expect(_progress(page)[1]).to_be_visible()
        page.wait_for_timeout(500)
        assert len(sent) == 1
    assert _asks(registry) == 1


def test_a_reboot_the_node_did_not_answer_says_so_and_may_be_asked_again(page, registry):
    """The worker runs the queued reboot (the real handler; this Node has no link to answer): the
    progress stops at "Accepted" with no link (this is the Pi's own page), and once it is put away the
    Node section still says how the newest reboot stands and Reboot the Pi is offered again."""
    Box(registry)
    with _node_server(registry) as origin:
        connect(page, origin)
        open_node(page, NAME)
        _confirm(_ask_reboot(page))
        progress, steps = _progress(page)
        expect(steps.get_by_role("listitem").nth(0)).to_have_text(re.compile(rf"Asked\s*{TIME}$"), timeout=SOON)
        run_queued(registry.db, DEVICE_ID, delivered=False)
        failed = progress.get_by_role("alert")
        expect(failed).to_contain_text(f"{NAME}: Not rebooted.", timeout=SOON)
        expect(failed).to_contain_text("The Node did not answer.")
        expect(progress.get_by_text("The Node did not answer.")).to_have_count(1)     # said once
        expect(progress.get_by_role("status")).to_have_count(0)
        expect(failed.get_by_role("link")).to_have_count(0)
        expect(steps.get_by_role("listitem").nth(2)).to_have_text(re.compile(r"Online again\s*Not yet$"))
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(steps).to_have_count(0)
        expect(_node(page).get_by_role("alert")).to_contain_text("The Node did not answer.")
        expect(_node(page).get_by_text("The Node did not answer.")).to_have_count(1)
        expect(_reboot(page)).to_be_enabled()


def test_a_reboot_of_a_node_that_feeds_no_frame_ends_at_its_next_boot_late_or_not(page, registry):
    """Acceptance 2's other half, and the late words: the same steps whatever the Pi feeds; past Central's
    limit it has not come back, and the Node's next boot still ends it. Mutation probe: stop reading a
    late reboot -> it never reads Online again, fails."""
    Box(registry)
    node = _node_states(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_node(page, NAME)
        _confirm(_ask_reboot(page))
        progress, steps = _progress(page)
        expect(steps.get_by_role("listitem").nth(0)).to_have_text(re.compile(rf"Asked\s*{TIME}$"), timeout=SOON)
        run_queued(registry.db, DEVICE_ID)
        with registry.db.transaction() as conn:
            conn.execute("UPDATE events SET recorded_at = recorded_at - %s WHERE device_id = %s AND kind = 'link-action'",
                         (NODE_REBOOT_SECONDS + 1, DEVICE_ID))
        expect(progress.get_by_role("alert")).to_contain_text("Has not come back", timeout=SOON)
        expect(steps.get_by_role("listitem").nth(2)).to_have_text(re.compile(r"Online again\s*Now$"))
        node.states(NEXT_BOOT, wrong=())
        expect(steps.get_by_role("listitem").nth(2)).to_have_text(re.compile(rf"Online again\s*{TIME}$"), timeout=SOON)
        expect(progress.get_by_role("status")).to_have_text("Finished.")
        expect(progress.get_by_role("alert")).to_have_count(0)


def test_a_reboot_asked_elsewhere_shows_in_the_node_section_with_its_details(page, registry):
    Box(registry)
    command = uuid4()
    node = _node_states(registry)
    ask_reboot(registry.db, registry.clock, DEVICE_ID, command, reason="operator:fixture")
    run_queued(registry.db, DEVICE_ID, delivered=True)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_node(page, NAME)
        steps = _node(page).get_by_role("list")
        expect(steps.get_by_role("listitem").nth(1)).to_have_text(re.compile(rf"Accepted\s*{TIME}$"), timeout=SOON)
        expect(_details(_node(page))).to_contain_text(f"Request: {command}")
        expect(_node(page)).to_contain_text("Reason: operator:fixture")
        # Whoever asked it, the button waits until it has ended.
        expect(_reboot(page)).to_be_disabled()
        # Past Central's limit it reads as one asked here does: the card, and no line that still waits.
        with registry.db.transaction() as conn:
            conn.execute("UPDATE events SET recorded_at = recorded_at - %s WHERE device_id = %s AND kind = 'link-action'",
                         (NODE_REBOOT_SECONDS + 1, DEVICE_ID))
        late = _node(page).get_by_role("alert")
        expect(late).to_contain_text("Has not come back", timeout=SOON)
        expect(late).to_contain_text("The Node has not said it started again since it was asked to reboot.")
        expect(_node(page)).not_to_contain_text("Waiting for")
        expect(_reboot(page)).to_be_enabled()
        node.states(NEXT_BOOT, wrong=())
        expect(steps).to_have_count(0, timeout=SOON)
        expect(_node(page)).to_contain_text("Newest reboot: Online again")


def _install(registry, *, boot: str):
    """An Install of v2.2.0 on the start the Node states (none: ""), its reboot run by the worker."""
    install_reboot(registry.db, registry.clock, DEVICE_ID, boot=boot, version="v2.2.0")
    run_queued(registry.db, DEVICE_ID)


def test_an_install_that_starts_another_version_says_so(page, registry):
    """Acceptance 3."""
    Box(registry)
    node = _node_states(registry)
    _install(registry, boot=BOOT)
    node.states(NEXT_BOOT, "v2.1.0", wrong=())
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_node(page, NAME)
        expect(_node(page)).to_contain_text("Reboot for v2.2.0, asked", timeout=SOON)
        expect(_node(page)).to_contain_text("Started on another version.")
        for word in ("Did not happen", "Finished.", "Stopped at"):   # it is online again, and not as asked
            expect(_node(page)).not_to_contain_text(word)
        node.states(str(uuid4()), "v2.2.0", wrong=())      # it took it at a later start: nothing is left to say
        expect(_node(page)).not_to_contain_text("Started on another version.", timeout=2 * SOON)   # the fleet host read


def test_a_node_on_an_older_release_is_online_silent_and_needs_an_install_first(page, registry):
    """A Node that states nothing of itself: Online, the rest Can't tell, no Reboot and why; an Install's
    reboot names no start, so it was asked of nobody and the version waits for its next power cycle."""
    box = Box(registry)
    node = _node_states(registry)
    node.silent()
    _install(registry, boot="")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_node(page, NAME)
        section = _node(page)
        expect(section).to_contain_text("Online", timeout=SOON)
        expect(section).to_contain_text("Can't tell")
        expect(section).to_contain_text(f"It runs {box.offer.base.tag}, an older release, which says nothing about "
                                        "itself, so it cannot be rebooted or restarted from here.")   # Central's offer names it
        expect(section.get_by_role("link", name="Install a newer version on Releases", exact=True)).to_be_visible()
        # It is no fault: nobody is needed, and the menu counts nothing (decision 0038, step 6).
        expect(page.get_by_role("navigation", name="Sections", exact=True).get_by_role(
            "link", name="Hardware", exact=True)).to_be_visible()
        expect(_reboot(page)).to_have_count(0)
        expect(section).to_contain_text("It takes this version at its next power cycle.", timeout=SOON)
        expect(_player(page)).to_contain_text("Can't tell")
        expect(_player(page)).to_contain_text("See Node.")


def test_another_request_outstanding_is_refused_at_the_press_and_sends_nothing(page, registry):
    """The request is frozen at the press from the progress's newest node read: once that read shows
    another page's outstanding request, the confirm answers in Central's own words for it and no
    request is sent."""
    Box(registry)
    with _node_server(registry) as origin:
        sent = _reboot_posts(page)
        connect(page, origin)
        open_node(page, NAME)
        dialog = _ask_reboot(page)
        # Another tab's request, recorded by Central's real reboot owner after the dialog opened.
        ask_reboot(registry.db, registry.clock, DEVICE_ID, uuid4())
        registry.clock.advance(5)
        listed = lambda response: (response.request.method == "GET"      # noqa: E731
                                   and response.url.endswith(f"/node/devices/{DEVICE_ID}")
                                   and response.json()["reboot"] is not None)
        page.wait_for_event("response", listed, timeout=SOON)
        page.wait_for_timeout(2500)       # both node reads (the progress's every 2 s) list it
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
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
        open_node(page, NAME)
        dialog = _ask_reboot(page)
        held.freeze()  # the other page's commit lands after this page's newest read
        ask_reboot(registry.db, registry.clock, DEVICE_ID, uuid4())
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
        expect(dialog.get_by_role("status")).to_have_text(OUTSTANDING)
        assert len(sent) == 1
    assert _asks(registry) == 1
