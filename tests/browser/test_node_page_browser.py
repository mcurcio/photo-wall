"""A Node's one page (decision 0038): everything done to one Node, offered there once, in the owner's
words, under one name, accessible and never scrolling sideways on a phone.

Against Central's real routes and worker handlers, with the house of Home's tests (home_house.py):
a recording broker for Restart Player, the real reboot handler for Reboot the Node, the real Registry for
Disconnect every Frame and Retire. Every assertion is behavioural (role, text, focus, geometry).
"""

import json
import os
import re

import pytest
from console_tasks import axe_violations, connect, open_node, visit
from home_house import home_server
from photo_seed import connected, library_of, saved_source
from playwright.sync_api import expect
from support.devices import node_of
from test_fleet_attempts import DEVICE_ID
from test_player_page_browser import Box
from test_registry import enroll

from central.photo_library.model import SourceQuery
from contracts.layers import PlayerRestartStep

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SOON = 15_000                       # ms: the page reads every 5 s, a request's progress every 2 s
SERIAL = "10000000aaaa0001"
NAME = "Kitchen Node"               # by the Frame it feeds (central/fleet/node_names.py)
UNFED = f"Node {SERIAL[-6:]}"       # feeding none, by its serial
PHONE = {"width": 390, "height": 844}

# Design language §7's bare words: none may be read outside Details, nor in a dialog. On these pages
# the hardware is the Node and what runs on it the Player (decision 0038), so "Pi" is one too: only
# the kind a Node states ("Raspberry Pi 5") holds it.
BARE = re.compile(
    r"\b(Node API|NATS|bus|hub|lease|epoch|effect gate|boot offer|qualification|Host Management|"
    r"App Lifecycle|Display Host|Actuator|Activation|AssetSource|Panel|Binding|Installation|"
    r"calibration|draft|on screen|Refresh|Submit|photo app|Pis|(?<!Raspberry )Pi)\b", re.IGNORECASE)
# What a Node states in its own tokens, and units' names: evidence, for Details alone.
TOKENS = re.compile(r"\bos:|\bnode_|\bunit\b|\.service\b")


def _main(page):
    return page.get_by_role("main")


def _node(page):
    return page.get_by_role("region", name="Node", exact=True)


def _port(page, name):
    return page.get_by_role("region", name=name, exact=True)


def _danger(page):
    return page.get_by_role("region", name="Danger zone", exact=True)


def _bare_words(text):
    return sorted({match.group(0) for match in BARE.finditer(text)})


def _assert_page_words(page):
    """innerText leaves out a closed Details' body and every hidden element."""
    text = _main(page).inner_text()
    assert _bare_words(text) == [] and TOKENS.findall(text) == [], text


