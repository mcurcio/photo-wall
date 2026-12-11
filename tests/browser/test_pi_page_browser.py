"""The one Pi page (one-pi-page S3): everything done to one Pi, offered there once, in the owner's
words, under one name, accessible and never scrolling sideways on a phone.

Against Central's real routes and worker handlers, with the house of Home's tests (home_house.py):
a recording broker for Restart Player, the real reboot handler for Reboot the Pi, the real Registry for
Disconnect every Frame and Retire. Every assertion is behavioural (role, text, focus, geometry).
"""

import json
import os
import re

import pytest
from console_tasks import axe_violations, connect, open_pi, visit
from home_house import home_server
from playwright.sync_api import expect
from support.devices import node_of
from test_fleet_attempts import DEVICE_ID
from test_player_page_browser import Box
from test_registry import enroll

from contracts.layers import PlayerRestartStep

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SOON = 15_000                       # ms: the page reads every 5 s, a request's progress every 2 s
SERIAL = "10000000aaaa0001"
NAME = f"Pi {SERIAL[-6:]}"          # players.js `playerName`
PHONE = {"width": 390, "height": 844}

# Design language §7's bare words: none may be read outside Details and the Health and Light
# regions, nor in a dialog (one-pi-page S3 criterion 14).
BARE = re.compile(
    r"\b(Node API|NATS|bus|hub|lease|epoch|effect gate|boot offer|qualification|Host Management|"
    r"App Lifecycle|Display Host|Actuator|Activation|AssetSource|Panel|Binding|Installation|"
    r"calibration|draft|on screen|Refresh|Submit)\b", re.IGNORECASE)

# The page's visible words outside the Health and Light regions and the header's host verdict
# (hostVerdict: Health's own words, the spec's finding in §1.5): innerText leaves out a closed
# Details' body and every hidden element.
_PAGE_WORDS = """() => {
  const main = document.querySelector("main");
  const header = main.querySelector("header");
  const verdict = header?.querySelector(":scope > h1 + span");
  const head = (header?.innerText ?? "").replace(verdict?.innerText ?? "", "");
  const sections = [...main.querySelectorAll("section[aria-label]")]
    .filter((section) => !["Health", "Light"].includes(section.getAttribute("aria-label")))
    .filter((section) => section.parentElement.closest("section[aria-label]") === null);
  return [head, ...sections.map((section) => section.innerText)].join("\\n");
}"""


def _main(page):
    return page.get_by_role("main")


def _actions(page, name=NAME):
    return page.get_by_role("group", name=f"Actions for {name}", exact=True)


def _ports(page):
    return page.get_by_role("region", name="HDMI ports", exact=True)


def _danger(page):
    return page.get_by_role("region", name="Danger zone", exact=True)


def _bare_words(text):
    return sorted({match.group(0) for match in BARE.finditer(text)})


def _assert_page_words(page):
    found = _bare_words(page.evaluate(_PAGE_WORDS))
    assert found == [], f"bare words on the Pi page: {found}"


def _assert_dialog_clean(page, dialog):
    """A dialog open on the Pi page: none of the bare words, and no axe violation."""
    expect(dialog).to_be_visible()
    found = _bare_words(dialog.inner_text())
    assert found == [], f"bare words in the dialog: {found}"
    violations = axe_violations(page, "[role=dialog]")
    assert not violations, json.dumps(violations, indent=2)


def _assert_in_view(page, locator, where):
    box = locator.bounding_box()
    viewport = page.viewport_size
    assert box is not None, f"{where}: not laid out"
    assert box["x"] >= 0 and box["y"] >= 0, f"{where}: {box}"
    assert box["x"] + box["width"] <= viewport["width"] + 0.5, f"{where}: {box}"
    assert box["y"] + box["height"] <= viewport["height"] + 0.5, f"{where}: {box}"


def _assert_fits(page, where):
    assert page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"), (
        f"{where}: the page scrolls sideways at {page.viewport_size['width']} px")


