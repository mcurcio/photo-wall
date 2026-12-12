"""How a browser test's server stops (tests/browser/page_traffic.py): no page still talks to it.

Each case ends its `with operator_server(...)` block the way any test may, with a request the test
routed still being answered, and remembers nothing about it. Mutation probe: `operator_server`
stopping without `stop_requests_to` -> the route handler's `route.fetch()` runs against a server
that is down, and the first three cases fail every time. `page_traffic.py` without `keep_refusing`
-> the two cases that end their routes after the stop fail with "Route is already handled!".
`stop_requests_to` without closing the page's streams -> the server waits out its whole grace for Home's
changes stream and the stream case fails.
"""

import os
import time

import pytest
from operator_harness import (
    GRACE_SECONDS,
    RequestGate,
    home_stream_settled,
    operator_server,
    sign_in,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

READ = "/healthz?from=the-test"     # a read the console itself never makes
# The page asks and nobody waits for the answer, as a poll that fires when the test is done.
ASK = """(path) => {
    window.answer = null;
    fetch(path).then((r) => { window.answer = r.status; }, () => { window.answer = "refused"; });
}"""

# Many requests, a few each millisecond, so some are on their way whatever the test does next.
ASK_MANY = """([path, count]) => {
    window.answers = [];
    for (let i = 0; i < count; i++) setTimeout(() => fetch(path).then(
        (r) => window.answers.push(r.status), () => window.answers.push("refused")), i / 4);
}"""
MANY = 40


def _wait_for(page, seen):
    deadline = time.monotonic() + 5
    while not seen:
        assert time.monotonic() < deadline, "the page's request reached no route handler"
        page.wait_for_timeout(10)


def _answer(page):
    """What the page's last ASK got; fails when it never got one."""
    return page.wait_for_function("() => window.answer", timeout=5_000).json_value()


def test_a_slow_route_handler_ends_before_its_server_stops(page, registry):
    started, ended = [], []

    def slow(route):
        started.append(route.request.url)
        page.wait_for_timeout(300)          # the test's block ends while this handler is here
        response = route.fetch()
        route.fulfill(response=response)
        ended.append(response.status)

    with operator_server(registry.db, registry.clock) as origin:
        page.goto(origin + "/console")
        page.route("**" + READ, slow)
        page.evaluate(ASK, READ)
        _wait_for(page, started)
        assert not ended
    assert ended == [200]
    assert _answer(page) == 200


def test_a_request_after_the_server_stopped_reaches_no_route_handler(page, registry):
    handled = []

    def through(route):
        handled.append(route.request.url)
        route.fulfill(response=route.fetch())

    with operator_server(registry.db, registry.clock) as origin:
        page.goto(origin + "/console")
        page.route("**" + READ, through)
    page.evaluate(ASK, READ)
    assert _answer(page) == "refused"
    assert handled == []


def test_a_handler_that_falls_back_as_the_server_stops_starts_no_other(page, registry):
    started, fetched = [], []

    def through(route):
        fetched.append(route.fetch().status)
        route.fulfill(status=200, body="")

    def slow(route):
        started.append(route.request.url)
        page.wait_for_timeout(300)
        route.fallback()

    with operator_server(registry.db, registry.clock) as origin:
        page.goto(origin + "/console")
        page.route("**" + READ, through)
        page.route("**" + READ, slow)
        page.evaluate(ASK, READ)
        _wait_for(page, started)
    assert _answer(page) == "refused"
    assert fetched == []


@pytest.mark.parametrize("end", [
    pytest.param(lambda page: page.unroute("**" + READ), id="unroute"),
    pytest.param(lambda page: page.unroute_all(behavior="ignoreErrors"), id="unroute_all"),
])
def test_a_route_ended_after_the_server_stopped_leaves_every_request_refused(page, registry, end):
    """The page still asks when the test ends its routes, as a fixture's teardown would."""
    handled = []

    def through(route):
        handled.append(route.request.url)
        route.fulfill(response=route.fetch())

    with operator_server(registry.db, registry.clock) as origin:
        page.goto(origin + "/console")
        page.route("**" + READ, through)
    page.evaluate(ASK_MANY, [READ, MANY])
    end(page)
    page.wait_for_function("(count) => window.answers.length === count", arg=MANY, timeout=5_000)
    assert page.evaluate("() => window.answers") == ["refused"] * MANY
    assert handled == []


def test_a_request_held_without_an_answer_does_not_hold_the_server(page, registry):
    with operator_server(registry.db, registry.clock) as origin:
        page.goto(origin + "/console")
        gate = RequestGate(page, "**" + READ)
        gate.holding = True
        page.evaluate(ASK, READ)
        gate.wait_held()
    assert len(gate.held) == 1


def test_a_page_moves_on_to_the_next_server(page, registry):
    seen = []

    def through(route):
        seen.append(route.request.url)
        route.fulfill(response=route.fetch())

    page.route("**" + READ, through)
    for served in (1, 2):
        with operator_server(registry.db, registry.clock) as origin:
            page.goto(origin + "/console")
            page.evaluate(ASK, READ)
            assert _answer(page) == 200
        assert len(seen) == served


def test_a_stream_the_page_holds_open_does_not_hold_the_server(page, registry):
    """Home's changes stream (decision 0039) never ends by itself: the page closes it, so the server stops at
    once instead of waiting its grace out for it."""
    with operator_server(registry.db, registry.clock) as origin:
        with home_stream_settled(page):
            sign_in(page, origin)
        stopping = time.monotonic()
    assert time.monotonic() - stopping < GRACE_SECONDS / 2
