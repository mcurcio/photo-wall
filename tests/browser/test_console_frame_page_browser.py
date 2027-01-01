"""The Frame page at /console: one page per Frame, reached in one click from its Wall tile, with
Overview, Position, Picture, Power and Hardware tabs (pages/frame-page.tsx).

The live adjustment (liveAdjustment.js) talks to Central's calibration session routes. A real
session needs a Node's Display Host exchanging with Central (tests/test_node_calibration.py
proves that half, keepalive and renew included), so here a fake Central answers those routes
with the same rules: a session begins at the saved calibration, or at a draft whose base is the
saved revision; an edit carries the draft's base and raises its sequence, then waits for the Pi
to show it; `keepalive` (and only an edit or `keepalive`) slides its idle deadline, which
IDLE_SECONDS shortens; `renew` ends it and begins the next at the draft in one step; a session
ends at its hard deadline (`window`, which a test may shorten); and `save` commits through the
real Registry only once the Pi has shown the latest change. A draft whose base is not the saved
revision is refused (`trial_baseline_revision_changed`). The rest of the page is the real server.
"""

import itertools
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from console_tasks import frame_heading, frame_name, go, node_name, open_frame, visit
from operator_harness import operator_server, read_again, sign_in
from playwright.sync_api import expect
from support.devices import node_of
from support.frames import frame_create
from support.position import save_position
from test_display_identity import MODE, NO_SERIAL, _report, enroll_pi
from test_registry import enroll

from central.displays.model import Readiness
from central.fleet.models import TrialRefused
from contracts.display_turn import hanging
from contracts.frame_fit import place_box
from contracts.frame_lighting import FrameLighting
from contracts.models import Calibration, PositionBox
from contracts.node_output import OutputReport, encode_output_report

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

FRAME = "hall-frame"
OUTPUT = "HDMI-A-1"
DEVICE = "device-" + "0" * 58 + "d89500"   # its handle is its last six
# The fake's idle window: shorter than Central's 5 s, so a page that stopped keeping its session
# would see it end within the test.
IDLE_SECONDS = 1.5
# A served hard window just over the page's RENEW_BEFORE_S (15 s): the page hands each session
# over about a second after it begins, so a test sees several handovers while the tab is open.
SHORT_WINDOW = 16
PRESENTED = re.compile(r"^Presented · \d\d:\d\d:\d\d$")
WAITING = "Sent, waiting for the Frame"
NOT_SHOWN = "The Frame has not presented the latest change yet"
OVERTAKEN = "Someone saved a different position for this Frame meanwhile"
# The saved picture: half the 1920 x 1080 screen's width and height (960 x 540 px at (SAVED_X, 270));
# and one saved elsewhere, its left edge ELSEWHERE_X in.
SAVED_X = 100
ELSEWHERE_X = 300


def _box(x):
    """The saved picture's box with its left edge `x` pixels in (half the 1920 x 1080 screen wide and
    high, centred down): the Position tab's Left field shows x."""
    return PositionBox(left=x / 1920, top=0.25, width=0.5, height=0.5)


def _centred(width, aspect, screen):
    """The box of a picture `width` of `screen`'s width wide at `aspect`, centred, in whole pixels."""
    screen_width, screen_height = screen
    pixel_width = math.floor(width * screen_width + 0.5)
    pixel_height = math.floor(pixel_width / aspect + 0.5)
    x = math.floor(screen_width / 2 - pixel_width / 2 + 0.5)
    y = math.floor(screen_height / 2 - pixel_height / 2 + 0.5)
    return PositionBox(left=x / screen_width, top=y / screen_height, width=pixel_width / screen_width,
                       height=pixel_height / screen_height)


def _seed(registry, portrait=False, turn=0):
    """A Frame bound to an Output the Player app reported connected at 1920 x 1080, with a
    saved position (a box half the screen wide and high, its left edge SAVED_X pixels in, revision 2;
    for a `portrait` Frame a centred 9:16 box a quarter of the screen as it hangs wide); returns the
    Player's id.
    The Frame hangs at `turn` (set before the Save, so the Frame is ready), which the Hardware tab's
    Frame size reads."""
    # A fixed device id: the page shows its last six hex digits, and a
    # random one could hold the digits a Hardware tab check reads.
    identity, _key, _request = enroll(registry, count=1, device_id=DEVICE)
    registry.create_frame(frame_create(FRAME, x_mm=100, y_mm=100), by="console")
    registry.bind(FRAME, node_of(registry, identity["player_id"]), OUTPUT, expected_generation=0, by="console")
    if turn:
        registry.turn_frame(FRAME, turn, expected_generation=1, by="console")
    if not portrait:
        position = Calibration(fit=_box(SAVED_X))
    else:
        position = Calibration(fit=_centred(0.25, 9 / 16, hanging((1920, 1080), turn)))
    save_position(registry, FRAME, position, expected_revision=1)
    return identity["player_id"]


def _saved(registry):
    return next(frame for frame in registry.inventory().frames if frame.id == FRAME).calibration


def saved_lighting(registry):
    return next(frame for frame in registry.inventory().frames if frame.id == FRAME).lighting


def _left_x(calibration, screen=(1920, 1080)):
    """A saved or drafted position's left edge, in pixels of the screen as it hangs (Central's own
    `place_box`)."""
    fit = calibration["fit"] if isinstance(calibration, dict) else calibration.fit.model_dump(mode="json")
    return place_box(PositionBox.model_validate(fit).box(), screen).x


def _save_elsewhere(registry, x=ELSEWHERE_X):
    """Another window saves the Frame's position (revision 2 -> 3)."""
    save_position(registry, FRAME, Calibration(fit=_box(x)), expected_revision=2)


def _as_served(lighting):
    """`lighting` as Central keeps and answers it: through its contract, every absent value spelled out
    (a light's `tint`), so the page's own text of a draft is never the answer's."""
    return FrameLighting.model_validate(lighting).model_dump(mode="json")


