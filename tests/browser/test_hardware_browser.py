"""Hardware (decision 0038, steps 5 and 6): does every Node, and Central itself, work?

Against Central's own host read and the house of Home's tests (home_house.py): each Node's layers are what
it states on its bus, recorded by the real link store; who needs a person is Central's answer
(central/fleet/needs_you.py). The list, its order and groups, the menu's count and its colour, a Node's
page beside them, Central away, and both pages on a phone and under axe, dark and light. Every assertion
is behavioural (role, text, geometry).
"""

import json
import os
import re
from uuid import uuid4

import pytest
from console_tasks import axe_violations, connect, go, hardware_list, more_tab, open_node, visit
from home_house import home_server
from operator_harness import assert_fits_width, operator_server
from playwright.sync_api import expect
from support.devices import node_of, seed_device
from support.node_statements import display_state, port_out, port_state
from support.pi_reboots import StatingNode, reboot_queue
from test_fleet_attempts import DEVICE_ID
from test_fleet_attempts import SERIAL as STATED_SERIAL
from test_registry import enroll

from contracts.layers import DisplayWord, NodeFault, PlayerStopped, PlayerWord, StartStepName
from contracts.node_state import StartFailure, StartStep

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

HOSTS = "**/v1/operator/node/hosts"
SOON = 2 * 15_000                  # ms: the host read comes every 15 s
PHONE = {"width": 390, "height": 844}
KITCHEN, HALL, SPARE = "10000000aaaa0001", "10000000bbbb0002", "10000000cccc0003"
# The six words of a Frame's status that no layer of a Node also uses (decision 0036): a Frame's state is
# on its own page and on Home, never on Hardware nor a Node's page.
FRAME_WORDS = re.compile(r"\b(Showing|Resting|Getting ready|Check its Position|Nothing to show)\b")


def _name(serial):
    """Each Node by the Frame it feeds in this house, else by its serial (central/fleet/node_names.py)."""
    return {KITCHEN: "Kitchen Node", HALL: "Hall Node"}.get(serial, f"Node {serial[-6:]}")


def _names(page, group):
    """The Nodes' names down one group's table, in order."""
    return hardware_list(page).get_by_role("table", name=group, exact=True).locator(
        "tbody th > a:first-child").all_inner_texts()


def _row(page, name):
    return hardware_list(page).get_by_role("row").filter(has=page.get_by_role("link", name=name, exact=True))


def _menu(page, says):
    """The menu's Hardware entry, by what it says needs a person ("" for nothing)."""
    name = "Hardware" if says == "" else f"Hardware, {says}"
    return page.get_by_role("navigation", name="Sections", exact=True).get_by_role("link", name=name, exact=True)


def _region(page, name):
    return page.get_by_role("main").get_by_role("region", name=name, exact=True)


def _well(house, pi):
    """Its Frames shown, and on each of its ports a Display that is on."""
    house.shows(pi)
    house.verdict(pi)
    for output_id in pi.frames:
        house.display_says(pi, display_state(output_id))