def _assert_dialog_clean(page, dialog):
    """A dialog open on the Node's page: none of the bare words, and no axe violation."""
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
    """The reboot dialog, opened from the Node's section: the request is frozen from its node read at
    the press, so a press before that read landed says so and is pressed again."""
    _node(page).get_by_role("button", name="Reboot the Node", exact=True).click()
    dialog = page.get_by_role("dialog", name=f"Reboot {NAME}?", exact=True)
    _assert_dialog_clean(page, dialog)
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Node's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def test_every_action_on_the_nodes_page_is_offered_once_under_one_name(page, registry):
    """Criteria 3, 12, 13, 14: one journey covers Restart Player, Reboot's confirm, Save sensor
    and Remove sensor, Disconnect every Frame, then Retire's confirm; one name throughout; no binding
    control outside the Danger zone; none of the bare words. Mutation probe: hide the Danger zone for
    a Pi feeding no Frame -> Retire is not found, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))            # HDMI 2 is free
        house.host_starts(pi)
        house.shows(pi)
        house.host_facts(pi, "192.0.2.7")
        connect(page, origin)
        pi_page = open_node(page, NAME)

        # One name: the page's heading is the Pi's (an h1).
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        # The page the Node serves itself (decision 0055), at the address it states.
        expect(_node(page).get_by_role("link", name="See the page this Node serves itself", exact=True)
               ).to_have_attribute("href", "http://192.0.2.7/")
        # No binding control on a port: a fed port links to its Frame, a free one to the Wall.
        expect(_main(page).get_by_role("button", name=re.compile(r"^(Connect|Disconnect from)"))).to_have_count(0)
        expect(_port(page, "HDMI 1").get_by_role(
            "link", name="Frame Kitchen", exact=True)).to_have_attribute("href", "#/wall/frames/kitchen/overview")
        free = _port(page, "HDMI 2")
        expect(free.get_by_role("link", name="Connect it from a Frame's Hardware tab", exact=True)
               ).to_have_attribute("href", "#/wall")
        _assert_page_words(page)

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

        # Reboot the Node: its dialog and its progress name the Node as the page does.
        expect(_node(page).get_by_role("button", name="Reboot the Node", exact=True)).to_be_enabled()
        _confirm_reboot(page)
        expect(_main(page).get_by_role("list", name=f"Rebooting {NAME}", exact=True)).to_be_visible(timeout=SOON)

        # Save the Pi's light sensor, then remove it.
        light = page.get_by_role("region", name="Light Sensor", exact=True)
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
        expect(_danger(page).get_by_role("button", name="Retire Node…", exact=True)).to_have_count(0)
        expect(_danger(page)).to_contain_text("Retire is offered once this Node feeds no Frame.")
        _danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Disconnect every Frame from {NAME}?", exact=True)
        _assert_dialog_clean(page, dialog)
        expect(dialog.get_by_role("list", name="Frames to disconnect").get_by_role("listitem")
               ).to_have_text(["Kitchen on HDMI 1 · Scenes on it now: daily-aa0001"])
        dialog.get_by_role("button", name="Disconnect 1 Frame", exact=True).click()
        # Ended, the dialog is its outcome: titled by what was done, the warnings gone, Close focused.
        dialog = page.get_by_role("dialog", name=f"Disconnected 1 of 1 Frame from {NAME}", exact=True)
        expect(dialog.get_by_role("status")).to_have_text(re.compile(r": disconnected$"), timeout=SOON)
        expect(dialog.get_by_role("list", name="Result for each Frame").get_by_role("listitem")
               ).to_have_text(["Kitchen: disconnected"])
        expect(dialog.get_by_role("list", name="Frames to disconnect")).to_have_count(0)
        expect(dialog.get_by_role("button", name="Close", exact=True)).to_be_focused()
        dialog.get_by_role("button", name="Close", exact=True).click()
        retire = _danger(page).get_by_role("button", name="Retire Node…", exact=True)
        expect(retire).to_be_focused()

        # Retire, typed and confirmed: the page says so and focus is on its heading.
        retire.click()
        dialog = page.get_by_role("dialog", name=f"Retire {UNFED}?", exact=True)
        _assert_dialog_clean(page, dialog)
        confirm = dialog.get_by_role("button", name=f"Retire {UNFED}", exact=True)
        expect(confirm).to_be_disabled()
        dialog.get_by_label(f"Type {UNFED} to confirm", exact=True).fill(UNFED.upper())
        confirm.click()
        expect(page.get_by_role("heading", level=1, name=UNFED, exact=True)).to_be_focused()
        expect(pi_page).to_contain_text(f"{UNFED} is retired.")
        expect(pi_page).to_contain_text("Not read: this Node is retired")
        assert registry.inventory().players[0].retired_at is not None
        _assert_page_words(page)


def test_a_node_is_given_its_everyday_photos_and_loses_them_again(page, registry):
    """Decision 0063: a Photo source is picked on the Node's page, saved at once, with how long each photo
    shows; the page says how the Node gets on, and None takes it away. Mutation probe: send the source's name
    for its ref -> Central refuses it, "Saved" never shows, fails."""
    library = library_of(registry)
    source_ref = saved_source(registry, library, "Family", SourceQuery(connection_ref=connected(library)))

    def kept():
        with registry.db.transaction() as conn:
            return [(row["device_id"], row["source_ref"], row["seconds"], row["changed_by"] is not None)
                    for row in conn.execute("SELECT * FROM own_shows").fetchall()]

    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.host_starts(pi)
        house.shows(pi)
        page.set_viewport_size(PHONE)
        connect(page, origin)
        open_node(page, NAME)
        own = page.get_by_role("region", name="Everyday photos", exact=True)
        source = own.get_by_label("Photo source", exact=True)
        expect(source).to_have_value("", timeout=SOON)
        expect(own.get_by_label("Each photo shows for", exact=True)).to_have_count(0)
        source.select_option(label="Family")
        expect(own).to_contain_text("Saved", timeout=SOON)
        expect(own).to_contain_text("Not reported. An older version cannot do this")
        length = own.get_by_label("Each photo shows for", exact=True)
        expect(length).to_have_value("60")
        length.select_option(label="5 min")
        expect(own).to_contain_text("Saved", timeout=SOON)
        page.reload()
        expect(length).to_have_value("300", timeout=SOON)
        [(_, ref, seconds, named)] = kept()
        assert (ref, seconds, named) == (source_ref, 300, True)
        _assert_fits(page, "the Node's page with its everyday photos")
        _assert_page_words(page)
        violations = axe_violations(page, "main")
        assert not violations, json.dumps(violations, indent=2)
        source.select_option(label="None")
        expect(length).to_have_count(0, timeout=SOON)
        expect(own).to_contain_text("Saved", timeout=SOON)
        assert kept() == []


def test_the_nodes_page_passes_axe_for_each_standing(page, registry):
    """Criterion 15: axe on `#/hardware/<id>` for a Pi feeding a Frame, one feeding none, one seen at
    boot only and a retired one."""
    box = Box(registry, enrolled=False)                          # seen at boot, not enrolled
    box.host_sample()
    _, _, spare_request = enroll(registry, count=2)             # no serial: Central has nothing of it
    gone, _, gone_request = enroll(registry, count=1)
    registry.retire(node_of(registry, gone["player_id"]), by="console")
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        connect(page, origin)
        for device_id, heading in ((pi.device_id, NAME), (spare_request.device_id, f"Node {spare_request.device_id}"),
                                   (DEVICE_ID, None), (gone_request.device_id, f"Node {gone_request.device_id}")):
            visit(page, f"#/hardware/{device_id}")
            expect(page.get_by_role("heading", level=1, name=heading or re.compile(r"^Node "))).to_be_visible()
            expect(_main(page)).not_to_contain_text("Loading")
            violations = axe_violations(page, "main")
            assert not violations, json.dumps({device_id: violations}, indent=2)


def test_a_node_with_ports_and_no_player_is_shown(page, registry):
    """Decision 0038: the HDMI ports are the Node's, so its page lists them with no Player enrolled. Mutation probe: the page reads its ports
    through its Player -> no port is listed, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL)
        house.host_starts(pi)
        with registry.db.transaction() as conn:
            conn.execute("DELETE FROM player_show_state WHERE player_id=%s", (pi.player["player_id"],))
            conn.execute("DELETE FROM players WHERE id=%s", (pi.player["player_id"],))
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}")
        expect(page.get_by_role("heading", level=1, name=UNFED, exact=True)).to_be_visible()
        port = _port(page, "HDMI 1")
        expect(port).to_contain_text("No Frame is placed here.")