class FakeSessions:
    """Central's calibration session routes, answered with Central's rules (see the module
    docstring). `shown` is whether the Pi shows each new change on its next exchange; `sent`
    lists every operation the page sent, in order; `began_with` the calibration each session
    began at (by `begin` or `renew`); `fail` maps an operation to one refusal to answer it with
    next."""

    def __init__(self, page, registry, window=110):
        self.registry = registry
        self.window = window
        self.shown = True
        self.sent = []
        self.bodies = []
        self.began_with = []
        self.fail = {}
        self.hold_begin = False
        self.hold_end = False
        self.held = []
        self.hold_renew = False
        self.renewing = []
        self.refused_busy = 0
        self.row = None
        self.touched = 0.0
        self.began = 0.0
        self.ids = itertools.count(1)
        page.route("**/v1/operator/frames/*/calibration-capability",
                   lambda route: route.fulfill(json={"mode": "native_trial"}))
        page.route("**/v1/operator/frames/*/calibration-trials**", self._answer)

    def _saved(self):
        return _saved(self.registry).model_dump(mode="json")

    def _candidate(self):
        self.row.update(candidate_sha256=f"{next(self.ids):064x}", presented_sequence=None,
                        presented_sha256=None, presented_at=None)

    def _present(self):
        if self.shown and self.row["presented_sha256"] != self.row["candidate_sha256"]:
            self.row.update(presented_sequence=self.row["sequence"],
                            presented_sha256=self.row["candidate_sha256"], presented_at=time.time())

    def _open(self, now, calibration, lighting):
        """The Frame's next session, at `calibration` (a draft with its base) and `lighting`, or the
        saved ones; None when the draft's base is not the saved revision."""
        saved = self._saved()
        if calibration is not None and calibration["revision"] != saved["revision"]:
            return None
        start = saved if calibration is None else calibration
        self.row = {"trial_id": f"00000000-0000-4000-8000-{next(self.ids):012d}", "state": "active",
                    "sequence": 1, "calibration": start, "calibration_revision": start["revision"],
                    "lighting": _as_served(lighting or saved_lighting(self.registry).model_dump(mode="json"))}
        self._candidate()
        self.began_with.append(start)
        self.touched = self.began = now
        return self.row

    def state_now(self):
        """The session's state as Central would judge it now."""
        self._lapse(time.monotonic())
        return None if self.row is None else self.row["state"]

    def _lapse(self, now):
        if self.row is not None and self.row["state"] == "active" and (
                now - self.touched > IDLE_SECONDS or now - self.began >= self.window):
            self.row["state"] = "expired"

    def _answer(self, route):
        body = route.request.post_data_json or {}
        operation = body.get("operation", "begin")
        if (operation == "end" and self.hold_end) or (operation == "begin" and self.hold_begin):
            self.held.append(route)  # answered (and applied) by `release`
            return
        if operation == "renew" and self.hold_renew:
            self.renewing.append(route)  # on its way: answered (and applied) by `hand_over`
            return
        self.sent.append(operation)
        self.bodies.append(body)
        now = time.monotonic()
        self._lapse(now)
        refusal = self.fail.pop(operation, None)
        if refusal is not None:
            route.fulfill(status=refusal[0], json={"error": refusal[1]})
            return
        if operation == "begin":
            if self.row is not None and self.row["state"] == "active":
                self.refused_busy += 1
                route.fulfill(status=409, json={"error": "trial_already_active"})
                return
            if self._open(now, body.get("calibration"), body.get("lighting")) is None:
                route.fulfill(status=409, json={"error": "trial_baseline_revision_changed"})
                return
        elif self.row["state"] != "active":
            pass  # a finished session answers as it ended
        elif operation in ("keepalive", "status"):
            if operation == "keepalive":
                self.touched = now  # only `keepalive` (or an edit) keeps the session
            self._present()  # the Pi's next exchange shows the latest change
        elif operation in ("edit", "renew"):
            if body["expected_sequence"] != self.row["sequence"]:
                route.fulfill(status=409, json={"error": "trial_sequence_conflict"})
                return
            if body["calibration"]["revision"] != self.row["calibration_revision"]:
                route.fulfill(status=409, json={"error": "trial_baseline_revision_changed"})
                return
            if operation == "renew":
                ended = self.row
                if self._open(now, body["calibration"], body["lighting"]) is None:
                    self.row = ended
                    route.fulfill(status=409, json={"error": "trial_baseline_revision_changed"})
                    return
                ended["state"] = "ended"
            else:
                self.row.update(sequence=self.row["sequence"] + 1, calibration=body["calibration"],
                                lighting=_as_served(body["lighting"]))
                self._candidate()
                self.touched = now
        elif operation == "save":
            if self.row["presented_sequence"] != self.row["sequence"]:
                route.fulfill(status=409, json={"error": "trial_latest_not_presented"})
                return
            calibration = Calibration.model_validate(self.row["calibration"])
            try:  # Central's Save is a compare-and-set on the draft's base revision
                save_position(self.registry, FRAME, calibration,
                              expected_revision=self.row["calibration_revision"])
            except TrialRefused as error:
                route.fulfill(status=409, json={"error": error.code})
                return
            self.row.update(state="saved", saved_calibration=self._saved(),
                            saved_lighting=saved_lighting(self.registry).model_dump(mode="json"))
        elif operation == "end":
            self.row["state"] = "ended"
        # Central's clock: only the difference between the two is the page's to read.
        served = dict(self.row, touched_at=1000.0 + (self.touched - self.began),
                      hard_expires_at=1000.0 + self.window)
        route.fulfill(json=served)

    def count(self, operation):
        return self.sent.count(operation)

    def release(self):
        """Answer, and apply, every `begin` and `end` held so far."""
        held, self.held, self.hold_begin, self.hold_end = self.held, [], False, False
        for route in held:
            self._answer(route)

    def hand_over(self):
        """Answer, and apply, the `renew` held on its way. It reached Central when it was sent, so the
        time it was held does not count towards the session's idle window."""
        self.hold_renew = False
        self.touched = time.monotonic()
        self._answer(self.renewing.pop())


@pytest.fixture
def sessions(page, registry):
    """The fake Central's session routes on `page`; they end with the server (page_traffic.py)."""
    return FakeSessions(page, registry)


@pytest.fixture
def handovers(page, registry):
    """The fake Central with a short served window, so the page hands over while it is open."""
    return FakeSessions(page, registry, window=SHORT_WINDOW)


def _bar(page):
    return page.get_by_role("group", name="Show on the Display", exact=True)


def _move(page, presses=1):
    """Move the picture `presses` steps of 10 px right on the Position tab; returns its Left field."""
    for _ in range(presses):
        page.get_by_role("button", name="Move right: the picture", exact=True).click()
    return _left_field(page)


def _left(x):
    """The Left field's value for the picture's left edge at `x` pixels."""
    return str(x)


def _left_field(page):
    return page.get_by_label("Left", exact=True)


def _set_visibility(page, state):
    page.evaluate("""(state) => {
        Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
        document.dispatchEvent(new Event("visibilitychange"));
    }""", state)