def test_the_list_groups_nodes_worst_first_by_who_needs_a_person(page, registry):
    """Mutation probes: count the needs and not the Nodes -> the menu says 3, fails; colour a bad word
    without Central listing it -> the spare's cable out reads as an alarm, fails."""
    gone, _, _ = enroll(registry, count=1)
    registry.retire(node_of(registry, gone["player_id"]), by="console")
    with home_server(registry) as (origin, house):
        house.hub()
        # Named so that name order is the reverse of worst first.
        kitchen = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        hall = house.pi(HALL, ("hall", "Hall"))
        spare = house.pi(SPARE)
        for pi in (kitchen, hall):
            _well(house, pi)
        house.player_says(hall, PlayerWord.STOPPED, None, why_stopped=PlayerStopped.ENDED)
        house.node_says(hall, wrong=(NodeFault.TOO_HOT,))
        house.port_says(spare, port_out())                  # nothing is plugged in, and nobody misses it
        connect(page, origin, "hardware")
        expect(_row(page, _name(HALL))).to_have_attribute("data-severity", "alarm")
        titles = hardware_list(page).get_by_role("table").evaluate_all("(all) => all.map((t) => t.ariaLabel)")
        assert titles == ["Feeds a Frame", "Feeds no Frame", "Retired"]
        assert _names(page, "Feeds a Frame") == [_name(HALL), _name(KITCHEN)]
        assert _names(page, "Feeds no Frame") == [_name(SPARE)]
        row = _row(page, _name(HALL))
        for word in ("Online", "Too hot", "Player: Stopped", "Hall", "v1.4.2", "Raspberry Pi 5"):
            expect(row).to_contain_text(word)
        expect(_row(page, _name(KITCHEN))).to_have_attribute("data-severity", "ok")
        expect(_row(page, _name(SPARE))).to_have_attribute("data-severity", "ok")
        expect(_row(page, _name(SPARE))).not_to_contain_text("HDMI 1")
        # One Node with two things wrong is one visit; the house is counted once, where it can be fixed.
        expect(_menu(page, "1 needs you")).to_be_visible()
        expect(_region(page, "Central")).to_contain_text("Working")
        assert not FRAME_WORDS.search(page.get_by_role("main").inner_text())

        open_node(page, _name(SPARE))
        expect(_region(page, "HDMI 1")).to_contain_text("Disconnected")
        expect(_region(page, "HDMI 1").locator("[data-severity]").first).to_have_attribute("data-severity", "unknown")


def test_a_cable_out_and_back_is_told_and_untold_without_a_reload(page, registry):
    """Over Central's real read. Mutation probe: put the Frame's status on its port -> a Frame word is
    found on the page, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        _well(house, pi)
        connect(page, origin, "hardware")
        expect(_menu(page, "")).to_be_visible()
        open_node(page, _name(KITCHEN))
        port = _region(page, "HDMI 1")
        expect(port).to_contain_text("Connected")
        display = port.get_by_role("group", name="Display", exact=True)
        expect(display).to_contain_text("On")
        # It is asked only around a power change: its word is never said without when that was.
        expect(display).to_contain_text("when last asked, ")

        house.port_says(pi, port_out())
        house.display_says(pi, display_state(word=DisplayWord.CANT_TELL))
        expect(port).to_contain_text("Disconnected", timeout=SOON)
        expect(port).to_contain_text("Check the cable at both ends, and that the display has power.")
        expect(display).to_contain_text("Can't tell", timeout=SOON)
        expect(_menu(page, "1 needs you")).to_be_visible()
        assert not FRAME_WORDS.search(page.get_by_role("main").inner_text())

        house.hub()                        # the worker's heartbeat, which a wait of two host reads outlives
        house.port_says(pi, port_state())
        house.display_says(pi, display_state())
        expect(port).to_contain_text("Connected", timeout=SOON)
        expect(display).to_contain_text("when last asked, ", timeout=SOON)
        expect(_menu(page, "")).to_be_visible(timeout=SOON)


def test_with_central_away_every_layer_cannot_tell_and_the_rows_stay(page, registry):
    """Mutation probe: word Central from its last read alone, leaving /healthz out -> it still reads
    Working while it answers nothing, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        _well(house, pi)
        house.node_says(pi, wrong=(NodeFault.TOO_HOT,))
        connect(page, origin, "hardware")
        expect(_menu(page, "1 needs you")).to_be_visible()
        for path in (HOSTS, "**/healthz"):
            page.route(path, lambda route: route.abort())
        expect(hardware_list(page)).to_contain_text(re.compile(r"Can't tell since .+: Central did not answer\."), timeout=SOON)
        row = _row(page, _name(KITCHEN))
        expect(row).to_have_attribute("data-severity", "unknown")
        for gone in ("Online", "Too hot"):
            expect(row).not_to_contain_text(gone)
        expect(_menu(page, "can't tell")).to_be_visible()
        expect(page.get_by_role("status", name="Central", exact=True)).not_to_contain_text("Working", timeout=SOON)

        page.evaluate("(hash) => { window.location.hash = hash; }", f"#/hardware/{pi.device_id}")
        main = page.get_by_role("main")
        expect(main).to_contain_text("Central did not answer.")
        for name in ("Node", "Player", "HDMI 1"):
            expect(_region(page, name)).to_contain_text("Can't tell")
        shown = main.inner_text()
        assert not re.search(r"Online|Too hot|Running|\bConnected", shown), shown
        expect(main.get_by_role("button", name=re.compile("^(Reboot|Restart)"))).to_have_count(0)
        # Central's own records stay: which Frame the port feeds is not the Node's to say.
        expect(_region(page, "Danger zone")).to_be_visible()


