"""The live map in a real browser (roadmap 3b-ii; decision 0039; settings catalogue #106): each Home tile, and the
Frame page's header, show what the Frame's Node states it presents, from Central's own origin.

Real Chromium against the production create_app (the operator browser harness). What a Node presents goes through
Central's real link store, as the Player line's Frame reports (home_house.py `photo_on`, `presents`); Central serves
it on Home's document and tells the console of the change on Home's changes stream. The one thing faked is the
thumbnail's bytes: the browser's request for Central's thumbnail path is answered here with a small picture (the
harness has no media worker), and every request that leaves for another origin fails the test.

- A presented photo's picture comes from Central's thumbnail path of that photo, never from another origin.
- After Skip, the tile keeps its photo with "Sent, waiting for the Frame" until the Node states the next one, then
  shows it with "Presented" within 2 s of the statement (the changes stream; the 5 s read alone would miss it).
- The old picture stays until the new one has loaded: never a blank tile between two photos.
- Can't tell: a dashed shape, no photo; Resting: the solid shape; setup: no picture; a picture Central does not give:
  "Photo not available".
- At 390 px: no sideways scroll, tiles two across, each picture above its words, sized before it loads.
- The Frame page's header shows the presented photo, named, with since when.

Mutation probes: build the address from `photo.asset_id` -> the origin test fails (it waits for the presented
photo, the plan's is another); stop `watchHome` from asking a read -> the 2 s test fails; swap `src` before the
image decodes -> the old-picture test fails; draw the last photo for Can't tell -> the empty-shape test fails; give
the picture a fixed width -> the phone test fails; read `photo` in the header -> the header test fails; keep the
loaded picture through a null address (`useLoadedSrc`) -> the gap test fails; open the stream only once (no reopen
after a refused reconnect, `watchHome`) -> the reopen test fails; no retry after a 503 -> the busy-thumbnail test
fails.
"""

import io
import os
import re
import time
from urllib.parse import quote, urlsplit

import pytest
from home_house import home_server
from operator_harness import (
    assert_fits_width,
    drive_poll,
    home_stream_settled,
    pause_page_clock,
    sign_in,
)
from PIL import Image
from playwright.sync_api import expect

from central.home_routes import HOME_CHANGES as CHANGES
from contracts.node_output import Power, PowerResult

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

WALL = "Wall 1"                     # Central's name for the one wall a new house has
SOON = 15_000                       # ms: what does not ride the changes stream is read every 5 s
PROMPT = 2_000                      # ms: the tile changes within about 2 s of the Node's statement (roadmap 3b-ii)
TIME = r"\d\d:\d\d(:\d\d)?"
THUMBNAILS = "/v1/operator/library/thumbnails/"
RETRY_AFTER = 1                     # s: a busy thumbnail's Retry-After, as Central answers it while it fetches
REOPEN_MS = 1000                    # how soon a refused changes stream is opened again at first (homeApi.js HOME_REOPEN_MS)


def _picture() -> bytes:
    """A small JPEG, the shape of Central's thumbnail."""
    out = io.BytesIO()
    Image.new("RGB", (250, 166), (120, 140, 170)).save(out, "JPEG")
    return out.getvalue()


PICTURE = _picture()
# Central's thumbnail answer's headers: like every operator answer, never stored by the browser.
SERVED = {"Cache-Control": "no-store", "Cross-Origin-Resource-Policy": "same-origin"}


class Origin:
    """Every request the page makes: those to Central's own origin go on, but its thumbnails, answered here (`held`
    ones wait for `release`, `missing` ones are 404); any to another origin is refused and recorded."""

    def __init__(self, page, origin: str) -> None:
        self.origin = urlsplit(origin).netloc
        self.foreign: list[str] = []
        self.thumbnails: list[str] = []
        self.held: dict[str, list] = {}
        self.holding: set[str] = set()
        self.missing: set[str] = set()
        self.busy: dict[str, int] = {}          # how many more asks of a photo answer 503 (Central fetching it)
        page.route("**/*", self._route)

    def _route(self, route) -> None:
        url = urlsplit(route.request.url)
        if url.scheme in ("data", "blob"):
            route.continue_()
        elif url.netloc != self.origin:
            self.foreign.append(route.request.url)
            route.abort()
        elif url.path.startswith(THUMBNAILS):
            asset = url.path.removeprefix(THUMBNAILS)
            self.thumbnails.append(asset)
            if asset in self.holding:
                self.held.setdefault(asset, []).append(route)
            elif asset in self.missing:
                route.fulfill(status=404, json={"error": "thumbnail_not_found"})
            elif self.busy.get(asset, 0) > 0:
                self.busy[asset] -= 1
                route.fulfill(status=503, json={"error": "thumbnail_busy"}, headers={"Retry-After": str(RETRY_AFTER)})
            else:
                route.fulfill(status=200, content_type="image/jpeg", body=PICTURE, headers=SERVED)
        else:
            route.continue_()

    def release(self, asset: str) -> None:
        self.holding.discard(asset)
        for route in self.held.pop(asset, []):
            route.fulfill(status=200, content_type="image/jpeg", body=PICTURE, headers=SERVED)


