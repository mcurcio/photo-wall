"""Screenshots of a Pi's page: its Node and Player sections, a reboot in progress, and one not delivered.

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
from console_tasks import connect, open_pi
from home_house import home_server
from playwright.sync_api import expect

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

OUT = Path(os.environ.get("PHOTO_WALL_EVIDENCE_DIR", "docs/evidence/node-layer"))
PHASE = os.environ.get("PHOTO_WALL_EVIDENCE_PHASE", "after")
SERIAL = "10000000aaaa0001"
NAME = f"Pi {SERIAL[-6:]}"
SOON = 15_000


def _shot(page, name, scheme):
    OUT.mkdir(parents=True, exist_ok=True)
    page.wait_for_timeout(600)
    page.screenshot(path=str(OUT / f"{PHASE}-{name}.{scheme}.png"), full_page=True, animations="disabled", caret="hide")


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_the_pi_page_and_a_reboot_on_it(page, registry, scheme):
    page.set_viewport_size({"width": 1280, "height": 900})
    page.emulate_media(color_scheme=scheme)
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        connect(page, origin)
        open_pi(page, NAME)
        expect(page.get_by_role("region", name="Player", exact=True)).to_contain_text("Running", timeout=SOON)
        _shot(page, "pi-page", scheme)
        page.get_by_role("group", name=f"Actions for {NAME}", exact=True).get_by_role(
            "button", name="Reboot the Pi", exact=True).click()
        dialog = page.get_by_role("dialog", name=f"Reboot {NAME}?", exact=True)
        page.wait_for_timeout(1000)
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        expect(dialog).to_have_count(0, timeout=SOON)
        page.wait_for_timeout(2500)
        _shot(page, "reboot-asked", scheme)
        house.run_reboot(pi, delivered=False)
        expect(page.get_by_role("main").get_by_role("alert")).to_contain_text("Not back", timeout=SOON)
        page.wait_for_timeout(5500)
        _shot(page, "reboot-not-delivered", scheme)