def test_one_click_on_a_wall_tile_opens_the_frame_page_and_its_position_is_kept_live(page, registry, sessions):
    """Wall -> the Frame's tile -> its page -> Position -> nudge -> Done.

    The session stays open while the tab is shown: the page keeps it (`keepalive`) past the fake
    Central's idle window, so it is never begun again. Done waits for the Pi to show the latest
    change, then saves it through the real Registry; leaving the tab ends the session.

    Mutation: send `status` instead of `keepalive` in liveAdjustment.js -> the session ends at
    the idle window and is begun again -> the `begin` count assertion goes RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        go(page, "wall")
        fake = sessions

        # One click on the tile opens the Frame's page at Overview, named by its own heading.
        page.get_by_role("button", name=f"Frame {FRAME}", exact=True).click()
        expect(frame_heading(page, frame_name(registry, FRAME))).to_be_focused()
        expect(page.get_by_role("heading", level=1)).to_have_count(1)
        assert page.evaluate("location.hash") == f"#/wall/frames/{FRAME}/overview"
        tabs = page.get_by_role("tablist", name="Frame settings", exact=True)
        expect(tabs.get_by_role("tab")).to_have_text(["Overview", "Position", "Lighting", "Picture", "Power", "Hardware"])

        tabs.get_by_role("tab", name="Position", exact=True).click()
        assert page.evaluate("location.hash") == f"#/wall/frames/{FRAME}/position"
        bar = _bar(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        done = bar.get_by_role("button", name="Done", exact=True)
        expect(done).to_be_disabled()  # nothing changed yet
        expect(bar).to_contain_text("No changes to keep.")

        # Nudge the picture 10 px right; the Pi has not shown it yet.
        fake.shown = False
        expect(_move(page)).to_have_value(_left(SAVED_X + 10))
        expect(bar.get_by_role("status")).to_have_text(WAITING)
        expect(done).to_be_disabled()
        expect(bar).to_contain_text("Done is offered once the Frame presents your latest change.")

        fake.shown = True  # the Pi's next exchange shows it
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(done).to_be_enabled()
        # Kept past the idle window, never begun again.
        page.wait_for_timeout(IDLE_SECONDS * 2 * 1000)
        assert fake.count("begin") == 1, fake.sent
        assert fake.count("keepalive") >= 3, fake.sent

        done.click()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_have_text(
            re.compile(r"^Saved at \d\d:\d\d:\d\d\.$"))
        assert _left_x(_saved(registry)) == SAVED_X + 10

        # The next session shows the saved position; leaving the tab (nothing unkept: no
        # question) ends it.
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        assert fake.state_now() == "active"
        ended = fake.count("end")
        tabs.get_by_role("tab", name="Overview", exact=True).click()
        expect(page.get_by_role("dialog")).to_have_count(0)
        deadline = time.monotonic() + 5
        while fake.count("end") == ended and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert fake.count("end") > ended, fake.sent


def test_every_tab_speaks_plain_words(page, registry, sessions):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        for tab in ("overview", "position", "picture", "power", "hardware"):
            frame = open_frame(page, FRAME, tab)
            expect(frame).not_to_contain_text(re.compile(
                r"SDR gain|\bleases?\b|trial|acknowledg|claimed|derived|\bRun\b|\bPanel\b|\bPlayer\b|\blayer\b|"
                r"Surface|enrollment|Unbind", re.I))


def test_a_pi_that_did_not_start_from_photo_wall_says_so_and_offers_no_controls(page, registry):
    """The real server: an enrolled Player with no node admission answers `not_admitted`."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(frame.get_by_role("status")).to_contain_text(
            "This Frame's Node did not start from Photo Wall")
        expect(frame.get_by_role("link", name="Open the Node's page", exact=True)).to_have_attribute(
            "href", re.compile(r"^#/hardware/device-"))
        expect(frame.get_by_role("group", name="Picture position")).to_have_count(0)
        expect(frame.get_by_role("button", name="Done")).to_have_count(0)


