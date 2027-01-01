"""The page a Pi serves about itself (decision 0055) in a real browser, under its own Content-Security-Policy:
it follows the Node by itself, writes times in the reader's own zone, fits a phone, says when the Pi stops
answering and works with no script. Its words are tests/node/page/'s, its bus tests/integration/'s.

Mutation probes: drop connect-src from the policy; hash another script; leave `local` out of a refetch:
each fails here."""
from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import suppress
from uuid import uuid4

import pytest
from node.display.test_display_power_setup import setup
from playwright.sync_api import Browser, Page, expect
from support.node_page import SERIAL, Node, well
from support.node_statements import display_state, frame_report, node_state

from appliance.page import words
from appliance.page.html import REFRESH_SECONDS, page_html
from appliance.page.server import FRESH_SECONDS, PageServer
from appliance.page.statements import statements
from appliance.page.view import CentralAnswer, NodeClock, page_view
from contracts.layers import NodeFault
from contracts.node_output import Power
from contracts.node_state import Presenting
from rules.power_press import press_of

AT = 1_795_000_000.0


class Pi:
    """The page server over `node`, on a loopback port, in a thread of its own."""

    def __init__(self) -> None:
        self.asked = 0
        self.takes = True
        self.pressed: list[Power | None] = []
        self.node: Node = well().says(display_state()).frames(frame_report("kitchen", presenting=Presenting(
            assignment_id="a", asset_id="b", since=AT - 300, window=(0, 0, 1, 1), aspect=1.5))).named("Mantel", "Mantel")
        self._port = 0
        self.start()

    def start(self) -> None:
        listener = socket.create_server(("127.0.0.1", self._port))
        self._port = listener.getsockname()[1]
        self.origin = f"http://127.0.0.1:{self._port}/"
        self._loop = asyncio.new_event_loop()
        self._serving = self._loop.create_task(PageServer(self._draw, self._press).serve(listener))
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    async def _draw(self) -> bytes:
        self.asked += 1
        clock = NodeClock(now=AT, started=AT - 86_400)
        return page_html(page_view(statements(self.node.read()), CentralAnswer.ANSWERS, clock))

    async def _press(self, power: Power | None) -> bool:
        """The Pi: Central's setup with the press in front of it, as display_host/presses.py keeps it."""
        self.pressed.append(power)
        if self.takes:
            self.node = self.node.powered(setup(), press_of(uuid4(), power, setup(), "until-resumed", ["kitchen"], AT))
        return self.takes

    def _run(self) -> None:
        with suppress(asyncio.CancelledError):
            self._loop.run_until_complete(self._serving)
        self._loop.close()

    def stop(self) -> None:
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._serving.cancel)
            self._thread.join(10)


@pytest.fixture
def pi() -> Iterator[Pi]:
    served = Pi()
    yield served
    served.stop()


def test_it_follows_the_pi_by_itself_and_says_when_it_stops_answering(browser: Browser, pi: Pi) -> None:
    context = browser.new_context(timezone_id="America/Los_Angeles", locale="en-US", viewport={"width": 320, "height": 700})
    page: Page = context.new_page()
    problems: list[str] = []
    page.on("console", lambda message: problems.append(message.text) if message.type == "error" else None)
    page.on("pageerror", lambda error: problems.append(str(error)))
    page.clock.install()
    page.goto(pi.origin)
    expect(page.get_by_text("Nothing on this Pi needs you")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert "UTC" not in page.locator("body").inner_text()

    pi.node = pi.node.says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), 60)
    time.sleep(FRESH_SECONDS + .1)                       # one drawing serves everyone this long, by the Pi's clock
    page.clock.run_for(REFRESH_SECONDS * 1000)
    expect(page.get_by_text("1 thing needs you")).to_be_visible()
    expect(page).to_have_title("1 thing needs you · Mantel")
    assert "UTC" not in page.locator("body").inner_text()
    assert problems == []

    pi.stop()
    page.clock.run_for(REFRESH_SECONDS * 1000)
    expect(page.get_by_role("alert")).to_contain_text("This Pi stopped answering")
    expect(page.get_by_text("1 thing needs you")).to_be_visible()
    pi.start()
    page.clock.run_for(REFRESH_SECONDS * 1000)
    expect(page.get_by_role("alert")).to_be_hidden()

    # A tab nobody looks at asks for nothing, so the Pi's page can end.
    page.evaluate("Object.defineProperty(document, 'hidden', {value: true, configurable: true})")
    time.sleep(FRESH_SECONDS + .1)
    asked = pi.asked
    page.clock.run_for(REFRESH_SECONDS * 3000)
    page.evaluate("1")
    time.sleep(.3)
    assert pi.asked == asked
    # Back in view, it asks at once: well before its next turn.
    with page.expect_response(pi.origin, timeout=REFRESH_SECONDS * 500):
        page.evaluate("delete document.hidden; document.dispatchEvent(new Event('visibilitychange'))")
    assert pi.asked == asked + 1
    context.close()