def test_a_start_that_failed_at_the_handoff_is_said_once_and_its_reason_is_evidence(page, registry):
    """The card's `os:` reasons and units' names are for Details alone."""
    reason = "os:node_handoff_unit"
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN)
        house.node_says(pi, start=StartStep(step=StartStepName.HANDOFF, failed=StartFailure(
            reason=reason, needed_bytes=None, room_bytes=None)), wrong=(NodeFault.START_FAILED,))
        connect(page, origin)
        open_node(page, _name(KITCHEN))
        main = page.get_by_role("main")
        node = _region(page, "Node")
        expect(node).to_contain_text("it stopped while taking over from the network start.")
        assert main.inner_text().count("it stopped while taking over") == 1
        assert not re.search(r"os:|node_|unit", main.inner_text())
        node.get_by_role("button", name="Details of Node", exact=True).click()
        expect(node).to_contain_text(reason)


def test_a_node_on_the_released_version_says_so_and_needs_nobody(page, registry):
    """What every Node says under this Central until it is given this release."""
    reboot_queue(registry.db)
    identity, _, _ = enroll(registry, count=1, device_id=DEVICE_ID)
    with registry.db.transaction() as conn:
        seed_device(conn, DEVICE_ID, STATED_SERIAL)
    node = StatingNode(registry.db, registry.clock, STATED_SERIAL, DEVICE_ID)
    node.silent()
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        row = _row(page, _name(STATED_SERIAL))
        expect(row).to_contain_text("Online")
        expect(row).to_have_attribute("data-severity", "ok")
        expect(_menu(page, "")).to_be_visible()
        open_node(page, _name(STATED_SERIAL))
        expect(_region(page, "Node")).to_contain_text("It runs an older release, which says nothing about itself")
        assert page.get_by_role("main").inner_text().count("older release") == 1
        node.states(str(uuid4()), wrong=())
        expect(_region(page, "Node")).to_contain_text("Healthy", timeout=SOON)


def test_both_pages_fit_a_phone_with_the_count_on_more_and_pass_axe(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN, ("kitchen", "Reception, north wall, left of the main entrance"), ("hall", "Hall"))
        _well(house, pi)
        house.node_says(pi, wrong=(NodeFault.LOW_POWER, NodeFault.PART_STOPPED))
        house.port_says(pi, port_out("HDMI-A-2"))
        page.set_viewport_size(PHONE)
        connect(page, origin, "hardware")
        expect(more_tab(page)).to_have_accessible_name("More, 1 needs you on Hardware")
        for path, landmark in (("#/hardware", hardware_list(page)), (f"#/hardware/{pi.device_id}", _region(page, "HDMI 2"))):
            visit(page, path)
            expect(landmark).to_be_visible()
            expect(page.get_by_role("main")).to_contain_text("Low power")
            assert_fits_width(page, path)
            # Each button, and each link that stands alone, is a thumb's target.
            for target in page.get_by_role("main").get_by_role("button").all():
                box = target.bounding_box()
                assert box is not None and box["height"] >= 44, f"{path}: {target.inner_text()}: {box}"
            for scheme in ("dark", "light"):
                page.emulate_media(color_scheme=scheme)
                violations = axe_violations(page, "main")
                assert not violations, json.dumps({f"{path} {scheme}": violations}, indent=2)


