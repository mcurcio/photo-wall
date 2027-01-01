"""Shared browser-test harness: run the production app on a loopback listener.

Relocated here at the Bead 17 cutover from the retired `test_operator_browser.py`
(the legacy flat-page test). These helpers are transport-level only — spin up the
real FastAPI app over real HTTP, and read the public Installation contract — so
they outlive the flat page and are imported by the `/console` browser tests.
"""

import itertools
import socket
import threading
import time
from contextlib import contextmanager

import uvicorn
from operator_provider_fake import OWNER, FakeProvider
from page_traffic import stop_requests_to
from playwright.sync_api import expect
from support.devices import seed_device
from support.player_state import heard_in
from support.trial_bus import draw, online
from test_registry import ADMIN

from central.app import create_app
from central.coordination import Coordinator
from central.fleet.node_bus_presence import record_presence_in
from central.home_routes import HOME_CHANGES
from central.installation_models import InstallationInventory
from contracts.models import Readiness

# How long a stopping server waits for open connections before it closes them (uvicorn's
# timeout_graceful_shutdown); the thread join below allows it and the lifespan's shutdown.
GRACE_SECONDS = 2
# Central's version the harness states: the browser leg runs from source without the photo-wall
# distribution installed (checks.yml `--no-install-project`), so there is none to read.
CENTRAL_VERSION = "0.40.0"

# Readiness sequences only ever rise, as a live Player's do (player/executor.py).
_SEQUENCE = itertools.count(1)

# How long the test server keeps an idle connection open: longer than any one server's life
# (one `with operator_server(...)` block), so it never closes one under a test. uvicorn's
# default is 5 s, the console's poll cadence, and a route handler's `route.fetch()` reuses an
# idle connection: a poll that lands as the server closes it fails in Playwright with "socket
# hang up" (ECONNRESET on Linux), where a browser would retry the request. The handler then
# raises, its route is never answered and the page's single-flight read waits forever (main
# red after PR 87: the Player page never saw a late reboot response). Production keeps the
# default: there the browser itself talks to Central.
_IDLE_CONNECTION_SECONDS = 600


@contextmanager
def operator_server(db, clock, *, cache_root=None, media_queue=None, admin_token=ADMIN, oidc=None,
                    node_calls=None, asks_nobody=False):
    """Run the production app on an ephemeral loopback listener with real lifespan. It stops once
    no page asks it anything more and every route handler has ended (page_traffic.py).

    `oidc`: the identity provider's settings (decision 0035; `provider_server` below); None is
    token mode. `node_calls`: who answers what Central asks of a Node (support/asked_node.py); None is nobody.
    `asks_nobody`: this server's own address is an open one (decision 0068)."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    app = create_app(db, clock, admin_token, run_scheduler=False,
                     cache_root=cache_root, media_queue=media_queue,
                     central_version=CENTRAL_VERSION, oidc=oidc, node_calls=node_calls,
                     open_addresses=frozenset({origin} if asks_nobody else ()))
    # A connection the browser opens in the same loop turn as the shutdown is never asked to
    # close (uvicorn accepts it in a task that runs after it closes the others), and the
    # console's polls reuse it inside the keep-alive window, so uvicorn would wait for it
    # without end. The grace period bounds that wait; requests in flight finish well inside it.
    # Idle connections stay open for the server's whole life (_IDLE_CONNECTION_SECONDS).
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False,
                                           timeout_keep_alive=_IDLE_CONNECTION_SECONDS,
                                           timeout_graceful_shutdown=GRACE_SECONDS))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.01)
        assert server.started, "operator server did not start"
        try:
            yield origin
        finally:
            stop_requests_to(origin)
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive(), "operator server did not stop"


def sign_in(page, origin, token=ADMIN):
    """Open the console at `origin` and sign in through its sign-in screen (pass A).

    The suite's ONE sign-in step. Cookies ignore the port, so a session from an
    earlier server in the same browser context would already be sent here (reads
    work, writes are refused for their Origin); the helper clears them first so
    every sign-in binds this origin through the real screen.
    """
    page.context.clear_cookies()
    page.goto(origin + "/console")
    submit_sign_in(page, token)


def submit_sign_in(page, token=ADMIN):
    """Sign in through the sign-in screen already on the page, without loading it again:
    after a session ends mid-use the screen overlays the console, which keeps its state."""
    page.get_by_label("Operator token").fill(token)
    page.get_by_role("button", name="Sign in", exact=True).click()


# What the provider-mode harness names its identity provider and the person it signs in.
PROVIDER = "Fake ID"
PERSON = "Ada Owner"
PERSON_SUBJECT = "user-1"


@contextmanager
def provider_server(db, clock, *, roles=(OWNER,), **server):
    """Run the production app in provider mode (decision 0035): yields `(origin, fake)`.

    `fake` is a `FakeProvider` (tests/operator_provider_fake.py) served as a minimal OpenID Connect
    issuer on its own loopback port; Central's real client talks to it over HTTP, and the browser
    is redirected through it. It reads Central's clock, so a test that advances `clock` ages the
    tokens and the session's judgement together. It signs in `PERSON` (subject `PERSON_SUBJECT`)
    holding `roles`. `server`: `operator_server`'s other arguments."""
    fake = FakeProvider(clock=clock)
    fake.add_user(PERSON_SUBJECT, PERSON, roles=roles)
    with fake.serving(), operator_server(db, clock, oidc=fake.settings(name=PROVIDER), **server) as origin:
        yield origin, fake