def _tile(page, name):
    return page.get_by_role("region", name=WALL, exact=True).get_by_role("group", name=name, exact=True)


def _drawn(scope, asset: str):
    """The picture of the photo `asset` drawn in `scope` (FrameTile marks its image with the photo's id)."""
    return scope.locator(f'image[data-key="{asset}"]')


def _ask(page, name, words, timeout=SOON):
    expect(_tile(page, name).get_by_role("status")).to_contain_text(words, timeout=timeout)


def _painted(page):
    """Once the page has drawn two frames since now: what a render begun before it would show is on screen."""
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")


def _open_home(page, origin):
    sign_in(page, origin)
    expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()


def _skip(page, name):
    _tile(page, name).get_by_role("button", name=f"More actions for {name}", exact=True).click()
    page.get_by_role("menuitem", name="Skip this photo", exact=True).click()


def _hall(house):
    """Hall's Node presenting the photo "one" (after "zero", so it has photos to go on with)."""
    house.hub()
    pi = house.pi("10000000aaaa0001", ("hall", "Hall"))
    house.shows(pi)
    house.photo_on(pi, "hall", "zero")
    house.photo_on(pi, "hall", "one")
    return pi


def test_each_tile_shows_what_its_node_presents_from_centrals_origin(page, registry):
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        # Central's plan already holds the next photo; the Node still presents "one": the tile follows the Node.
        house.photo_on(pi, "hall", "two", presented=False)
        seen = Origin(page, origin)
        _open_home(page, origin)
        one = house.asset_of("one")
        expect(_drawn(_tile(page, "Hall"), one)).to_have_count(1, timeout=SOON)
        expect(_drawn(_tile(page, "Hall"), house.asset_of("two"))).to_have_count(0)
        assert quote(one, safe="") in seen.thumbnails
        assert quote(house.asset_of("two"), safe="") not in seen.thumbnails
        assert seen.foreign == []


def test_after_a_skip_the_tile_changes_within_two_seconds_of_the_statement(page, registry):
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        seen = Origin(page, origin)
        page.clock.install(time=registry.clock.utc())      # paused below, once the menu has done its part
        with home_stream_settled(page):
            _open_home(page, origin)
        tile = _tile(page, "Hall")
        one = house.asset_of("one")
        expect(_drawn(tile, one)).to_have_count(1, timeout=SOON)
        _skip(page, "Hall")
        _ask(page, "Hall", "Sent, waiting for the Frame")
        page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 1)    # the 5 s read runs when the test runs it
        # The next photo offered: Central's plan has it, the Node has not presented it.
        assignment = house.photo_on(pi, "hall", "two", presented=False)
        two = house.asset_of("two")
        drive_poll(page)                                    # a 5 s read: the Node's photo, still waiting
        expect(_drawn(tile, one)).to_have_count(1)
        _ask(page, "Hall", "Sent, waiting for the Frame", timeout=0)
        house.presents(pi, "hall", "two", assignment=assignment)    # the Node states the next photo
        stated = time.monotonic()
        expect(_drawn(tile, two)).to_have_count(1, timeout=PROMPT)
        _ask(page, "Hall", re.compile(rf"Presented · {TIME}"), timeout=PROMPT)
        assert time.monotonic() - stated <= PROMPT / 1000
        expect(_drawn(tile, one)).to_have_count(0)
        assert seen.foreign == []


def test_the_old_picture_stays_until_the_new_one_has_loaded(page, registry):
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        seen = Origin(page, origin)
        _open_home(page, origin)
        tile = _tile(page, "Hall")
        one = house.asset_of("one")
        expect(_drawn(tile, one)).to_have_count(1, timeout=SOON)
        # From here, a tile with no picture drawn at any moment is recorded.
        tile.evaluate("""tile => {
            window.blank = false;
            new MutationObserver(() => { if (!tile.querySelector('image[data-key]')) window.blank = true; })
              .observe(tile, { subtree: true, childList: true, attributes: true });
        }""")
        assignment = house.photo_on(pi, "hall", "two", presented=False)
        two = quote(house.asset_of("two"), safe="")
        seen.holding.add(two)
        house.presents(pi, "hall", "two", assignment=assignment)
        deadline = time.monotonic() + PROMPT / 1000
        while two not in seen.held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert two in seen.held, "the next picture was never asked for"
        _painted(page)                                      # its picture held back, the page drawn: the old one stays
        expect(_drawn(tile, one)).to_have_count(1)
        expect(_drawn(tile, house.asset_of("two"))).to_have_count(0)
        seen.release(two)
        expect(_drawn(tile, house.asset_of("two"))).to_have_count(1, timeout=PROMPT)
        assert page.evaluate("window.blank") is False
        # What is drawn is the picture that loaded, never a second request for it (the page keeps no copy otherwise).
        assert seen.thumbnails.count(two) == 1


