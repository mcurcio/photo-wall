"""A Node's own health where a Frame is the subject (decision 0038): Home's card for a Pi's own fault and
the Frame page's line, both in the words the Node states and at the severity Central gives them. One card
for a Node that feeds a Frame and none for a spare; Central's own Frame problems come first, and a Pi one of
them names is not said twice; a failed read claims nothing, well or ill.

Central's read is the real one (`home_house`): the Node states its faults on its line, and Central reads the
line. Only a read that fails, and a Node gone quiet that no Frame problem names, are put in the answer by the
test. Hardware and a Node's page say the same words: tests/browser/test_hardware_browser.py and
test_node_page_browser.py. The words and severities one by one: tests/test_console_node_health.py.

Mutation probes: a card for a spare Node; a card from a failed read; a severity worked out from the word.
"""

import json
import os
import re

import pytest
from console_tasks import connect, home_problems, open_frame
from home_house import home_server
from playwright.sync_api import expect

from contracts.layers import NodeFault

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

HOSTS = "**/v1/operator/node/hosts"
KITCHEN = "10000000aaaa0001"
SPARE = "10000000bbbb0002"
HALL = "10000000cccc0003"
BOOT = "11111111-1111-4111-8111-111111111111"
STOPPED = "It has stopped reporting its own health."
# The words Home never says outside Details (decision 0036, Copy; design language §7).
INTERNAL = re.compile(r"\b(Player|Host Management)\b")


def _home(page):
    return page.get_by_role("main")


def _faults(page):
    """Home's cards for a Pi's own faults (domain/home-reports.ts `piFaultView`), among its problems."""
    return home_problems(page).get_by_role("group").filter(has_text=re.compile(r"Pi \S+: (Pi fault|No Pi report)\."))


def _open(page, origin, where="home"):
    """The console signed in at `where`, with the fleet host read answered."""
    with page.expect_response(HOSTS):
        connect(page, origin, where)
    expect(_home(page).get_by_role("heading", level=1)).to_be_visible()


def _patched(page, device_id, node, needs_you):
    """Central's real answer, but for one Node's own layer and who it needs."""
    def answer(route):
        response = route.fetch()
        body = response.json()
        for row in body["devices"]:
            if row["device_id"] == device_id:
                row["layers"]["node"].update(node)
                row["needs_you"] = needs_you
        route.fulfill(response=response, json=body)
    page.route(HOSTS, answer)


def test_a_node_that_states_too_hot_is_one_card_and_a_spare_is_none(page, registry):
    """Acceptance 8, over Central's real read. Mutation probe: a card for a spare Node."""
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen, spare = house.pi(KITCHEN, ("kitchen", "Kitchen")), house.pi(SPARE)
        house.shows(kitchen)
        for pi in (kitchen, spare):
            house.node_says(pi, BOOT, wrong=(NodeFault.TOO_HOT,))
        _open(page, origin)
        card = _faults(page)
        expect(card).to_have_count(1)
        expect(home_problems(page).get_by_role("group")).to_have_count(1)
        expect(card).to_contain_text("Pi aa0001: Pi fault.")
        expect(card.locator("[data-severity]")).to_have_attribute("data-severity", "alarm")
        expect(card.get_by_role("paragraph")).to_have_text("It reports: too hot. It feeds Kitchen.")
        assert not INTERNAL.search(_home(page).inner_text())
        # Its one fix, the Pi's own page; and the Node by its name under Details.
        expect(card.get_by_role("link")).to_have_text(["Open the Pi"])
        expect(card.get_by_role("link")).to_have_attribute("href", f"#/hardware/{kitchen.device_id}")
        card.get_by_role("button", name="Details", exact=True).click()
        expect(card).to_contain_text("Node aa0001: Too hot")