def provider_sign_in_button(page):
    """The sign-in screen's one button in provider mode, shown when there is something to say first."""
    return page.get_by_role("dialog", name="Sign in to Photo Wall", exact=True).get_by_role(
        "button", name=f"Sign in with {PROVIDER}", exact=True)


def sign_in_with_provider(page, origin, route=""):
    """Open the console at `origin` (at hash `route`, "#/…", when given) and sign in through the
    provider: the signed-out page goes to Central's `session/start` by itself, the fake provider approves at once, and Central's callback lands back on the console.
    Cookies are cleared first, as in `sign_in`."""
    page.context.clear_cookies()
    page.goto(origin + "/console" + route)


def inventory(page, origin, token=ADMIN):
    """Read-only proof through the complete public Installation contract."""
    response = page.request.get(origin + "/v1/operator/inventory", headers={
        "Authorization": "Bearer " + token,
    })
    assert response.status == 200
    return InstallationInventory.model_validate_json(response.body())


def report_readiness(registry, player_id):
    """Have Central accept one readiness report from a Player at the current (controlled)
    clock, as a live Player's control loop does: advance() offers the Player a plan (an empty
    one when it is unbound or idle) and the Player reports on it; and Central hears the Player
    then, as its session socket makes it heard (liveness, central/infra/player_contact_store.py)."""
    coordinator = Coordinator(registry.db, registry.clock)
    coordinator.advance()
    epoch = next(p.authority_epoch for p in registry.inventory().players if p.id == player_id)
    plan = coordinator.delivery(player_id, epoch)["plan"]
    assert coordinator.readiness(player_id, Readiness(
        plan_id=plan.plan_id, revision=plan.revision, authority_epoch=epoch,
        sequence=next(_SEQUENCE), clock_uncertainty=.01, capacity_ok=True,
        observed_at=registry.clock.utc(), lost_grants=()))
    with registry.db.transaction() as conn:
        heard_in(conn, player_id, epoch, registry.clock.utc())


def report_presenting(registry, player_id):
    """Central hears the Player (`report_readiness`), its Node is online with the Player running and a
    picture on its ports (support/trial_bus.online), and the Player reports each of its Frames'
    pictures presented, on its line as Central's link records it (support/trial_bus.draw). With these,
    Central's status for a positioned Frame is Showing (decision 0036, row 12). The Player's box is a device first, as a netbooted Pi's is."""
    report_readiness(registry, player_id)
    device_id = next(p.device_id for p in registry.inventory().players if p.id == player_id)
    with registry.db.transaction() as conn:
        seed_device(conn, device_id, None)
    online(registry, device_id)
    draw(registry, device_id)