def test_nothing_scrolls_sideways_at_390_px_and_each_dialog_keeps_its_buttons_in_view(page, registry):
    """Criterion 9: at 390 x 844 the Node's page, with every Details open, never scrolls sideways, and with
    each of its dialogs open the confirm and Cancel are inside the viewport. Mutation probe: give
    PortLayer's actions a row that never wraps -> the page scrolls sideways, fails."""
    long_name = "Reception, north wall, left of the main entrance, tall"
    name = f"{long_name} Node"
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("reception", long_name))
        house.host_starts(pi)
        house.shows(pi)
        page.set_viewport_size(PHONE)
        connect(page, origin)
        pi_page = open_node(page, name)
        _assert_fits(page, "the Node's page")
        for details in pi_page.get_by_role("button", name=re.compile(r"^Details( of |$)")).all():
            details.click()
        _assert_fits(page, "the Node's page with every Details open")

        for opener, title, confirm in (
                (_node(page).get_by_role("button", name="Reboot the Node", exact=True), f"Reboot {name}?",
                 "Reboot the Node"),
                (_danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True),
                 f"Disconnect every Frame from {name}?", "Disconnect 1 Frame")):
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
        retire = _danger(page).get_by_role("button", name="Retire Node…", exact=True)
        expect(retire).to_be_visible(timeout=SOON)
        retire.click()
        dialog = page.get_by_role("dialog", name=f"Retire {UNFED}?", exact=True)
        expect(dialog).to_be_visible()
        _assert_in_view(page, dialog.get_by_role("button", name=f"Retire {UNFED}", exact=True), "Retire confirm")
        _assert_in_view(page, dialog.get_by_role("button", name="Cancel", exact=True), "Retire Cancel")