@pytest.mark.parametrize("width", [390, 360])
def test_the_count_on_more_covers_neither_its_icon_nor_the_next_tab(page, registry, width):
    """"9+", the widest there is, in the real shell. Mutation probe: draw it over the icon's corner -> fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        _well(house, house.pi(KITCHEN, ("kitchen", "Kitchen")))

        def many(route):
            answer = route.fetch()
            route.fulfill(response=answer, json={**answer.json(), "needs_you": {"count": 12, "severity": "alarm"}})

        page.route(HOSTS, many)
        page.set_viewport_size({"width": width, "height": 800})
        connect(page, origin, "hardware")
        tab = more_tab(page)
        expect(tab).to_have_accessible_name("More, 12 need you on Hardware", timeout=SOON)
        outer, icon, pill = (found.bounding_box() for found in (
            tab, tab.locator("svg").first, tab.locator("[data-severity]").filter(has_text="9+").first))
        assert pill["x"] >= icon["x"] + icon["width"], (icon, pill)
        assert pill["x"] + pill["width"] <= outer["x"] + outer["width"] and icon["x"] >= outer["x"], (outer, icon, pill)
        assert pill["y"] >= outer["y"] and pill["y"] + pill["height"] <= outer["y"] + outer["height"], (outer, pill)


def test_a_port_says_all_of_itself_before_the_display_in_it_and_each_details_is_named(page, registry):
    """Mutation probe: draw the Display among the port's facts -> its Details follow it, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        _well(house, pi)
        house.port_says(pi, port_state())
        connect(page, origin, "hardware")
        open_node(page, _name(KITCHEN))
        port = _region(page, "HDMI 1")
        own = port.get_by_role("button", name="Details of HDMI 1", exact=True)
        display = port.get_by_role("group", name="Display", exact=True)
        expect(display.get_by_role("button", name="Details of Display on HDMI 1", exact=True)).to_be_visible()
        assert own.bounding_box()["y"] + own.bounding_box()["height"] <= display.bounding_box()["y"]
        # What is inside never outweighs what it is in, and every part of the page has the same heading.
        size = "(node) => parseFloat(getComputedStyle(node).fontSize)"
        title = port.get_by_role("heading", name="HDMI 1", exact=True).evaluate(size)
        assert display.locator("h3, span").evaluate_all(f"(all) => Math.max(...all.map({size}))") < title
        titles = page.get_by_role("main").get_by_role("heading", level=2)
        assert set(titles.evaluate_all(f"(all) => all.map({size})")) == {title}


def test_on_a_phone_every_button_of_a_nodes_page_is_the_width_of_the_page(page, registry):
    """The Light Sensor's and the Danger zone's too, by the one rule (ui/stack.tsx `Buttons`)."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        _well(house, pi)
        page.set_viewport_size(PHONE)
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}")
        widths = {}
        for name in ("Reboot the Node", "Add the Sensor", "Disconnect every Frame…"):
            button = page.get_by_role("main").get_by_role("button", name=name, exact=True)
            expect(button).to_be_visible(timeout=SOON)
            widths[name] = button.bounding_box()["width"]
        assert len(set(widths.values())) == 1 and min(widths.values()) >= PHONE["width"] - 80, widths


def test_central_that_never_answered_says_so_once_with_one_button(page, registry):
    page.route(HOSTS, lambda route: route.abort())
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        expect(hardware_list(page)).to_contain_text("The Nodes cannot be listed. See Central.")
        expect(page.get_by_role("main").get_by_role("button", name="Try again", exact=True)).to_have_count(1)
        expect(_region(page, "Central").get_by_role("button", name="Try again", exact=True)).to_be_visible()


def test_no_node_yet_says_how_one_gets_here(page, registry):
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        expect(hardware_list(page)).to_contain_text("No Nodes yet")
        go(page, "wall")
        go(page, "hardware")
        expect(hardware_list(page).get_by_role("table")).to_have_count(0)