def link_lost(registry, player_id):
    """Central's hub no longer holds the link to the Player's Node, from now."""
    device_id = next(p.device_id for p in registry.inventory().players if p.id == player_id)
    with registry.db.transaction() as conn:
        record_presence_in(conn, {device_id: False}, registry.clock.utc())


def tile_status(page, frame_id):
    """A plan tile's status readout, located by frame identity (never by coordinates)."""
    return page.get_by_role("group", name=f"Frame {frame_id} status", exact=True)


def tile_health(page, frame_id):
    """A plan tile's health: its visible text is the status word Central serves (or the setup
    step), and its accessible name is the status in one line with since when
    (domain/frame-status.ts `frameChip` / `statusLine`). The tile's planned fact is an image too
    (console DDD §35), so the health line is picked by its class."""
    return tile_status(page, frame_id).locator(".plan__health")


INVENTORY = "**/v1/operator/inventory"
SNAPSHOT = "**/v1/operator/snapshot"
POLL_MS = 5000  # the console's snapshot poll (useSnapshot.js POLL_MS)


def drive_poll(page, *, include_hidden=False):
    """Run the paused page clock one poll interval and wait until that poll has finished.

    The console's poller is single-flight: a tick that finds the previous aggregate
    read in flight, or its result not yet applied, is skipped. The
    snapshot status is `aria-busy` while any Plane A read is in flight and clears only
    once the read has been applied, which is when the poller's slot frees. Use this
    wherever a test drives polls back to back.

    It first waits for any read the console asked by itself (the one Home's changes stream asks
    as it opens, decision 0039; a write's own refresh) to be applied: begun before the test's
    change, such a read would take the tick's slot and its response would stand in for the poll.
    `include_hidden`: a modal dialog is open and hides the status from the accessibility tree.
    """
    status = page.get_by_role("group", name="Snapshot status", exact=True, include_hidden=include_hidden)
    expect(status).not_to_have_attribute("aria-busy", "true")
    with page.expect_response(SNAPSHOT):
        page.clock.run_for(POLL_MS)
    expect(status).not_to_have_attribute("aria-busy", "true")


def hold_reads_between_writes(page):
    """From here on no snapshot read is served while the test itself writes to Central.

    Two writes that belong together (a bind and its unbind) must not be seen half done, and the console
    reads by itself (when Home's changes stream opens, decision 0039), not only when a test polls. A read
    already under way is waited for; a later one goes through this route, whose handler runs only while
    the test waits on the page, so it cannot be served between two writes in a row."""
    page.route(SNAPSHOT, lambda route: route.fallback())
    expect(page.get_by_role("group", name="Snapshot status", exact=True)).not_to_have_attribute("aria-busy", "true")


def ask_again(page):
    """Have the console ask for the snapshot now, as coming back to the tab does. There is no Refresh
    button: the console keeps itself up to date. It skips an ask while a read is in flight, so this
    waits for that one first: its answer may predate what the test just changed."""
    status = page.get_by_role("group", name="Snapshot status", exact=True)
    expect(status).not_to_have_attribute("aria-busy", "true")
    page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")


def read_again(page):
    """`ask_again`, and wait until the answer is applied."""
    status = page.get_by_role("group", name="Snapshot status", exact=True)
    with page.expect_response(SNAPSHOT):
        ask_again(page)
    expect(status).not_to_have_attribute("aria-busy", "true")


@contextmanager
def home_stream_settled(page):
    """Around a sign-in: on leaving, wait until Home's changes stream (decision 0039) has opened and the read it asks
    as it opens has landed. A test that counts or holds snapshot reads starts after it, never racing it: that read
    is the console's own, one per (re)open of the stream, and a poll tick finding it in flight is skipped."""
    reads, asked = [], []

    def seen(request):
        if request.url.endswith(HOME_CHANGES):
            asked.append(len(reads))
        elif request.url.endswith("/v1/operator/snapshot"):
            reads.append(request.url)

    page.on("request", seen)
    try:
        yield
        deadline = time.monotonic() + 5.0
        while not (asked and len(reads) > asked[0]):
            assert time.monotonic() < deadline, "Home's changes stream did not open and read"
            page.wait_for_timeout(20)
        expect(page.get_by_role("group", name="Snapshot status", exact=True)).not_to_have_attribute("aria-busy", "true")
    finally:
        page.remove_listener("request", seen)


