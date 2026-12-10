"""What the console asks of a Pi, from its own page and from Home (one-pi-page S1; decision 0036 G3).

The Pi page's header offers Restart app (only when the Pi feeds a Frame) and Reboot the Pi, through
Home's flow: Home's confirm dialog, the same steps, the one store of asks (domain/pi-asks.ts), so
one request of a Pi started on either page shows on the other and the Pi's buttons wait while it
has not ended. Against Central's real routes and worker handlers, with the house of Home's tests
(home_house.py): a recording broker for Restart app, the real reboot handler for Reboot the Pi.

Every assertion is behavioural (role, text, what Central received).
"""

import os
import re

import pytest
from console_tasks import connect, open_pi, visit
from home_house import home_server
from playwright.sync_api import expect

from contracts.node_apps import AppRestartStep

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SOON = 15_000                       # ms: Home and the Pi page read every 5 s, a request's progress every 2 s
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
SERIAL = "10000000aaaa0001"
PAGE_NAME = f"Player …{SERIAL[-6:]}"    # the Pi page's name for it (players.js `playerName`)


def _main(page):
    return page.get_by_role("main")


def _actions(page):
    return page.get_by_role("group", name=f"Actions for {PAGE_NAME}", exact=True)


def _button(page, words):
    return _actions(page).get_by_role("button", name=words, exact=True)


def _step(steps, label):
    return steps.get_by_role("listitem").filter(has_text=label)


def _posts(page, ending):
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith(ending) else None)
    return sent


def _confirm_reboot(page, name):
    """Press the header's Reboot the Pi and confirm Home's dialog: the request is frozen from the Pi's
    node read at the press, so a press before that read landed says so and is pressed again."""
    _button(page, "Reboot the Pi").click()
    dialog = page.get_by_role("dialog", name=f"Reboot {name}?", exact=True)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("It cannot be taken back.")
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Pi", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Pi's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def test_reboot_the_pi_from_its_page_confirms_then_shows_each_step_and_reaches_central_once(page, registry):
    with home_server(registry) as (origin, house):
        sent = _posts(page, "/reboots")
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.host_starts(pi)
        house.shows(pi)
        connect(page, origin)
        open_pi(page, PAGE_NAME)
        _button(page, "Reboot the Pi").click()
        dialog = page.get_by_role("dialog", name=f"Reboot {PAGE_NAME}?", exact=True)
        for name in ("Kitchen", "Hall"):
            expect(dialog).to_contain_text(name)
        dialog.get_by_role("button", name="Cancel", exact=True).click()
        expect(dialog).to_have_count(0)
        assert sent == []

        _confirm_reboot(page, PAGE_NAME)
        title = f"Rebooting {PAGE_NAME}"
        progress = _main(page).get_by_role("group", name=title, exact=True)
        steps = _main(page).get_by_role("list", name=title, exact=True)
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(rf"Requested\s*{TIME}$"), re.compile(r"Accepted by the Pi\s*Now$"),
             re.compile(r"Showing again\s*Not yet$")], timeout=SOON)
        house.run_reboot(pi)                               # the worker's job: the Pi's host accepts
        expect(_step(steps, "Accepted by the Pi")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        house.shows(pi, kitchen=False, hall=False)         # it went down...
        page.wait_for_timeout(3000)
        house.host_starts(pi)                              # ...and is back: its host started, its app reports
        house.shows(pi)
        expect(_step(steps, "Showing again")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        expect(progress.get_by_role("status")).to_have_text("Finished.")
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(steps).to_have_count(0)
        expect(_button(page, "Reboot the Pi")).to_be_enabled()
        assert len(sent) == 1                              # one press, one request; nothing repeated


def test_one_ask_per_pi_across_home_and_its_page(page, registry):
    """A restart asked on Home shows its progress on the Pi page, whose buttons wait; a reboot asked
    on the Pi page shows on Home, whose tiles say so."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.shows(pi, hall=False)
        house.verdict(pi, hall="app_absent")
        connect(page, origin)
        visit(page, "#/home")
        expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
        card = _main(page).get_by_role("group", name="Problems", exact=True).get_by_role("group").filter(
            has_text=re.compile(r"Hall: "))
        expect(card).to_have_count(1, timeout=SOON)
        card.get_by_role("button", name="Restart app", exact=True).click()
        restarting = f"Restarting the photo app on {pi.handle}"
        expect(_main(page).get_by_role("list", name=restarting, exact=True)).to_be_visible(timeout=SOON)

        open_pi(page, PAGE_NAME)
        expect(_main(page).get_by_role("list", name=restarting, exact=True)).to_be_visible()
        for words in ("Restart app", "Reboot the Pi"):
            expect(_button(page, words)).to_be_disabled()

        # The restart runs to its end and is put away here; the reverse: a reboot asked here shows on Home.
        request_id = house.run_restart(pi)
        house.broker_states(pi, request_id, AppRestartStep.APP_STOPPED)
        house.broker_states(pi, request_id, AppRestartStep.APP_STARTED)
        house.verdict(pi)
        house.shows(pi)
        progress = _main(page).get_by_role("group", name=restarting, exact=True)
        expect(progress.get_by_role("status")).to_have_text("Finished.", timeout=SOON)
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(_button(page, "Reboot the Pi")).to_be_enabled()
        _confirm_reboot(page, PAGE_NAME)
        visit(page, "#/home")
        expect(_main(page).get_by_role("list", name=f"Rebooting {PAGE_NAME}", exact=True)).to_be_visible(timeout=SOON)
        wall = _main(page).get_by_role("region", name="Wall 1", exact=True)
        for name in ("Kitchen", "Hall"):
            expect(wall.get_by_role("group", name=name, exact=True)).to_contain_text(
                "Reboot requested — waiting for the Pi", timeout=SOON)


def test_restart_app_from_its_page_sends_one_request_and_a_pi_feeding_no_frame_offers_none(page, registry):
    with home_server(registry) as (origin, house):
        posts = _posts(page, "/app-restarts")
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        spare = house.pi("10000000bbbb0002")
        house.shows(pi)
        connect(page, origin)
        open_pi(page, PAGE_NAME)
        _button(page, "Restart app").click()
        steps = _main(page).get_by_role("list", name=f"Restarting the photo app on {PAGE_NAME}", exact=True)
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(rf"Requested\s*{TIME}$"), re.compile(r"App stopped\s*Now$"),
             re.compile(r"App started\s*Not yet$"), re.compile(r"Showing\s*Not yet$")], timeout=SOON)
        request_id = house.run_restart(pi)
        assert posts == [{"request_id": request_id}]
        assert house.broker.asked == [(pi.device_id, request_id)]

        spare_name = f"Player …{spare.serial[-6:]}"
        open_pi(page, spare_name)
        actions = page.get_by_role("group", name=f"Actions for {spare_name}", exact=True)
        expect(actions.get_by_role("button", name="Reboot the Pi", exact=True)).to_be_visible()
        expect(actions.get_by_role("button", name="Restart app", exact=True)).to_have_count(0)
        assert posts == [{"request_id": request_id}]