def test_an_unbound_frame_is_sent_to_its_hardware_tab(page, registry):
    registry.create_frame(frame_create(FRAME, x_mm=100, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        for tab in ("position", "picture"):
            frame = open_frame(page, FRAME, tab)
            expect(frame.get_by_role("status")).to_have_text(
                "Choose which Node and HDMI port feed this Frame first (Hardware tab).")


def test_hardware_keeps_the_frames_size_apart_from_the_panel_record(page, registry):
    """The Frame's size is a Frame fact, worked out from its Position: it shows under Frame, never
    in the Display the Pi reported when its photo app last started (console DDD §19).

    Mutation: render the Frame's size inside the Node and HDMI port section -> the
    not_to_contain_text assertion goes RED."""
    player_id = _seed(registry, portrait=True)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "hardware")
        expect(frame.get_by_role("region", name="Frame", exact=True)).to_contain_text("480 × 853 pixels, 9:16")
        port = frame.get_by_role("region", name="Node and HDMI port", exact=True)
        expect(port.get_by_role("link", name=re.compile(r" Node, HDMI 1$"))).to_have_attribute(
            "href", re.compile(r"^#/hardware/device-"))
        expect(port).to_contain_text("Fed by: ")
        expect(port).to_contain_text(f"{node_name(registry, player_id)}, HDMI 1")  # the port, not "HDMI-A-1"
        expect(port).not_to_contain_text(OUTPUT)
        expect(port).to_contain_text("Display now: Connected, 1,920 × 1,080")
        expect(port).not_to_contain_text("pixels")
        # Central's own words are under Details.
        port.get_by_role("button", name="Details", exact=True).click()
        expect(port).to_contain_text(
            "Display Host reported Panel connected now")


def test_a_rebound_frame_keeps_its_turn_whatever_its_readiness(page, registry):
    """The turn belongs to the spot on the wall (owner, gate Q3, 2026-10-17): a Frame rebound
    (its Position to check again) still hangs as it did, so its size on screen is its box on the
    screen as it hangs there; hung upright again, the same box is another shape."""
    player_id = _seed(registry, portrait=True, turn=90)
    registry.unbind(FRAME, expected_generation=2, by="console")
    registry.bind(FRAME, node_of(registry, player_id), OUTPUT, expected_generation=3, by="console")
    stored = next(frame for frame in registry.inventory().frames if frame.id == FRAME)
    assert stored.readiness is not Readiness.READY
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        facts = open_frame(page, FRAME, "hardware").get_by_role("region", name="Frame", exact=True)
        expect(facts).to_contain_text("270 × 480 pixels, 9:16")
        registry.turn_frame(FRAME, 0, expected_generation=stored.generation, by="console")
        expect(facts).to_contain_text("480 × 270 pixels, 16:9", timeout=15_000)


# --- The Position editor (render redesign S5): every assertion is on a visible value, word or
# request, never on SVG coordinates (a drag ACTION may use coordinates).


def _fit_sent(sessions):
    """The fit the fake Central last took (what the Node was sent to show)."""
    return sessions.row["calibration"]["fit"]


def _pixels_sent(sessions, screen=(1920, 1080)):
    """The box the fake Central last took, in whole pixels of `screen` (Central's own `place_box`)."""
    return place_box(PositionBox.model_validate(_fit_sent(sessions)).box(), screen)


def _wait_sent(page, sessions, check, screen=(1920, 1080)):
    """Waits until the box the fake Central last took passes `check` (its pixels); returns them."""
    for _ in range(50):
        placed = _pixels_sent(sessions, screen)
        if check(placed):
            return placed
        page.wait_for_timeout(100)
    raise AssertionError(_fit_sent(sessions))


def _drag(page, frame, part, dx, dy=0, steps=6):
    """Drag the drawing's `part` by (dx, dy) page pixels: "Picture" (the box itself, grabbed well
    inside its edges' handles) or a handle by its name ("Right edge", "Bottom-left corner")."""
    editor = frame.get_by_role("group", name="Picture position", exact=True)
    target = (editor.get_by_role("img", name="Picture", exact=True) if part == "Picture"
              else editor.get_by_role("button", name=f"{part}: Picture", exact=True))
    target.scroll_into_view_if_needed()
    box = target.bounding_box()
    x, y = (box["x"] + box["width"] / 3, box["y"] + box["height"] / 3) if part == "Picture" else (
        box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=steps)
    page.mouse.up()


def _values(frame):
    """The four typed values: Left, Top, Width, Height (whole pixels of the screen as it hangs)."""
    return tuple(int(frame.get_by_label(name, exact=True).input_value()) for name in ("Left", "Top", "Width", "Height"))


def _facts(frame):
    return frame.get_by_role("group", name="This Frame", exact=True)


def test_dragging_the_picture_moves_it_and_keeps_its_size(page, registry, sessions):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(_facts(frame)).to_contain_text("960 × 540 pixels, 16:9")
        _drag(page, frame, "Picture", 40, 20)
        expect(_left_field(page)).not_to_have_value(_left(SAVED_X))
        left, top, width, height = _values(frame)
        assert left > SAVED_X and top > 270 and (width, height) == (960, 540), (left, top, width, height)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(bar.get_by_role("button", name="Done", exact=True)).to_be_enabled()
        placed = _wait_sent(page, sessions, lambda placed: placed.x == left)
        assert (placed.y, placed.width, placed.height) == (top, 960, 540), placed
        expect(frame.get_by_role("alert")).to_have_count(0)


def test_dragging_the_right_edge_widens_only_the_width(page, registry, sessions):
    """The left edge, the top and the height stay; only the width grows (BoxEditor's right edge),
    even when the pointer also moves down."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        _drag(page, frame, "Right edge", 40, 30)
        expect(frame.get_by_label("Width", exact=True)).not_to_have_value("960")
        left, top, width, height = _values(frame)
        assert (left, top, height) == (SAVED_X, 270, 540) and width > 960, (left, top, width, height)
        placed = _wait_sent(page, sessions, lambda placed: placed.width == width)
        assert (placed.x, placed.y, placed.height) == (SAVED_X, 270, 540), placed
        expect(_facts(frame)).to_contain_text(f"{width:,} × 540 pixels")


def test_dragging_the_bottom_left_corner_changes_left_and_height_and_keeps_right_and_top(page, registry, sessions):
    """Mutation probe: wire onResize's vertical part to nothing (frame-position.tsx) -> the height
    stays 540 -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        right = SAVED_X + 960
        _drag(page, frame, "Bottom-left corner", -20, 20)
        expect(_left_field(page)).not_to_have_value(_left(SAVED_X))
        expect(frame.get_by_label("Height", exact=True)).not_to_have_value("540")
        left, top, width, height = _values(frame)
        assert left < SAVED_X and left + width == right and top == 270 and height > 540, (left, top, width, height)
        placed = _wait_sent(page, sessions, lambda placed: placed.height == height)
        assert (placed.x, placed.x + placed.width, placed.y) == (left, right, 270), placed


def test_the_arrows_set_to_size_change_width_and_height_by_the_step(page, registry, sessions):
    """Width and height set apart step by step: with the arrows on Size, Wider adds a step to the
    width and Taller to the height; the top-left stays. Mutation probe: send Size's arrows to the
    move -> Left changes and the width stays 960 -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        frame.get_by_role("radio", name="Size", exact=True).click()
        frame.get_by_role("button", name="Wider: the picture", exact=True).click()
        frame.get_by_role("button", name="Taller: the picture", exact=True).click()
        expect(frame.get_by_label("Height", exact=True)).to_have_value("550")
        assert _values(frame) == (SAVED_X, 270, 970, 550)
        frame.get_by_role("button", name="Narrower: the picture", exact=True).click()
        expect(frame.get_by_label("Width", exact=True)).to_have_value("960")
        placed = _wait_sent(page, sessions, lambda placed: (placed.width, placed.height) == (960, 550))
        assert (placed.x, placed.y) == (SAVED_X, 270), placed


def _corner_sizes(editor):
    """Each shown corner handle's pointer area, (width, height) in CSS pixels."""
    sizes = []
    for corner in ("Top-left", "Top-right", "Bottom-right", "Bottom-left"):
        area = editor.get_by_role("button", name=f"{corner} corner: Picture", exact=True).bounding_box()
        sizes.append((area["width"], area["height"]))
    return sizes


def test_on_a_phone_every_handle_takes_a_fingers_44_pixels(page, registry, sessions):
    """Design language §2: on a 390 px phone the drawing is shown smaller than its own size, yet each
    corner's pointer area is 44 CSS pixels across (reaching into the box at most a quarter of it).
    Mutation probe: size the pointer areas in drawing units (box-editor.tsx `hit` = HIT_CSS) -> a
    corner takes about 30 CSS pixels -> RED."""
    _seed(registry)
    page.set_viewport_size({"width": 390, "height": 844})
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        editor = frame.get_by_role("group", name="Picture position", exact=True)
        assert editor.bounding_box()["width"] < 400
        for width, height in _corner_sizes(editor):
            assert width >= 43.5 and height >= 43.5, _corner_sizes(editor)
        # The help folds under the drawing on a phone, so the drawing comes first.
        expect(frame.get_by_role("button", name="How to move and size it", exact=True)).to_be_visible()


def test_on_a_phone_a_small_turned_box_keeps_its_corners_only_and_moves_from_its_middle(
        page, registry, sessions):
    """The turned 9:16 Frame a quarter of its screen wide (270 x 480 pixels) is too small on a phone
    for eight handles: only its corners take the pointer, and a press in its middle moves it (its
    size kept). Mutation probes: keep all eight handles (box-editor.tsx `compact` false) -> an edge
    handle is there -> RED; let the corners reach a whole pointer area into the box (`inward` =
    hit * 2, no quarter limit) -> the press lands on a corner and resizes -> RED."""
    _seed(registry, portrait=True, turn=90)
    page.set_viewport_size({"width": 390, "height": 844})
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        editor = frame.get_by_role("group", name="Picture position", exact=True)
        expect(editor.get_by_role("button", name="Right edge: Picture", exact=True)).to_have_count(0)
        for width, height in _corner_sizes(editor):
            assert width >= 22 and height >= 22, _corner_sizes(editor)
        left, top, width, height = _values(frame)
        editor.evaluate("node => node.scrollIntoView({ block: 'center' })")      # clear of the fixed bottom bar
        picture = editor.get_by_role("img", name="Picture", exact=True).bounding_box()
        x, y = picture["x"] + picture["width"] / 2, picture["y"] + picture["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y + 30, steps=6)
        page.mouse.up()
        expect(frame.get_by_label("Top", exact=True)).not_to_have_value(str(top))
        moved = _values(frame)
        assert (moved[0], moved[2], moved[3]) == (left, width, height) and moved[1] > top, moved


def test_a_typed_width_and_height_save_a_square_frame(page, registry, sessions):
    """Width and height are set independently: 800 x 800 on the 1,920 x 1,080 screen is a square
    Frame, said in its pixels and shape, and Done keeps exactly that box."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(frame).to_contain_text("In pixels of the 1,920 × 1,080 screen as it hangs")
        frame.get_by_label("Width", exact=True).fill("800")
        frame.get_by_label("Height", exact=True).fill("800")
        expect(_facts(frame)).to_contain_text("800 × 800 pixels, 1:1")
        _wait_sent(page, sessions, lambda placed: (placed.width, placed.height) == (800, 800))
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        saved = place_box(_saved(registry).fit.box(), (1920, 1080))
        assert (saved.x, saved.y, saved.width, saved.height) == (SAVED_X, 270, 800, 800), saved


def test_a_move_stops_at_the_screens_edge_and_nothing_is_refused(page, registry, sessions):
    """A box always lies on its screen: two 50 px steps reach the left edge and a third stays there;
    a typed left edge that would run the box past the right edge puts it flush with that edge.
    Nothing is refused and nothing says so."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        frame.get_by_role("radio", name="50 px", exact=True).click()
        left = frame.get_by_role("button", name="Move left: the picture", exact=True)
        for _ in range(3):
            left.click()
        expect(_left_field(page)).to_have_value(_left(0))
        _wait_sent(page, sessions, lambda placed: placed.x == 0)
        _left_field(page).fill("1500")
        expect(_left_field(page)).to_have_value(_left(1920 - 960))
        placed = _wait_sent(page, sessions, lambda placed: placed.x == 1920 - 960)
        assert (placed.y, placed.width, placed.height) == (270, 960, 540), placed
        expect(frame.get_by_role("alert")).to_have_count(0)
        expect(_bar(page)).not_to_contain_text("refused")


def test_fill_the_screen_saves_the_whole_screen(page, registry, sessions):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        frame.get_by_role("button", name="Fill the screen", exact=True).click()
        expect(frame.get_by_label("Width", exact=True)).to_have_value("1920")
        expect(frame.get_by_label("Height", exact=True)).to_have_value("1080")
        _wait_sent(page, sessions, lambda placed: (placed.width, placed.height) == (1920, 1080))
        assert _fit_sent(sessions) == {"mode": "box", "left": 0, "top": 0, "width": 1, "height": 1}
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        assert _saved(registry).fit == PositionBox()


def test_the_frames_physical_size_is_its_share_of_the_displays_own_size(page, registry, sessions):
    """The Display states 950 x 540 mm (its EDID, on the display line's Output report): the whole
    screen is 95 x 54 cm, half its width and height 48 x 27 cm."""
    player = enroll_pi(registry, "pi-frame-size")
    registry.create_frame(frame_create(FRAME, x_mm=100, y_mm=100), by="console")
    registry.bind(FRAME, node_of(registry, player), OUTPUT, expected_generation=0, by="console")
    report = OutputReport(OUTPUT, True, NO_SERIAL, MODE, (), None, None, None, None, (950, 540))
    with ThreadPoolExecutor(1) as pool:  # the report's commit runs its own event loop, off Playwright's
        pool.submit(_report, registry, "pi-frame-size", OUTPUT, NO_SERIAL, data=encode_output_report(report)).result()
    save_position(registry, FRAME)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        facts = _facts(frame)
        # The Position tab says both sizes in the Hardware tab's words (one FrameSizeFacts).
        expect(facts).to_contain_text("Size on screen: 1,920 × 1,080 pixels, 16:9")
        expect(facts).to_contain_text("Size on the wall: 95 × 54 cm")
        frame.get_by_label("Width", exact=True).fill("960")
        frame.get_by_label("Height", exact=True).fill("540")
        expect(facts).to_contain_text("960 × 540 pixels, 16:9")
        expect(facts).to_contain_text("Size on the wall: 48 × 27 cm")
        expect(facts).not_to_contain_text(" in across")


def test_a_frame_turned_a_quarter_draws_a_portrait_screen_and_its_draft_is_in_fractions_of_it(
        page, registry, sessions):
    """A Frame on a 1920 x 1080 Output hung top to the right: the screen as it hangs is 1080 x 1920,
    so a 10 px step across is 10/1080 of its width, and Fill the screen is its whole width and height."""
    identity, _key, _request = enroll(registry, count=1, device_id=DEVICE)
    registry.create_frame(frame_create(FRAME, x_mm=100, y_mm=100), by="console")
    registry.bind(FRAME, node_of(registry, identity["player_id"]), OUTPUT, expected_generation=0, by="console")
    generation = next(frame for frame in registry.inventory().frames if frame.id == FRAME).generation
    registry.turn_frame(FRAME, 90, expected_generation=generation, by="console")
    save_position(registry, FRAME, Calibration(fit=_centred(0.5, 9 / 16, (1080, 1920))), expected_revision=1)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        expect(frame).to_contain_text("This screen hangs with its top to the right.")
        expect(frame.get_by_role("link", name="Change it on the Hardware tab", exact=True)).to_have_attribute(
            "href", f"#/wall/frames/{FRAME}/hardware")
        editor = frame.get_by_role("group", name="Picture position", exact=True)
        box = editor.bounding_box()
        assert box["height"] > box["width"], box
        expect(frame).to_contain_text("In pixels of the 1,080 × 1,920 screen as it hangs")
        assert _values(frame) == (270, 480, 540, 960)
        expect(_facts(frame)).to_contain_text("540 × 960 pixels, 9:16")

        _move(page)
        expect(_left_field(page)).to_have_value("280")
        placed = _wait_sent(page, sessions, lambda placed: placed.x == 280, screen=(1080, 1920))
        assert (placed.y, placed.width, placed.height) == (480, 540, 960), placed
        frame.get_by_role("button", name="Fill the screen", exact=True).click()
        expect(frame.get_by_label("Width", exact=True)).to_have_value("1080")
        expect(frame.get_by_label("Height", exact=True)).to_have_value("1920")
        _wait_sent(page, sessions, lambda placed: (placed.width, placed.height) == (1080, 1920), screen=(1080, 1920))


def test_a_refresh_never_overwrites_the_draft(page, registry, sessions):
    """Two planes: the draft is the operator's; a refresh replaces the snapshot, never it.

    Mutation: have useDraft re-seed from the saved position on refresh -> the picture jumps
    to ELSEWHERE_X after the read -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        left = _move(page, 4)  # its left edge 100 -> 140 px
        expect(left).to_have_value(_left(140))

        # The saved position moves underneath the open draft (a save from elsewhere).
        _save_elsewhere(registry)
        read_again(page)
        expect(left).to_have_value(_left(140))
        # Revert returns to the saved position as refreshed: the refresh was real.
        _bar(page).get_by_role("button", name="Revert", exact=True).click()
        expect(left).to_have_value(_left(ELSEWHERE_X))


def test_a_change_made_before_the_session_answers_is_shown_and_sent_once(page, registry, sessions):
    """A slow Central: the picture is moved while `begin` is on its way. The session starts at the
    saved Position, so the draft differs from it once, is sent once, and is then Presented.

    Mutation: a session served without its lighting -> the draft never equals it, the page sends the
    same change twice a second, and it is never Presented -> RED."""
    _seed(registry)
    sessions.hold_begin = True
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        _move(page)  # its left edge 100 -> 110 px
        deadline = time.monotonic() + 5
        while not sessions.held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert sessions.held
        sessions.release()
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        assert _left_x(sessions.row["calibration"]) == 110
        assert sessions.count("edit") == 1


def test_a_stale_done_is_refused_and_keeps_the_other_save(page, registry, sessions):
    """Done is a compare-and-set on the draft's base: a save made elsewhere meanwhile wins, the
    page says so, and Revert loads it and carries on."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        left = _move(page)  # its left edge 100 -> 110 px
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)

        _save_elsewhere(registry)
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(frame.get_by_role("alert")).to_contain_text(OVERTAKEN)
        assert _left_x(_saved(registry)) == ELSEWHERE_X

        frame.get_by_role("alert").get_by_role("button", name="Revert", exact=True).click()
        expect(left).to_have_value(_left(ELSEWHERE_X))
        expect(frame.get_by_role("alert")).to_have_count(0)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)