def _confirm_reboot(page):
    """Home's reboot dialog, opened from the header: the request is frozen from the Pi's node read at
    the press, so a press before that read landed says so and is pressed again."""
    _actions(page).get_by_role("button", name="Reboot the Pi", exact=True).click()
    dialog = page.get_by_role("dialog", name=f"Reboot {NAME}?", exact=True)
    _assert_dialog_clean(page, dialog)
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Pi's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def test_every_action_on_the_pi_page_is_offered_once_under_one_name(page, registry):
    """Criteria 3, 12, 13, 14: one journey covers Identify, Restart Player, Reboot's confirm, Save sensor
    and Remove sensor, Disconnect every Frame, then Retire's confirm; one name throughout; no binding
    control outside the Danger zone; none of the bare words. Mutation probe: hide the Danger zone for
    a Pi feeding no Frame -> Retire is not found, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))            # HDMI 2 is free
        house.host_starts(pi)
        house.shows(pi)
        identify = []
        page.route("**/v1/operator/node/devices/*/outputs/*/identify", lambda route: (
            identify.append(route.request.url),
            route.fulfill(status=202, content_type="application/json", body=json.dumps({
                "request_id": "synthetic-request", "output_id": "HDMI-A-2",
                "expires_at": registry.clock.utc() + 15})))[-1])
        connect(page, origin)
        pi_page = open_pi(page, NAME)

        # One name: the page's heading is the Pi's (an h1).
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        # No binding control on a port: a fed port links to its Frame, a free one to the Wall.
        expect(_ports(page).get_by_role("button", name=re.compile(r"connect", re.IGNORECASE))).to_have_count(0)
        expect(_main(page).get_by_role("button", name=re.compile(r"^(Connect|Disconnect from)"))).to_have_count(0)
        expect(_ports(page).get_by_role("group", name="HDMI 1", exact=True).get_by_role(
            "link", name="Kitchen", exact=True)).to_have_attribute("href", "#/wall/frames/kitchen/overview")
        free = _ports(page).get_by_role("group", name="HDMI 2", exact=True)
        expect(free.get_by_role("link", name="Connect it from a Frame's Hardware tab", exact=True)
               ).to_have_attribute("href", "#/wall")
        _assert_page_words(page)

        # Identify, from the free port.
        free.get_by_role("button", name="Identify HDMI 2", exact=True).click()
        expect(free.get_by_role("status")).to_have_text(
            "Identify requested for HDMI 2. Check the Display; this request expires in 15 seconds.")
        assert len(identify) == 1 and identify[0].endswith("/outputs/HDMI-A-2/identify")

        # Restart Player, run to its end and put away.
        with page.expect_response(lambda r: r.url.endswith("/player-restarts") and r.request.method == "POST"):
            _main(page).get_by_role("button", name="Restart Player", exact=True).click()
        restarting = f"Restarting the Player on {NAME}"
        expect(_main(page).get_by_role("list", name=restarting, exact=True)).to_be_visible(timeout=SOON)
        request_id = house.run_restart(pi)
        house.restart_reaches(pi, request_id, PlayerRestartStep.STOPPED)
        house.restart_done(pi, request_id)
        house.verdict(pi)
        house.shows(pi)
        progress = _main(page).get_by_role("group", name=restarting, exact=True)
        expect(progress.get_by_role("status")).to_have_text("Finished.", timeout=SOON)
        progress.get_by_role("button", name="Close", exact=True).click()

        # Reboot the Pi: its dialog and its progress name the Pi as the page does, and so does Home.
        expect(_actions(page).get_by_role("button", name="Reboot the Pi", exact=True)).to_be_enabled()
        _confirm_reboot(page)
        expect(_main(page).get_by_role("list", name=f"Rebooting {NAME}", exact=True)).to_be_visible(timeout=SOON)
        visit(page, "#/home")
        expect(_main(page).get_by_role("list", name=f"Rebooting {NAME}", exact=True)).to_be_visible(timeout=SOON)
        pi_page = open_pi(page, NAME)

        # Save the Pi's light sensor, then remove it.
        light = page.get_by_role("region", name="Light", exact=True)
        light.get_by_label("Sensor name", exact=True).fill("Kitchen window")
        light.get_by_role("button", name="Add the Sensor", exact=True).click()
        expect(light).to_contain_text("Saved Kitchen window.", timeout=SOON)
        light.get_by_role("button", name="Remove the Sensor", exact=True).click()
        removing = page.get_by_role("dialog", name="Remove Kitchen window?", exact=True)
        _assert_dialog_clean(page, removing)
        removing.get_by_role("button", name="Confirm remove", exact=True).click()
        expect(light).to_contain_text("Removed Kitchen window.", timeout=SOON)

        # Disconnect every Frame: the Danger zone's only way while the Pi feeds one; at Close focus is
        # on Retire, now offered.
        expect(_danger(page).get_by_role("button", name="Retire Pi…", exact=True)).to_have_count(0)
        expect(_danger(page)).to_contain_text("Retire is offered once this Pi feeds no Frame.")
        _danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Disconnect every Frame from {NAME}?", exact=True)
        _assert_dialog_clean(page, dialog)
        expect(dialog.get_by_role("list", name="Frames to disconnect").get_by_role("listitem")
               ).to_have_text(["Kitchen on HDMI 1 · Scenes on it now: daily-aa0001"])
        dialog.get_by_role("button", name="Disconnect 1 Frame", exact=True).click()
        # Ended, the dialog is its outcome: titled by what was done, the warnings gone, Close focused.
        dialog = page.get_by_role("dialog", name=f"Disconnected 1 of 1 Frame from {NAME}", exact=True)
        expect(dialog.get_by_role("status")).to_have_text("1 of 1 disconnected", timeout=SOON)
        expect(dialog.get_by_role("list", name="Result for each Frame").get_by_role("listitem")
               ).to_have_text(["Kitchen: disconnected"])
        expect(dialog.get_by_role("list", name="Frames to disconnect")).to_have_count(0)
        expect(dialog.get_by_role("button", name="Close", exact=True)).to_be_focused()
        dialog.get_by_role("button", name="Close", exact=True).click()
        retire = _danger(page).get_by_role("button", name="Retire Pi…", exact=True)
        expect(retire).to_be_focused()

        # Retire, typed and confirmed: the page says so and focus is on its heading.
        retire.click()
        dialog = page.get_by_role("dialog", name=f"Retire {NAME}?", exact=True)
        _assert_dialog_clean(page, dialog)
        confirm = dialog.get_by_role("button", name=f"Retire {NAME}", exact=True)
        expect(confirm).to_be_disabled()
        dialog.get_by_label(f"Type {SERIAL[-6:]} to confirm", exact=True).fill(SERIAL[-6:])
        confirm.click()
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_focused()
        expect(pi_page).to_contain_text(f"{NAME} is retired.")
        expect(pi_page).to_contain_text("Standing: Retired")
        assert registry.inventory().players[0].retired_at is not None
        _assert_page_words(page)


def test_the_pi_page_passes_axe_for_each_standing_and_names_each_identify_apart(page, registry):
    """Criterion 15: axe on `#/hardware/<id>` for a Pi feeding a Frame, one feeding none, one seen at
    boot only and a retired one; the two ports' Identify buttons have distinct names. Mutation probe:
    drop the port's group label from PortRow -> the names collide, fails."""
    box = Box(registry, enrolled=False)                          # seen at boot, not enrolled
    box.host_sample()
    _, _, spare_request = enroll(registry, count=2)
    gone, _, gone_request = enroll(registry, count=1)
    registry.retire(node_of(registry, gone["player_id"]), by="console")
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        connect(page, origin)
        for device_id, heading in ((pi.device_id, NAME), (spare_request.device_id, f"Pi {spare_request.device_id}"),
                                   (DEVICE_ID, None), (gone_request.device_id, f"Pi {gone_request.device_id}")):
            visit(page, f"#/hardware/{device_id}")
            expect(page.get_by_role("heading", level=1, name=heading or re.compile(r"^Pi "))).to_be_visible()
            expect(_main(page)).not_to_contain_text("Loading")
            violations = axe_violations(page, "main")
            assert not violations, json.dumps({device_id: violations}, indent=2)
            if device_id == spare_request.device_id:
                names = [_ports(page).get_by_role("group", name=port, exact=True).get_by_role("button").first
                         .get_attribute("aria-label") for port in ("HDMI 1", "HDMI 2")]
                assert names == ["Identify HDMI 1", "Identify HDMI 2"], names