def test_a_photo_from_before_a_gap_never_comes_back_while_the_next_one_loads(page, registry):
    """One presents, then nothing, then two: while two's picture is held back, the tile draws the Frame's loading shape
    and never one's picture (nor its words: no 'Presented' of a photo that is not presented)."""
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        seen = Origin(page, origin)
        _open_home(page, origin)
        tile = _tile(page, "Hall")
        one = house.asset_of("one")
        expect(_drawn(tile, one)).to_have_count(1, timeout=SOON)
        house.presents(pi, "hall", None)
        expect(tile.locator("image")).to_have_count(0, timeout=PROMPT)
        assignment = house.photo_on(pi, "hall", "two", presented=False)
        two = quote(house.asset_of("two"), safe="")
        seen.holding.add(two)
        house.presents(pi, "hall", "two", assignment=assignment)
        deadline = time.monotonic() + PROMPT / 1000
        while two not in seen.held and time.monotonic() < deadline:
            page.wait_for_timeout(50)
        assert two in seen.held, "the next picture was never asked for"
        _painted(page)                                      # two's picture held back: one's must not return meanwhile
        expect(_drawn(tile, one)).to_have_count(0)
        expect(tile.locator("image")).to_have_count(0)
        seen.release(two)
        expect(_drawn(tile, house.asset_of("two"))).to_have_count(1, timeout=PROMPT)
        assert seen.foreign == []


def test_a_refused_reconnect_of_the_changes_stream_is_opened_again(page, registry):
    """The changes stream answered 503 once (an ingress while Central rolls out): the browser's own reconnect gives up
    on such an answer, so the console opens it again, and the next statement still reaches the tile within 2 s."""
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        seen = Origin(page, origin)
        streams: list[str] = []

        def changes(route) -> None:
            streams.append(route.request.url)
            if len(streams) == 1:
                route.fulfill(status=503, content_type="text/html", body="<p>Service Unavailable</p>")
            else:
                route.continue_()

        page.route(f"**{CHANGES}", changes)
        pause_page_clock(page, registry.clock.utc())       # the reopen's wait runs when the test runs it
        _open_home(page, origin)
        tile = _tile(page, "Hall")
        expect(_drawn(tile, house.asset_of("one"))).to_have_count(1, timeout=SOON)
        # The refusal's wait, run until the stream is asked again (the wait begins once the refusal is heard).
        deadline = time.monotonic() + SOON / 1000
        while len(streams) < 2:
            assert time.monotonic() < deadline, "the refused stream was never opened again"
            page.clock.run_for(REOPEN_MS)
            page.wait_for_timeout(20)
        # The reopened stream reads Home as it opens, so a statement made before it has opened is read all the same.
        assignment = house.photo_on(pi, "hall", "two", presented=False)
        house.presents(pi, "hall", "two", assignment=assignment)
        expect(_drawn(tile, house.asset_of("two"))).to_have_count(1, timeout=PROMPT)
        assert seen.foreign == []


def test_a_thumbnail_central_is_still_fetching_is_drawn_once_it_answers(page, registry):
    """Central answers 503 with Retry-After while it fetches a photo's thumbnail it has not cached (the normal case
    for a photo new to the wall): the console asks once more after it and draws the picture, never "Photo not
    available". Mutation probe: no retry after a 503 (`useLoadedSrc`) -> the tile says "Photo not available"."""
    with home_server(registry) as (origin, house):
        _hall(house)
        seen = Origin(page, origin)
        one = quote(house.asset_of("one"), safe="")
        seen.busy[one] = 2                                  # the picture's ask, and the status's
        pause_page_clock(page, registry.clock.utc())       # the Retry-After's wait runs when the test runs it
        _open_home(page, origin)
        tile = _tile(page, "Hall")
        # The Retry-After's wait, run until the picture is asked once more (the wait begins once the 503 is read).
        deadline = time.monotonic() + SOON / 1000
        while seen.thumbnails.count(one) < 3:
            assert time.monotonic() < deadline, "the picture was never asked again after its Retry-After"
            page.clock.run_for(RETRY_AFTER * 1000)
            page.wait_for_timeout(20)
        expect(_drawn(tile, house.asset_of("one"))).to_have_count(1, timeout=SOON)
        expect(tile).not_to_contain_text("Photo not available")
        assert seen.thumbnails.count(one) >= 3 and seen.busy[one] == 0
        assert seen.foreign == []