# --- The draft outlives its sessions, with its base: one class fix (liveAdjustment.js, Central's
# `renew` and `begin` with a draft) for every way a session ends while the draft is unkept.
# Each test is RED with the draft's base taken from the session instead of the draft (the
# defect reproduced in review), GREEN with it.


def test_a_draft_resumed_after_the_page_was_hidden_never_overwrites_a_save_made_meanwhile(
        page, registry, sessions):
    """Hidden: the session ends at once and the Display shows the saved values. Shown again:
    the page begins with the draft and its base, and Central refuses it because someone saved
    meanwhile, so the other save is never overwritten.

    Mutation (the reviewed defect): begin at the saved calibration and send the session's
    revision with the draft -> the draft is re-based on the other save and Done overwrites it
    -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        _move(page)  # 100 -> 110 px
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(bar.get_by_role("button", name="Done", exact=True)).to_be_enabled()

        _set_visibility(page, "hidden")
        deadline = time.monotonic() + 5
        while sessions.state_now() == "active" and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        assert sessions.state_now() == "ended", sessions.sent
        _save_elsewhere(registry)
        _set_visibility(page, "visible")

        expect(frame.get_by_role("alert")).to_contain_text(OVERTAKEN)
        expect(bar.get_by_role("button", name="Done", exact=True)).to_be_disabled()
        page.wait_for_timeout(1000)
        assert _left_x(_saved(registry)) == ELSEWHERE_X
        assert sessions.bodies[sessions.sent.index("begin", 1)]["calibration"]["revision"] == 2


def test_a_handover_carries_the_draft_and_never_overwrites_a_save_made_meanwhile(page, registry, handovers):
    """A handover before the hard deadline (`renew`) carries the draft and its base: after a
    save elsewhere, Central refuses it, the page says so and the other save stands.

    Mutation (the reviewed defect): hand over by ending the session and beginning the next at
    the saved calibration -> the draft is re-based on the other save and Done overwrites it
    -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        _move(page)  # 100 -> 110 px
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)

        _save_elsewhere(registry)
        expect(frame.get_by_role("alert")).to_contain_text(OVERTAKEN)
        expect(bar.get_by_role("button", name="Done", exact=True)).to_be_disabled()
        page.wait_for_timeout(1000)
        assert _left_x(_saved(registry)) == ELSEWHERE_X


