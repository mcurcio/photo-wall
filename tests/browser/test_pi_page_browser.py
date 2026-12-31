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

import pytest
from playwright.sync_api import Browser, Page, expect
from support.node_page import SERIAL, Node, well
from support.node_statements import display_state, frame_report, node_state

from appliance.page.html import REFRESH_SECONDS, page_html
from appliance.page.server import FRESH_SECONDS, PageServer
from appliance.page.statements import statements
from appliance.page.view import CentralAnswer, NodeClock, page_view
from contracts.layers import NodeFault
from contracts.node_state import Presenting

AT = 1_795_000_000.0


class Pi:
    """The page server over `node`, on a loopback port, in a thread of its own."""

    def __init__(self) -> None:
        self.asked = 0
        self.node: Node = well().says(display_state()).frames(frame_report("kitchen", presenting=Presenting(
            assignment_id="a", asset_id="b", since=AT - 300, window=(0, 0, 1, 1), aspect=1.5)))
        self._port = 0
        self.start()

    def start(self) -> None:
        listener = socket.create_server(("127.0.0.1", self._port))
        self._port = listener.getsockname()[1]
        self.origin = f"http://127.0.0.1:{self._port}/"
        self._loop = asyncio.new_event_loop()
        self._serving = self._loop.create_task(PageServer(self._draw).serve(listener))
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    async def _draw(self) -> bytes:
        self.asked += 1
        clock = NodeClock(now=AT, started=AT - 86_400)
        return page_html(page_view(statements(self.node.read()), CentralAnswer.ANSWERS, clock))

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
    expect(page).to_have_title("1 thing needs you · Node 28d0c1")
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
