"""Screenshots of Hardware and a Node's page, well and with what needs a person, wide and on a phone, and
a reboot in progress and not delivered.

Not a test (no `test_` prefix, so CI never collects it). Run it by path, against a built console and
the test database, as the browser tier runs (AGENTS.md Verify):

    PHOTO_WALL_BROWSER_TESTS=1 PHOTO_WALL_EVIDENCE_PHASE=after .venv/bin/python scripts/test_local.py -q \\
        tests/browser/capture_node_layer_evidence.py --browser chromium

PNGs go to $PHOTO_WALL_EVIDENCE_DIR, one per view, phase and colour scheme. The house is
tests/browser/home_house.py's; the flow drives the console only.
"""
import os
from pathlib import Path

import pytest
from console_tasks import (
    cause_link,
    connect,
    hardware_list,
    look_rows,
    open_frame,
    open_node,
    visit,
)
from home_house import RUN, home_server
from playwright.sync_api import expect
from support.node_statements import black_port, display_state, frame_report, port_out, port_state

from contracts.layers import DisplayWord, PlayerReason, PlayerWord

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

OUT = Path(os.environ.get("PHOTO_WALL_EVIDENCE_DIR", "docs/evidence/node-layer"))
PHASE = os.environ.get("PHOTO_WALL_EVIDENCE_PHASE", "after")
SERIAL = "10000000aaaa0001"
NAME = f"Node {SERIAL[-6:]}"
SOON = 15_000


def _shot(page, name, scheme):
    OUT.mkdir(parents=True, exist_ok=True)
    page.wait_for_timeout(600)
    page.screenshot(path=str(OUT / f"{PHASE}-{name}.{scheme}.png"), full_page=True, animations="disabled", caret="hide")


@pytest.fixture(params=["dark", "light"])
def scheme(page, request):
    page.emulate_media(color_scheme=request.param)
    return request.param


@pytest.mark.parametrize("size", ["wide", "phone"])
def test_hardware_and_a_nodes_page(page, registry, scheme, size):
    page.set_viewport_size({"width": 390, "height": 844} if size == "phone" else {"width": 1280, "height": 900})
    with home_server(registry) as (origin, house):
        house.hub()
        pi, bad = house.pi(SERIAL, ("kitchen", "Kitchen")), house.pi("10000000bbbb0002", ("hall", "Hall"), ("stairs", "Stairs"))
        for each in (pi, bad):
            house.shows(each)
            house.verdict(each)
            for output_id in ("HDMI-A-1", "HDMI-A-2"):     # a Node states both of its ports, always
                house.port_says(each, port_state(output_id) if output_id in each.frames else port_out(output_id))
                house.display_says(each, display_state(output_id, DisplayWord.ON if output_id in each.frames else DisplayWord.CANT_TELL))
        house.port_says(bad, port_out())
        house.display_says(bad, display_state(word=DisplayWord.CANT_TELL))
        house.player_says(bad, PlayerWord.NOT_RESPONDING, RUN)
        connect(page, origin, "hardware")
        expect(hardware_list(page).get_by_role("link", name=NAME, exact=True)).to_be_visible(timeout=SOON)
        _shot(page, f"hardware-{size}", scheme)
        for device, view in ((pi.device_id, "node-well"), (bad.device_id, "node-needs-you")):
            visit(page, f"#/hardware/{device}")
            expect(page.get_by_role("region", name="HDMI 1", exact=True)).to_be_visible(timeout=SOON)
            _shot(page, f"{view}-{size}", scheme)


def test_a_reboot_on_its_page(page, registry, scheme):
    page.set_viewport_size({"width": 1280, "height": 900})
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        house.port_says(pi, port_state())
        house.display_says(pi, display_state())
        house.port_says(pi, port_out("HDMI-A-2"))
        connect(page, origin)
        open_node(page, NAME)
        page.get_by_role("button", name="Reboot the Node", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Reboot {NAME}?", exact=True)
        page.wait_for_timeout(1000)
        _shot(page, "reboot-dialog", scheme)
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
        expect(dialog).to_have_count(0, timeout=SOON)
        page.wait_for_timeout(2500)
        _shot(page, "reboot-asked", scheme)
        house.run_reboot(pi, delivered=False)
        expect(page.get_by_role("main").get_by_role("alert")).to_contain_text("Not rebooted", timeout=SOON)
        page.wait_for_timeout(5500)
        _shot(page, "reboot-not-delivered", scheme)


@pytest.mark.parametrize("size", ["wide", "phone"])
def test_home_a_frames_page_and_where_find_the_cause_lands(page, registry, scheme, size):
    """Two troubled Frames: Home, the Frame's header, and the port its link lands on."""
    page.set_viewport_size({"width": 390, "height": 844} if size == "phone" else {"width": 1280, "height": 900})
    with home_server(registry) as (origin, house):
        house.hub()
        pi, away = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall")), house.pi("10000000bbbb0002", ("stairs", "Stairs"))
        house.shows(pi)
        house.shows(away)
        house.reports(pi, frame_report("kitchen", showing=False, not_drawn=PlayerReason.PHOTO_CANNOT_BE_DRAWN),
                      frame_report("hall", "HDMI-A-2"))
        house.port_says(pi, black_port())
        house.display_says(pi, display_state())
        house.unreached(away)
        connect(page, origin, "home")
        expect(look_rows(page)).to_have_count(2, timeout=SOON)
        _shot(page, f"home-{size}", scheme)
        open_frame(page, "kitchen", "overview")
        _shot(page, f"frame-{size}", scheme)
        cause_link(page.get_by_role("main"), "Kitchen").click()
        expect(page.get_by_role("heading", name="HDMI 1", exact=True)).to_be_focused(timeout=SOON)
        _shot(page, f"cause-{size}", scheme)