def test_the_session_is_handed_over_with_the_draft_while_the_tab_stays_open(page, registry, handovers):
    """The served window is SHORT_WINDOW, so the page hands the session over about every
    second: by `renew`, never by ending it and beginning another, and every session after the
    first begins at the draft. The Display never shows the saved values in between, Done stays
    available and saves the draft.

    Mutation: never hand over (`left < RENEW_BEFORE_S` -> false) -> no `renew` and the session
    reaches its hard deadline -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        bar = _bar(page)
        _move(page)  # 100 -> 110 px
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        page.wait_for_timeout(4000)
        sent = list(handovers.sent)
        assert sent.count("renew") >= 2, sent
        assert sent.count("begin") == 1 and "end" not in sent, sent
        drafts = [_left_x(began) for began in handovers.began_with[1:]]
        assert drafts and all(x == SAVED_X + 10 for x in drafts[1:]), drafts
        assert handovers.state_now() == "active"
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        assert _left_x(_saved(registry)) == SAVED_X + 10


def _done_while_handing_over(page, handovers):
    """Move the picture, then press Done, still offered, while the page's `renew` is on its way."""
    bar = _bar(page)
    _move(page)  # 100 -> 110 px
    expect(bar.get_by_role("status")).to_have_text(PRESENTED)
    handovers.hold_renew = True
    deadline = time.monotonic() + 5
    while not handovers.renewing:
        assert time.monotonic() < deadline, "the page did not hand over"
        page.wait_for_timeout(20)
    bar.get_by_role("button", name="Done", exact=True).click()