def test_frames_without_a_presented_photo_draw_their_empty_shape(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        kitchen = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"))
        stairs = house.pi("10000000bbbb0002", ("stairs", "Stairs"))
        study = house.pi("10000000cccc0003", ("study", "Study"))
        porch = house.pi("10000000dddd0004", ("porch", "Porch"))
        house.frame("spare", "Spare")
        for pi in (kitchen, stairs, study, porch):
            house.shows(pi)
        house.photo_on(kitchen, "kitchen", "one")
        house.photo_on(stairs, "stairs", "two")
        house.photo_on(porch, "porch", "gone")
        house.all_off()
        house.resume("kitchen", "stairs", "porch", "spare")
        house.display_answers(study, "study", PowerResult.CONFIRMED, Power.OFF)    # Study held off, and off: Resting
        seen = Origin(page, origin)
        seen.missing.add(quote(house.asset_of("gone"), safe=""))
        pause_page_clock(page, registry.clock.utc())       # the 5 s read runs when the test runs it
        with home_stream_settled(page):
            _open_home(page, origin)

        expect(_drawn(_tile(page, "Kitchen"), house.asset_of("one"))).to_have_count(1, timeout=SOON)
        stairs_tile = _tile(page, "Stairs")
        expect(_drawn(stairs_tile, house.asset_of("two"))).to_have_count(1, timeout=SOON)
        house.unreached(stairs)                             # Can't tell, with the page open: no last-known photo
        drive_poll(page)                                    # a Node's reach rides the 5 s read
        expect(stairs_tile.locator("[data-severity]")).to_have_text(re.compile(r"Can't tell$"), timeout=SOON)
        expect(stairs_tile.locator("[data-empty=unknown]")).to_have_count(1)
        expect(stairs_tile.locator("image")).to_have_count(0)
        study_tile = _tile(page, "Study")
        expect(study_tile).to_contain_text(re.compile(r"Held off until"), timeout=SOON)
        expect(study_tile.locator("[data-empty=nothing]")).to_have_count(1)
        expect(study_tile.locator("image")).to_have_count(0)
        expect(_tile(page, "Spare").locator("svg")).to_have_count(0)
        porch_tile = _tile(page, "Porch")
        expect(porch_tile).to_contain_text("Photo not available", timeout=SOON)
        expect(porch_tile.locator("image")).to_have_count(0)
        assert seen.foreign == []


def test_a_390_pixel_phone_draws_pictures_above_the_words_with_no_sideways_scroll(page, registry):
    page.set_viewport_size({"width": 390, "height": 844})
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("hall", "Hall"), ("study", "Study"))
        house.shows(pi)
        house.photo_on(pi, "hall", "one")
        house.photo_on(pi, "study", "two")
        seen = Origin(page, origin)
        held = quote(house.asset_of("two"), safe="")
        seen.holding.add(held)                              # Study's picture not yet loaded: its box is sized all the same
        _open_home(page, origin)
        hall, study = _tile(page, "Hall"), _tile(page, "Study")
        expect(_drawn(hall, house.asset_of("one"))).to_have_count(1, timeout=SOON)
        assert_fits_width(page, "Home with pictures")
        a, b = hall.bounding_box(), study.bounding_box()
        assert abs(a["y"] - b["y"]) < 1 and b["x"] > a["x"] + a["width"] - 1, "two across"
        for tile in (hall, study):
            box = tile.locator("svg").first.bounding_box()
            words = tile.get_by_role("link").first.bounding_box()
            assert box["height"] > 40 and box["width"] > tile.bounding_box()["width"] - 4, "the picture fills the width"
            assert box["y"] + box["height"] <= words["y"] + 1, "the picture is above the words"
        seen.release(held)
        expect(_drawn(study, house.asset_of("two"))).to_have_count(1, timeout=PROMPT)
        assert_fits_width(page, "Home with pictures loaded")


def test_the_frame_page_header_shows_what_it_presents_and_since_when(page, registry):
    with home_server(registry) as (origin, house):
        pi = _hall(house)
        house.photo_on(pi, "hall", "two", presented=False)  # the plan's next photo, not yet presented
        Origin(page, origin)
        _open_home(page, origin)
        expect(_drawn(_tile(page, "Hall"), house.asset_of("one"))).to_have_count(1, timeout=SOON)
        _tile(page, "Hall").get_by_role("link", name="Hall", exact=True).click()
        header = page.get_by_role("main")
        picture = header.get_by_role("img", name="What Hall presents now: a photo", exact=True)
        expect(picture).to_be_visible(timeout=SOON)
        expect(_drawn(picture, house.asset_of("one"))).to_have_count(1)
        expect(header).to_contain_text(re.compile(rf"Presented since {TIME}"))