def run_page_clock(page, ms):
    """Run the paused page clock `ms` forward one poll at a time, each poll's read landing.

    Never one `run_for` jump past a request timeout: the fake clock also drives
    `AbortSignal.timeout` (15 s for every console read and write), so a read begun inside
    a long jump is aborted when the jump outruns its real response, and the single-flight
    poller makes nothing more until the clock runs again. Each step here is one poll
    interval and waits for that poll's snapshot read to land (`drive_poll`). Other reads
    the steps start (release, netboot, node) are not awaited; they survive because each
    step is 5 s, under the 15 s request timeout, so no single step can abort one.
    """
    assert ms % POLL_MS == 0, f"{ms} ms is not a whole number of {POLL_MS} ms polls"
    for _ in range(ms // POLL_MS):
        drive_poll(page)


_OFFENDERS = """() => [...document.querySelectorAll("body *")]
    .filter((el) => el.getBoundingClientRect().right > window.innerWidth + 0.5)
    .map((el) => el.tagName + "." + [...el.classList].join("."))
    .slice(0, 12)"""


def assert_fits_width(page, where):
    """The page shown never scrolls sideways; otherwise name what sticks out, as
    `where: overflows at <width> px: [elements]`."""
    fits = page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
    width = page.evaluate("() => window.innerWidth")
    assert fits, f"{where}: overflows at {width} px: {page.evaluate(_OFFENDERS)}"


def pause_page_clock(page, at):
    """Install Playwright's fake clock at `at` (Unix seconds) and pause it, before navigation:
    the console's timers (the 5 s poll, the age ticker, the lease countdown) then fire only
    when the test runs the clock (page.clock.run_for)."""
    page.clock.install(time=at)
    page.clock.pause_at(at + 1)


def reload_after(page, change):
    """Run `change()` (Central's state moving while the page is away), then reload the page.

    The only way a paused-clock test expresses a change made while the page is away. A reload
    makes reads the test did not trigger by running the clock; a change made after
    `page.reload()` races them (one read can land between the change's own commits), and with
    the clock paused no poll ever reads again, so the page can stay on a half-applied state.
    Change first, then reload: every read the reload makes sees the whole change."""
    change()
    page.reload()


class RequestGate:
    """Holds requests matching `pattern` while `holding` is set, until the test releases them
    -- a slow network response the test controls. Unheld requests pass straight through."""

    def __init__(self, page, pattern):
        self.page = page
        self.holding = False
        self.held = []
        self.seen = 0
        page.route(pattern, self._handle)

    def _handle(self, route):
        self.seen += 1
        if self.holding:
            self.held.append(route)
        else:
            route.continue_()

    def wait_held(self, count=1, timeout=5.0):
        """Wait until `count` requests are held (their fetches have been issued)."""
        deadline = time.monotonic() + timeout
        while len(self.held) < count:
            assert time.monotonic() < deadline, f"{count} request(s) were not held in time"
            self.page.wait_for_timeout(20)

    def release(self, index=0, **fulfill):
        """Let a held request through (to the server now), or answer it with `fulfill`."""
        route = self.held.pop(index)
        if fulfill:
            route.fulfill(**fulfill)
        else:
            route.continue_()


def answer_first(page, pattern, answer):
    """Answer the first request matching `pattern` with `answer(route)`; every later one
    passes through. Returns the list of answered URLs.

    Use this, never `page.route(..., times=1)`: when a `times` route runs out, Playwright
    turns request interception off asynchronously (`setNetworkInterceptionPatterns`),
    and a request the page sends at that moment -- the refresh `useMutate` starts right
    after a write's answer -- can stall until the console's 15 s fetch timeout. This
    route stays registered for the page's life, so interception never changes mid-test.
    """
    answered = []

    def handle(route):
        if answered:
            route.fallback()
            return
        answered.append(route.request.url)
        answer(route)

    page.route(pattern, handle)
    return answered