def test_done_pressed_while_the_session_is_handed_over_is_kept(page, registry, handovers):
    """The next session is not shown yet when Done's turn comes: Done waits for it, and one press saves.

    Mutation: send `save` at once -> Central refuses it (trial_latest_not_presented), the press is
    lost -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        _done_while_handing_over(page, handovers)
        handovers.hand_over()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        assert _left_x(_saved(registry)) == SAVED_X + 10
        assert handovers.count("save") == 1


def test_done_gives_up_waiting_for_a_frame_that_never_shows_the_change(page, registry, handovers):
    """The Node went silent during the handover: Done's wait ends, Central's refusal is said, nothing
    is saved, and Revert is offered again (mutation: wait without an end -> RED)."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        _done_while_handing_over(page, handovers)
        handovers.shown = False
        handovers.hand_over()
        expect(frame.get_by_role("alert")).to_contain_text(NOT_SHOWN, timeout=10_000)
        assert handovers.count("save") == 1
        assert _left_x(_saved(registry)) == SAVED_X
        expect(_bar(page).get_by_role("button", name="Revert", exact=True)).to_be_enabled()


def test_an_edit_made_while_done_waits_is_not_saved_by_that_done(page, registry, handovers):
    """Done keeps only what it was pressed on: an edit made while it waits cancels it, stays in the
    draft, and is kept by its own Done (mutation: the wait sends the edit and saves it -> RED)."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        _done_while_handing_over(page, handovers)
        handovers.shown = False
        handovers.hand_over()
        left = _move(page)  # 110 -> 120 px, while Done waits
        handovers.shown = True
        bar = _bar(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(bar.get_by_role("button", name="Done", exact=True)).to_be_enabled()
        expect(left).to_have_value(_left(SAVED_X + 20))
        assert handovers.count("save") == 0
        assert _left_x(_saved(registry)) == SAVED_X
        bar.get_by_role("button", name="Done", exact=True).click()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        assert _left_x(_saved(registry)) == SAVED_X + 20


def test_done_waits_through_a_request_that_fails_in_passing(page, registry, handovers):
    """One keepalive fails while Done waits: it asks again, and the one press saves (mutation: give up
    on the first failure -> RED)."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        _done_while_handing_over(page, handovers)
        handovers.fail["keepalive"] = (503, "unavailable")
        handovers.hand_over()
        expect(page.get_by_role("status").filter(has_text="Saved at")).to_be_visible()
        assert "keepalive" not in handovers.fail
        assert _left_x(_saved(registry)) == SAVED_X + 10


def test_done_says_so_when_the_session_ends_while_it_waits(page, registry, handovers):
    """The Node's link drops while Done waits and Central ends the session: the page says nothing was
    kept, and the draft stays (mutation: return without a word -> RED)."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        _done_while_handing_over(page, handovers)
        handovers.shown = False
        handovers.hand_over()
        handovers.row["state"] = "invalidated"
        expect(frame.get_by_role("alert")).to_contain_text(NOT_SHOWN)
        expect(_left_field(page)).to_have_value(_left(SAVED_X + 10))
        assert handovers.count("save") == 0
        assert _left_x(_saved(registry)) == SAVED_X


def test_a_closed_page_stops_keeping_its_session_and_it_ends_within_the_idle_window(page, registry, sessions):
    """Closing the console (here: the browser tab goes elsewhere) stops the keepalives, and
    Central ends the session within its idle window: the Display goes back to the saved values
    by itself."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        assert sessions.state_now() == "active"
        page.goto("about:blank")
        after = len(sessions.sent)
        page.wait_for_timeout(IDLE_SECONDS * 2 * 1000)
        assert sessions.sent[after:] == []
        assert sessions.state_now() in ("expired", "ended")


def test_done_and_revert_never_flicker_while_the_session_is_kept(page, registry, sessions):
    """The loop's own requests (keepalive twice a second) never disable Done or Revert: only
    the operator's Done or Revert does."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        bar = _bar(page)
        _move(page)
        done = bar.get_by_role("button", name="Done", exact=True)
        expect(done).to_be_enabled()
        changes = page.evaluate("""() => new Promise((resolve) => {
            const bar = document.querySelector('[role="group"][aria-label="Show on the Display"]');
            const buttons = [...bar.querySelectorAll("button")];
            let count = 0;
            const watch = new MutationObserver((records) => { count += records.length; });
            buttons.forEach((button) => watch.observe(button, { attributes: true, attributeFilter: ["disabled"] }));
            setTimeout(() => { watch.disconnect(); resolve(count); }, 2000);
        })""")
        assert changes == 0
        assert sessions.count("keepalive") >= 3


def test_a_passing_refusal_keeps_the_session_and_clears_itself(page, registry, sessions):
    """A refusal that passes (the Pi was briefly away) is shown while the page keeps the session
    and keeps trying, and goes away once Central answers again: the session never lapses.

    The alert lives one keepalive tick (TICK_MS, 500 ms), no longer than Playwright's poll, so
    each alert is recorded as the page inserts it and the test reads the record."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        frame.evaluate("""section => {
            window.alerts = [];
            new MutationObserver(() => section.querySelectorAll('[role="alert"]').forEach((alert) => {
                if (!window.alerts.includes(alert.textContent)) window.alerts.push(alert.textContent);
            })).observe(section, { subtree: true, childList: true, characterData: true });
        }""")
        sessions.fail["keepalive"] = (409, "trial_display_unavailable")
        page.wait_for_function("text => window.alerts.some((alert) => alert.includes(text))",
                               arg="This Frame can't be reached. Photo Wall keeps trying.", timeout=5_000)
        expect(frame.get_by_role("alert")).to_have_count(0)
        page.wait_for_timeout(IDLE_SECONDS * 2 * 1000)
        assert sessions.count("begin") == 1, sessions.sent
        assert sessions.state_now() == "active"


def test_leaving_the_tab_with_changes_asks_keep_or_revert(page, registry, sessions):
    """LeaveGuard: another tab with changes not kept asks first. Stay stays; Revert undoes
    them and goes; Keep saves them (once the Pi presents them) and goes."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        tabs = page.get_by_role("tablist", name="Frame settings", exact=True)
        _move(page)
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)

        tabs.get_by_role("tab", name="Overview", exact=True).click()
        dialog = page.get_by_role("dialog", name="Keep your changes?")
        dialog.get_by_role("button", name="Stay", exact=True).click()
        expect(dialog).to_have_count(0)
        assert page.evaluate("location.hash").endswith("/position")

        tabs.get_by_role("tab", name="Overview", exact=True).click()
        dialog.get_by_role("button", name="Revert", exact=True).click()
        expect(page.get_by_role("region", name="Now", exact=True)).to_be_visible()
        assert _left_x(_saved(registry)) == SAVED_X

        tabs.get_by_role("tab", name="Position", exact=True).click()
        expect(_move(page, 2)).to_have_value(_left(SAVED_X + 20))
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        tabs.get_by_role("tab", name="Hardware", exact=True).click()
        dialog.get_by_role("button", name="Keep", exact=True).click()
        expect(page.get_by_role("region", name="Frame", exact=True)).to_be_visible()
        assert _left_x(_saved(registry)) == SAVED_X + 20