def test_it_reads_with_no_script(browser: Browser, pi: Pi) -> None:
    context = browser.new_context(java_script_enabled=False)
    page = context.new_page()
    page.goto(pi.origin)
    expect(page.get_by_text("Nothing on this Pi needs you")).to_be_visible()
    expect(page.get_by_text("Times are in UTC.")).to_be_visible()
    context.close()


@pytest.mark.parametrize("script", [True, False])
def test_all_off_and_resume_are_pressed_on_a_phone(browser: Browser, pi: Pi, script: bool) -> None:
    """A real form of a real browser, whose Origin the server holds it to. Mutation probe: Referrer-Policy
    `no-referrer` -> the browser sends `Origin: null`, and every press is refused."""
    pi.node = pi.node.powered(setup())
    context = browser.new_context(java_script_enabled=script, viewport={"width": 320, "height": 700}, has_touch=True)
    page = context.new_page()
    page.goto(pi.origin)
    button = page.get_by_role("button")
    assert button.all_inner_texts() == [words.ALL_OFF, words.ALL_ON]
    for box in (one.bounding_box() for one in button.all()):
        assert box is not None and box["height"] >= 44
    page.get_by_role("button", name=words.ALL_OFF).tap()
    expect(page.get_by_text("Held off until you resume.")).to_be_visible()
    expect(page.get_by_text("Central has not heard of the last press yet")).to_be_visible()
    assert page.url == pi.origin
    page.get_by_role("button", name=words.RESUME).tap()
    expect(page.get_by_text("On and off by the schedule.")).to_be_visible()
    assert pi.pressed == [Power.OFF, None]
    pi.takes = False
    page.get_by_role("button", name=words.ALL_ON).tap()
    expect(page.get_by_text("could not do that just now")).to_be_visible()
    page.get_by_role("link", name="Back to this Pi's page").tap()
    expect(page.get_by_role("button", name=words.ALL_ON)).to_be_visible()
    context.close()


def test_another_web_site_cannot_press_for_a_visitor(browser: Browser, pi: Pi) -> None:
    """The same form on a page of another origin in the same browser."""
    pi.node = pi.node.powered(setup())
    context = browser.new_context()
    page = context.new_page()
    page.route("http://elsewhere.test/", lambda route: route.fulfill(
        content_type="text/html", body=f'<form method="post" action="{pi.origin}holds"><button name="power" value="off">x</button></form>'))
    page.goto("http://elsewhere.test/")
    with page.expect_response(f"{pi.origin}holds") as answer:
        page.get_by_role("button").click()
    assert answer.value.status == 403 and pi.pressed == []
    context.close()


def test_a_look_every_few_seconds_leaves_the_keyboard_on_its_button(browser: Browser, pi: Pi) -> None:
    pi.node = pi.node.powered(setup())
    context = browser.new_context()
    page = context.new_page()
    page.clock.install()
    page.goto(pi.origin)
    page.get_by_role("button", name=words.ALL_ON).focus()
    pi.node = pi.node.says(node_state(SERIAL, wrong=(NodeFault.TOO_HOT,)), 60)
    time.sleep(FRESH_SECONDS + .1)
    page.clock.run_for(REFRESH_SECONDS * 1000)
    expect(page.get_by_text("1 thing needs you")).to_be_visible()
    expect(page.get_by_role("button", name=words.ALL_ON)).to_be_focused()
    context.close()