def test_a_node_with_ports_and_no_player_is_shown_and_identify_is_refused_in_words(page, registry):
    """Decision 0038, step 4: the HDMI ports are the Node's, so its page lists them with no Player
    enrolled; Identify needs the Player, and Central's refusal is worded. Mutation probe: the page
    reads its ports through its Player -> no port is listed, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL)
        house.host_starts(pi)
        with registry.db.transaction() as conn:
            conn.execute("DELETE FROM player_show_state WHERE player_id=%s", (pi.player["player_id"],))
            conn.execute("DELETE FROM players WHERE id=%s", (pi.player["player_id"],))
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}")
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        port = _ports(page).get_by_role("group", name="HDMI 1", exact=True)
        port.get_by_role("button", name="Identify HDMI 1", exact=True).click()
        expect(port.get_by_role("alert")).to_have_text("This Pi's photo app does not offer Identify yet.")


def test_nothing_scrolls_sideways_at_390_px_and_each_dialog_keeps_its_buttons_in_view(page, registry):
    """Criterion 9: at 390 x 844 the Pi page, with every Details open, never scrolls sideways, and with
    each of its dialogs open the confirm and Cancel are inside the viewport. Mutation probe: give
    PortRow's actions a row that never wraps -> the page scrolls sideways, fails."""
    long_name = "Reception, north wall, left of the main entrance, tall"
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("reception", long_name))
        house.host_starts(pi)
        house.shows(pi)
        page.set_viewport_size(PHONE)
        connect(page, origin)
        pi_page = open_pi(page, NAME)
        _assert_fits(page, "Pi page")
        for details in pi_page.get_by_role("button", name="Details", exact=True).all():
            details.click()
        _assert_fits(page, "Pi page with every Details open")

        for opener, title, confirm in (
                (_actions(page).get_by_role("button", name="Reboot the Pi", exact=True), f"Reboot {NAME}?",
                 "Reboot the Pi"),
                (_danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True),
                 f"Disconnect every Frame from {NAME}?", "Disconnect 1 Frame")):
            opener.click()
            dialog = page.get_by_role("dialog", name=title, exact=True)
            expect(dialog).to_be_visible()
            _assert_in_view(page, dialog.get_by_role("button", name=confirm, exact=True), f"{title} confirm")
            cancel = dialog.get_by_role("button", name="Cancel", exact=True)
            _assert_in_view(page, cancel, f"{title} Cancel")
            cancel.click()
            expect(dialog).to_have_count(0)

        # Retire is offered once the Pi feeds no Frame.
        registry.unbind("reception", expected_generation=1, by="console")
        retire = _danger(page).get_by_role("button", name="Retire Pi…", exact=True)
        expect(retire).to_be_visible(timeout=SOON)
        retire.click()
        dialog = page.get_by_role("dialog", name=f"Retire {NAME}?", exact=True)
        expect(dialog).to_be_visible()
        _assert_in_view(page, dialog.get_by_role("button", name=f"Retire {NAME}", exact=True), "Retire confirm")
        _assert_in_view(page, dialog.get_by_role("button", name="Cancel", exact=True), "Retire Cancel")