def test_leaving_the_page_with_changes_says_they_were_reverted_on_return(page, registry, sessions):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        _move(page)
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        visit(page, "#/wall")
        expect(page.get_by_role("button", name=f"Frame {FRAME}", exact=True)).to_be_visible()
        open_frame(page, FRAME, "position")
        expect(page.get_by_role("status").filter(has_text="Your unsaved changes were reverted at")).to_have_text(
            re.compile(r"reverted at \d\d:\d\d:\d\d because you left this Frame's page\.$"))
        expect(_left_field(page)).to_have_value(_left(SAVED_X))
        assert _left_x(_saved(registry)) == SAVED_X


@pytest.mark.parametrize("scheme", ["dark", "light"])
def test_the_position_tab_fits_a_phone(page, registry, sessions, scheme):
    """At a phone's width the Position tab scrolls only up and down, its bar stays in reach."""
    _seed(registry)
    page.set_viewport_size({"width": 390, "height": 844})
    page.emulate_media(color_scheme=scheme)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        expect(_bar(page).get_by_role("button", name="Done", exact=True)).to_be_in_viewport()


@pytest.mark.parametrize("how", ["revert", "tab"])
def test_a_revert_or_a_quick_return_never_races_its_own_end(page, registry, sessions, how):
    """Revert (or leaving the tab and coming straight back) ends the session; the next session
    is begun only once that end is answered, so the page never reads its own session as someone
    else's. The fake holds the `end` unanswered for a while, as a slow network would.

    Mutation: begin without waiting for this page's own end -> Central refuses the begin
    (`trial_already_active`) and the page says someone else is adjusting -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        open_frame(page, FRAME, "position")
        bar = _bar(page)
        tabs = page.get_by_role("tablist", name="Frame settings", exact=True)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        sessions.hold_end = True
        if how == "revert":
            _move(page)
            expect(bar.get_by_role("status")).to_have_text(PRESENTED)
            bar.get_by_role("button", name="Revert", exact=True).click()
        else:
            tabs.get_by_role("tab", name="Overview", exact=True).click()
            tabs.get_by_role("tab", name="Position", exact=True).click()
            bar = _bar(page)
        page.wait_for_timeout(1500)  # long enough for a begin that did not wait
        assert sessions.refused_busy == 0, sessions.sent
        sessions.release()
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(page.get_by_text("Someone else is adjusting this Frame")).to_have_count(0)
        assert sessions.refused_busy == 0, sessions.sent
        assert sessions.state_now() == "active"


# React draws a state change made after an awaited answer in a later task, which its scheduler queues
# through a MessageChannel; a timer of the page's own may run first. This holds those tasks back until
# they are let go, so a test can put the live adjustment's timer in that gap every time, not once in a
# hundred slow runs. What is drawn in answer to a click itself is not held.
HOLD_DRAWING = """() => {
    const post = MessagePort.prototype.postMessage;
    const held = [];
    MessagePort.prototype.postMessage = function (...message) { held.push(() => post.apply(this, message)); };
    window.drawAgain = () => {
        MessagePort.prototype.postMessage = post;
        held.forEach((send) => send());
        return held.length;
    };
}"""


def hold_drawing(page):
    """Nothing an answer changes is drawn until `draw_again` (HOLD_DRAWING)."""
    page.evaluate(HOLD_DRAWING)


def draw_again(page):
    assert page.evaluate("window.drawAgain()") > 0  # a draw was held, so the page's timer did run before it


def request_after(page, fake, operation):
    """The request the page sends right after its first `operation`, as (operation, body), once sent."""
    deadline = time.monotonic() + 5
    while operation not in fake.sent[:-1] and time.monotonic() < deadline:
        page.wait_for_timeout(50)
    assert operation in fake.sent[:-1], fake.sent
    after = fake.sent.index(operation) + 1
    return fake.sent[after], fake.bodies[after]


@pytest.mark.parametrize("how", ["Done", "Revert"])
def test_the_session_after_a_done_or_a_revert_begins_at_the_saved_position_even_before_the_page_draws_it(
        page, registry, sessions, how):
    """Done and Revert leave no change to keep, and the next session begins from that at once, though
    the page has not drawn it yet. CI saw the page begin with the draft just kept and the revision
    before the Save: Central refused it, and the page said someone else had saved.

    Mutation: let the live adjustment's timer read the draft as last drawn (liveAdjustment.js
    `readDraft`) -> the begin carries the old draft -> RED."""
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        frame = open_frame(page, FRAME, "position")
        bar = _bar(page)
        _move(page)
        expect(bar.get_by_role("status")).to_have_text(PRESENTED)

        hold_drawing(page)
        bar.get_by_role("button", name=how, exact=True).click()
        # At the saved position: a begin with no draft.
        assert request_after(page, sessions, "save" if how == "Done" else "end") == ("begin", {})
        draw_again(page)

        expect(bar.get_by_role("status")).to_have_text(PRESENTED)
        expect(frame.get_by_role("alert")).to_have_count(0)
        expect(bar).to_contain_text("No changes to keep.")
        assert _left_x(_saved(registry)) == (SAVED_X + 10 if how == "Done" else SAVED_X)


def test_the_side_rail_stays_put_and_the_tabs_never_wrap(page, registry, sessions):
    """Desktop: the section rail sits at the same height on every tab, however tall the tab.
    Phone: the tabs are one row that scrolls sideways."""
    _seed(registry)
    page.set_viewport_size({"width": 1440, "height": 900})
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        rail = page.get_by_role("navigation", name="Sections", exact=True)
        tops = {}
        for tab in ("overview", "position", "picture", "hardware"):
            open_frame(page, FRAME, tab)
            if tab == "position":
                expect(_bar(page).get_by_role("status")).to_have_text(PRESENTED)
            tops[tab] = rail.bounding_box()["y"]
        assert len(set(tops.values())) == 1, tops

        page.set_viewport_size({"width": 320, "height": 700})
        tabs = page.get_by_role("tablist", name="Frame settings", exact=True)
        rows = {round(tabs.get_by_role("tab", name=name, exact=True).bounding_box()["y"])
                for name in ("Overview", "Position", "Lighting", "Picture", "Power", "Hardware")}
        assert len(rows) == 1, rows
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