def test_each_fault_has_the_severity_central_gives_it(page, registry):
    """Mutation probe: a severity worked out from the word -> the second card is an alarm, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        house.shows(kitchen)
        _patched(page, kitchen.device_id, {"wrong": ["too_hot", "low_power"]},
                 [{"layer": "node", "word": "too_hot", "severity": "notice"},
                  {"layer": "node", "word": "low_power", "severity": "alarm"}])
        _open(page, origin)
        expect(_faults(page)).to_have_count(2)
        for words, severity in (("too hot", "notice"), ("low power", "alarm")):
            expect(_faults(page).filter(has_text=words).locator("[data-severity]")).to_have_attribute(
                "data-severity", severity)


def test_an_offline_pi_is_not_said_twice_and_frames_come_first(page, registry):
    """Acceptance 8: Central's own problem names the offline Pi, so its Node's Offline adds no card; another
    Pi's own fault stands after it."""
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen, hall = house.pi(KITCHEN, ("kitchen", "Kitchen")), house.pi(HALL, ("hall", "Hall"))
        for pi in (kitchen, hall):
            house.shows(pi)
        house.node_says(hall, BOOT, wrong=(NodeFault.TOO_HOT,))
        house.silent(kitchen)
        house.unreached(kitchen)
        registry.clock.advance(240)
        _open(page, origin)
        cards = home_problems(page).get_by_role("group")
        expect(cards).to_have_count(2)
        expect(cards.first).to_contain_text("Kitchen")
        expect(_faults(page)).to_have_count(1)
        expect(cards.last).to_contain_text("It reports: too hot. It feeds Hall.")
        expect(_home(page)).not_to_contain_text(STOPPED)


def test_a_pi_gone_quiet_that_no_frame_problem_names_is_a_card(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        house.shows(kitchen)
        _patched(page, kitchen.device_id, {"reach": "offline"}, [{"layer": "node", "word": "offline", "severity": "alarm"}])
        _open(page, origin)
        expect(_faults(page)).to_have_count(1)
        expect(_faults(page).get_by_role("paragraph")).to_have_text(f"{STOPPED} It feeds Kitchen.")


def test_a_failed_read_claims_no_health_and_no_fault(page, registry):
    """Mutation probe: a card from a failed read -> the Node read too hot before keeps its card, fails."""
    failing = []

    def answer(route):
        if failing:
            route.fulfill(status=500, content_type="application/json", body=json.dumps({"detail": "boom"}))
        else:
            route.continue_()

    with home_server(registry) as (origin, house):
        house.hub()
        kitchen = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        house.shows(kitchen)
        house.node_says(kitchen, BOOT, wrong=(NodeFault.TOO_HOT,))
        page.route(HOSTS, answer)
        _open(page, origin)
        expect(_faults(page)).to_have_count(1)
        failing.append(True)
        expect(_faults(page)).to_have_count(0, timeout=40_000)  # at the next read, which fails
        now = open_frame(page, "kitchen", "overview").get_by_role("region", name="Now", exact=True)
        expect(now.get_by_role("link", name="Can't tell how its Pi is", exact=True)).to_have_attribute(
            "data-severity", "unknown")
        now.get_by_role("button", name="Details", exact=True).click()
        expect(now.get_by_role("link", name=re.compile(r"· host health not read$"))).to_have_attribute(
            "data-severity", "unknown")


def test_the_overview_says_the_worst_word_of_its_node_and_links_to_its_page(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen = house.pi(KITCHEN, ("kitchen", "Kitchen"))
        house.shows(kitchen)
        house.node_says(kitchen, BOOT, wrong=(NodeFault.TOO_HOT, NodeFault.LOW_POWER))
        connect(page, origin)
        now = open_frame(page, "kitchen", "overview").get_by_role("region", name="Now", exact=True)
        expect(now.get_by_role("link", name="Its Pi has a problem", exact=True)).to_have_attribute(
            "href", f"#/hardware/{kitchen.device_id}")
        now.get_by_role("button", name="Details", exact=True).click()
        expect(now.get_by_role("link", name="Pi aa0001 · too hot", exact=True)).to_have_attribute(
            "data-severity", "alarm")
        house.node_says(kitchen, BOOT)
        page.reload()
        now.get_by_role("button", name="Details", exact=True).click()
        chip = now.get_by_role("link", name="Pi aa0001 · healthy", exact=True)
        expect(chip).to_have_attribute("data-severity", "ok")
        chip.click()
        expect(page.get_by_role("heading", level=1, name="Node aa0001", exact=True)).to_be_visible()
