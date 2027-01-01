"""Home in a real browser (decision 0036; a Frame's word and Find the cause, owner's answer N3 = A, 2026-12-11,
decision 0038).

Real Chromium against the production create_app (the operator browser harness). Every status on
the page is Central's: the house is furnished through the stores each fact's owner records it with
(home_house.py), Central composes the words (central/frame_status/), and the console only words
the codes it is served. Nothing here stubs Home's read, except where a test says it alters one
field of the real answer.

- Each of the six words, and setup, from what Central holds; the house word and its counts; a row with since when
  and Find the cause for each Frame that needs a look, in the order Central serves.
- A 390-pixel phone, and 320: no sideways scroll, the rows above the first wall, the bottom tabs, the tile's sheet.
- Two Frames on one Node: two rows, one address. A hot Node: All good. A cause nobody states: plain words.
- Central's hub unreachable: one house card and no row.
- Nothing is asked of a Node from Home. A restart asked on the Node's page is Getting ready here.
- Central not answering Home's read: the house as last read, its rows and links kept.
- A fault while the display is off on purpose says when it will matter (finding F1), and each
  wall says what plays now.
- The console lands on Home after sign-in, with a token and through a provider; no Refresh button.

Where each link lands, and the two presses to the fix: test_cause_landing_browser.py. The requests themselves:
test_pi_asks_browser.py.

Central's clock is the wall clock here (home_house.py), so no test asserts a time of day, only
that one is said. The page's timers are real: Home's read rides the snapshot's 5 s cadence
(finding F2), so a change made while the page is open is awaited for up to `SOON` ms.

Mutation probes: draw a row for a Frame the hub's card explains -> the hub test fails; sort the rows in the console
-> the served order's test fails; give a null `cause_at` a link -> the unknown cause's test fails.
"""

import os
import re

import pytest
from console_tasks import axe_violations, cause_link, current_hash, house_problems, look_rows, visit
from home_house import RUN, home_server
from operator_harness import (
    assert_fits_width,
    provider_server,
    sign_in,
    sign_in_with_provider,
)
from playwright.sync_api import expect
from support.console_words import POWER, SCENE, power
from support.devices import node_of
from test_registry import ADMIN

from central.home_routes import HOME
from contracts.layers import NodeFault, PlayerWord
from contracts.node_output import Power, PowerResult

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

WALL = "Wall 1"                     # Central's name for the one wall a new house has
SOON = 15_000                       # ms: Home is read every 5 s; a change shows within a few reads
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
MENU_LINKS = ["Show now here…", "Why is this playing?", "Open Frame"]
# The words Home never says: why a Frame is dark, and what to do, are its layer's (N3 = A).
INTERNAL = re.compile(r"\b(Pi|Player|Output|verdict|Host Management|Restart|Reboot)\b")


# --- The page's parts -----------------------------------------------------------------------------

def _main(page):
    return page.get_by_role("main")


def _house_word(page, word):
    """The house word in the top bar, on every page: a link to Home named "House: <word>"."""
    return page.get_by_role("banner").get_by_role("link", name=f"House: {word}", exact=True)


def _tile(page, name):
    """A Frame's tile on its wall: a group named by the Frame."""
    return page.get_by_role("region", name=WALL, exact=True).get_by_role("group", name=name, exact=True)


def _chip(scope):
    """The one status chip in `scope`: its severity is `data-severity`, its text the severity's mark
    and the word."""
    return scope.locator("[data-severity]")


def _says(word):
    """A chip's text for `word`: the word after its severity's mark (a shape, no part of its name)."""
    return re.compile(rf"^\W?{re.escape(word)}$")


def _words(chips):
    """The words of `chips`, in order, without their marks."""
    return [re.sub(r"^\W+", "", chip.inner_text()).strip() for chip in chips.all()]


def _expect_tile(page, name, word, severity, line=None):
    """The tile says `word` on `severity`'s chip and, under it, `line` (a string or a pattern), within
    SOON: Home is read every 5 s, so one read that misses a change under load is not a failure."""
    tile = _tile(page, name)
    expect(_chip(tile)).to_have_text(_says(word), timeout=SOON)
    expect(_chip(tile)).to_have_attribute("data-severity", severity, timeout=SOON)
    if line is not None:
        expect(tile).to_contain_text(line, timeout=SOON)


def _row(page, name):
    """The one row of the Frame `name` among the Frames that need a look, within SOON."""
    row = look_rows(page).filter(has=page.get_by_role("link", name=name, exact=True))
    expect(row).to_have_count(1, timeout=SOON)
    return row


def _expect_row(page, name, word, href, note=""):
    """`name`'s row: its word since when, `note`, and Find the cause to `href` (None: nobody knows it)."""
    row = _row(page, name)
    way = "Find the cause: " if href is not None else "cause not known: "
    expect(row).to_have_text(re.compile(rf"^{re.escape(name)}\W*{re.escape(word)}\s*since {TIME}\s*{note}\s*{way}{re.escape(name)}( ›)?\s*$"), timeout=SOON)
    link = cause_link(row, name)
    if href is None:
        expect(link).to_have_count(0)
    else:
        expect(link).to_have_attribute("href", href, timeout=SOON)


def _row_names(page):
    return [row.get_by_role("link").first.inner_text().strip() for row in look_rows(page).all()]


def _more(page, name):
    return _tile(page, name).get_by_role("button", name=f"More actions for {name}", exact=True)


def _menu_items(page, name):
    """Open the tile's menu on a wide screen, read its entries in order, and close it."""
    _more(page, name).click()
    menu = page.get_by_role("menu")
    expect(menu).to_be_visible()
    items = [item.inner_text().strip() for item in menu.get_by_role("menuitem").all()]
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)
    return items


def _served(page, origin):
    """Home's document as Central serves it now: each Frame's status by its id."""
    response = page.request.get(origin + HOME, headers={"Authorization": "Bearer " + ADMIN})
    assert response.status == 200, response.text()
    return {place["frame_id"]: place["status"] for wall in response.json()["walls"] for place in wall["frames"]}


def _open_home(page, origin):
    sign_in(page, origin)
    expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()


# --- Houses ---------------------------------------------------------------------------------------

def _six_words(house, registry):
    """One house saying every word: Kitchen and Porch showing; Hall's Player stopped; the link to
    Stairs' Node gone; Study held off and off; Landing's display did not turn off; Attic's Node rebooting;
    Spare unbound."""
    house.hub()
    kitchen = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"))
    hall = house.pi("10000000ffff0006", ("hall", "Hall"))
    stairs = house.pi("10000000bbbb0002", ("stairs", "Stairs"))
    study = house.pi("10000000cccc0003", ("study", "Study"), ("porch", "Porch"))
    landing = house.pi("10000000dddd0004", ("landing", "Landing"))
    attic = house.pi("10000000eeee0005", ("attic", "Attic"))
    house.frame("spare", "Spare")
    for pi in (kitchen, hall, stairs, study, landing, attic):
        house.shows(pi)
    house.verdict(hall, hall="app_absent")
    house.unreached(stairs)
    house.all_off()
    house.resume("kitchen", "hall", "stairs", "porch", "attic", "spare")
    house.display_answers(study, "study", PowerResult.CONFIRMED, Power.OFF)
    house.display_answers(landing, "landing", PowerResult.DID_NOT_ANSWER, Power.OFF)
    house.reboot_asked(attic)
    return {"kitchen": kitchen, "hall": hall, "stairs": stairs, "study": study, "landing": landing, "attic": attic}


# --- The six words --------------------------------------------------------------------------------

def test_home_says_each_of_the_six_words_from_what_central_holds(page, registry):
    with home_server(registry) as (origin, house):
        pis = _six_words(house, registry)
        _open_home(page, origin)

        _expect_tile(page, "Kitchen", "Showing", "ok")
        _expect_tile(page, "Porch", "Showing", "ok")
        _expect_tile(page, "Hall", "Not showing", "alarm")
        _expect_tile(page, "Stairs", "Can't tell", "unknown")
        _expect_tile(page, "Study", POWER["resting"], "ok", re.compile(rf"Held off until .*{TIME}"))
        _expect_tile(page, "Landing", "Needs a look", "notice")
        _expect_tile(page, "Attic", "Getting ready", "notice", "Restarting")
        # Setup is not status: a `todo` chip with its step, and nothing to ask of it.
        _expect_tile(page, "Spare", "Needs a Node", "todo", "Choose its Node and HDMI port")
        expect(_tile(page, "Spare").get_by_role("button")).to_have_count(0)
        # What Central serves is what the tiles say: nothing is worked out in the browser.
        served = _served(page, origin)
        assert {frame_id: status["word"] for frame_id, status in served.items()} == {
            "kitchen": "showing", "porch": "showing", "hall": "not-showing", "stairs": "cant-tell",
            "study": "resting", "landing": "needs-a-look", "attic": "getting-ready", "spare": None}
        assert served["spare"]["setup"] == "needs-a-pi"

        # The house: the worst Frame word, in the top bar and on Home with its counts.
        expect(_house_word(page, "Not showing")).to_have_attribute("href", "#/home")
        house_group = _main(page).get_by_role("group", name="House", exact=True)
        expect(_chip(house_group)).to_have_text(_says("Not showing"))
        expect(house_group).to_contain_text(
            "1 Frame not showing, 1 can't tell, 1 needs a look, 1 getting ready, 2 showing, 1 resting, 1 to set up")

        # What needs a look, worst first; Showing, Resting, Getting ready and setup have no row.
        assert _row_names(page) == ["Hall", "Stairs", "Landing"]
        _expect_row(page, "Hall", "Not showing", f"#/hardware/{pis['hall'].device_id}/player")
        _expect_row(page, "Stairs", "Can't tell", f"#/hardware/{pis['stairs'].device_id}/node")
        _expect_row(page, "Landing", "Needs a look", f"#/hardware/{pis['landing'].device_id}/HDMI-A-1")
        expect(_row(page, "Hall").get_by_role("link", name="Hall", exact=True)).to_have_attribute(
            "href", "#/wall/frames/hall/overview")
        # No card: nothing is wrong with the house itself.
        expect(house_problems(page)).to_have_count(0)
        # The hold a person put over the schedule, with its way back.
        holds = _main(page).get_by_role("region", name="Holds", exact=True)
        expect(holds.get_by_role("heading", name=re.compile(rf"^Off · until .*{TIME}$"))).to_be_visible()
        expect(holds).to_contain_text("Study")
        expect(holds.get_by_role("button", name=POWER["resume"], exact=True)).to_be_visible()
        # The quick action Show now is no word of a Node's.
        assert not INTERNAL.search(_main(page).inner_text()), _main(page).inner_text()
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme)
            assert axe_violations(page) == [], scheme


def test_a_frames_tile_opens_its_page_and_resume_schedule_ends_the_hold(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        study = house.pi("10000000cccc0003", ("study", "Study"))
        house.shows(study)
        house.all_off()
        house.display_answers(study, "study", PowerResult.CONFIRMED, Power.OFF)
        _open_home(page, origin)
        _expect_tile(page, "Study", POWER["resting"], "ok", "Held off until")
        expect(_house_word(page, "All good")).to_be_visible()      # Resting is not a problem
        expect(look_rows(page)).to_have_count(0)

        _main(page).get_by_role("region", name="Holds", exact=True).get_by_role(
            "button", name=POWER["resume"], exact=True).click()
        expect(_main(page).get_by_role("region", name="Holds", exact=True)).to_have_count(0)
        expect(_main(page).get_by_role("group", name="Quick actions", exact=True)).to_contain_text("Schedule resumed.")
        # The display is now due on and the Pi still carries out "off": no longer Resting.
        expect(_chip(_tile(page, "Study"))).not_to_have_text(_says(POWER["resting"]))

        _tile(page, "Study").get_by_role("link", name="Study", exact=True).click()
        expect(page).to_have_url(re.compile(r"#/wall/frames/study/"))
        expect(page.get_by_role("heading", level=1, name="Study", exact=True)).to_be_visible()
        # The house word stays in the top bar on every page, and leads back.
        page.get_by_role("banner").get_by_role("link", name=re.compile(r"^House: ")).click()
        expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()


# --- The phone ------------------------------------------------------------------------------------

def test_all_off_names_the_frames_whose_node_did_not_get_it(page, registry):
    """Only after a press here. The answer is typed in: tests/test_power_reach.py tests who Central names."""
    with home_server(registry) as (origin, _house):
        page.route("**/v1/operator/power/unreached", lambda route: route.fulfill(
            json=[{"device_id": "device-a", "name": "Attic Node", "frame_ids": ["attic"], "why": "offline"}]))
        _open_home(page, origin)
        notice = _main(page).get_by_role("region", name=POWER["notEverywhere"], exact=True)
        expect(notice).to_have_count(0)
        _main(page).get_by_role("button", name=POWER["allOff"], exact=True).click()
        expect(notice).to_contain_text(power("nodeOffline", node="Attic Node"))


def test_a_390_pixel_phone_has_no_sideways_scroll_and_the_bottom_tabs(page, registry):
    page.set_viewport_size({"width": 390, "height": 844})
    with home_server(registry) as (origin, house):
        _six_words(house, registry)
        _open_home(page, origin)
        expect(_chip(_tile(page, "Hall"))).to_have_text(_says("Not showing"))
        expect(look_rows(page)).to_have_count(3)
        assert_fits_width(page, "Home at 390 px")
        # Three Frames that need a look and the house word stand above the first wall, without a scroll (what a
        # person put over the schedule, here a Show now per Node, stands between them and the wall).
        wall = page.get_by_role("region", name=WALL, exact=True).bounding_box()
        last = look_rows(page).last.bounding_box()
        print(f"Home at 390 x 844: the last of three rows ends at {last['y'] + last['height']:.0f}, the first wall starts at {wall['y']:.0f}")
        assert last["y"] + last["height"] <= min(wall["y"], 844)
        for name in ("Hall", "Stairs", "Landing"):           # a thumb's target, at the right
            link = cause_link(_row(page, name), name).bounding_box()
            assert link["height"] >= 44 and link["x"] > 195, (name, link)

        # The bottom tabs are the phone's navigation: no rail, no Menu button in the header.
        tabs = page.get_by_role("navigation", name="Main", exact=True)
        expect(tabs).to_be_visible()
        expect(tabs.get_by_role("link")).to_have_text(["Home", SCENE["showNow"], "Schedule"])
        expect(tabs.get_by_role("link", name="Home", exact=True)).to_have_attribute("aria-current", "page")
        # More says what needs a person on Hardware too (decision 0038).
        more = tabs.get_by_role("button", name=re.compile(r"^More(, \d+ needs? you on Hardware)?$"))
        expect(more).to_be_visible()
        expect(page.get_by_role("banner").get_by_role("button", name="Menu", exact=True)).to_have_count(0)
        expect(page.get_by_role("navigation", name="Sections", exact=True)).to_be_hidden()
        box = tabs.bounding_box()
        assert round(box["y"] + box["height"]) == 844 and round(box["width"]) == 390, box   # pinned to the bottom
        for tab in (*tabs.get_by_role("link").all(), more):
            assert tab.bounding_box()["height"] >= 44, tab.inner_text()                  # a thumb's target
        # The house word stays in the top bar.
        expect(_house_word(page, "Not showing")).to_be_visible()
        # Show now is a tab here, so it is not a quick action too; All off and All on stay.
        quick = _main(page).get_by_role("group", name="Quick actions", exact=True)
        expect(quick.get_by_role("button")).to_have_text([POWER["allOff"], POWER["allOn"]])

        # A tile's menu opens as a sheet, with the two links and nothing to ask of a Node.
        _more(page, "Hall").click()
        sheet = page.get_by_role("dialog", name="More actions for Hall", exact=True)
        expect(sheet).to_be_visible()
        expect(sheet.get_by_role("button", name=re.compile("Restart|Reboot"))).to_have_count(0)
        expect(sheet.get_by_role("link")).to_have_text(MENU_LINKS)
        assert_fits_width(page, "Home with a tile's sheet open")
        page.keyboard.press("Escape")
        expect(sheet).to_be_hidden()

        # More opens the rest of the menu; Escape gives focus back to More.
        more.click()
        drawer = page.get_by_role("dialog", name="Menu", exact=True)
        expect(drawer.get_by_role("navigation", name="Sections", exact=True)).to_be_visible()
        assert_fits_width(page, "Home with the menu open")
        page.keyboard.press("Escape")
        expect(drawer).to_be_hidden()
        expect(more).to_be_focused()

        # The tabs go where they say, and stay.
        tabs.get_by_role("link", name="Schedule", exact=True).click()
        expect(page.get_by_role("heading", level=1, name="Schedule", exact=True)).to_be_visible()
        expect(tabs.get_by_role("link", name="Schedule", exact=True)).to_have_attribute("aria-current", "page")
        tabs.get_by_role("link", name=SCENE["showNow"], exact=True).click()
        expect(page).to_have_url(re.compile(r"#/now/show/scene$"))
        tabs.get_by_role("link", name="Home", exact=True).click()
        expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
        assert_fits_width(page, "Home at 390 px, come back to")
        page.set_viewport_size({"width": 320, "height": 640})
        expect(look_rows(page)).to_have_count(3)
        assert_fits_width(page, "Home at 320 px")


# --- The rows ------------------------------------------------------------------------------------------

def test_two_frames_on_one_node_are_two_rows_to_the_same_place(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.shows(pi)
        house.verdict(pi, kitchen="app_absent", hall="app_absent")
        _open_home(page, origin)
        for name in ("Kitchen", "Hall"):
            _expect_row(page, name, "Not showing", f"#/hardware/{pi.device_id}/player")
        assert sorted(_row_names(page)) == ["Hall", "Kitchen"]
        # A row leaves by itself when its Frame recovers.
        house.player_says(pi, PlayerWord.RUNNING, RUN)
        house.verdict(pi)
        house.shows(pi)
        expect(look_rows(page)).to_have_count(0, timeout=SOON)
        expect(_house_word(page, "All good")).to_be_visible(timeout=SOON)


def test_a_hot_node_whose_photos_play_changes_nothing_on_home(page, registry):
    """Hardware's count says it (bench finding 5). Mutation probe: draw a card for it -> fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"))
        house.node_says(pi, wrong=(NodeFault.TOO_HOT,))
        house.shows(pi)
        _open_home(page, origin)
        _expect_tile(page, "Kitchen", "Showing", "ok")
        expect(page.get_by_role("navigation", name="Sections", exact=True).get_by_role(
            "link", name="Hardware, 1 needs you", exact=True)).to_be_visible(timeout=2 * SOON)
        expect(_house_word(page, "All good")).to_be_visible()
        expect(look_rows(page)).to_have_count(0)
        expect(house_problems(page)).to_have_count(0)


def _altering(page, change):
    """Home's real answer with `change(document)` made to it."""
    def altered(route):
        # Asked afresh, so a 304 never hides the change.
        response = route.fetch(headers={k: v for k, v in route.request.headers.items() if k.lower() != "if-none-match"})
        if response.status != 200:
            route.fulfill(response=response)
            return
        document = response.json()
        change(document)
        route.fulfill(response=response, json=document)

    page.route("**" + HOME, altered)


def test_the_rows_stand_in_the_order_central_serves_and_a_cause_nobody_states_is_said_in_words(page, registry):
    """Central orders the Frames (worst word, then longest, then name) and the console draws that: here an order it
    would never choose. Mutation probes: sort the rows in the console; link a null cause: each fails."""
    with home_server(registry) as (origin, house):
        pis = _six_words(house, registry)

        def reordered(document):
            assert document["house"]["frames"] == ["hall", "stairs", "landing"]
            document["house"]["frames"] = ["landing", "hall", "stairs"]
            for wall in document["walls"]:
                for place in wall["frames"]:
                    if place["frame_id"] == "hall":
                        place["status"]["cause_at"] = None

        _altering(page, reordered)
        _open_home(page, origin)
        expect(look_rows(page)).to_have_count(3)
        assert _row_names(page) == ["Landing", "Hall", "Stairs"]
        _expect_row(page, "Hall", "Not showing", None)
        _expect_row(page, "Stairs", "Can't tell", f"#/hardware/{pis['stairs'].device_id}/node")


# --- The house's own problem ------------------------------------------------------------------------

def test_an_unreachable_hub_is_one_house_problem_in_place_of_a_row_per_frame(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        first = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"), ("hall", "Hall"))
        second = house.pi("10000000bbbb0002", ("stairs", "Stairs"))
        house.shows(first)
        house.shows(second, stairs=False)
        house.verdict(first, hall="app_absent")
        _open_home(page, origin)
        _expect_row(page, "Hall", "Not showing", f"#/hardware/{first.device_id}/player")
        expect(_row(page, "Stairs")).to_be_visible()
        expect(_house_word(page, "Not showing")).to_be_visible()

        house.hub(reachable=False)      # FleetHub's look no longer reaches Central's hub
        expect(_house_word(page, "Can't tell")).to_be_visible(timeout=SOON)
        card = house_problems(page)
        expect(card).to_have_count(1, timeout=SOON)
        expect(card).to_contain_text(re.compile(rf"The house: Can't tell since {TIME}\."))
        expect(card.get_by_role("paragraph")).to_contain_text(
            "Central can't reach any Node: the part of Central that talks to the Nodes is not answering.")
        # One link, to where Central says it; no row repeats it for each Frame.
        expect(card.get_by_role("link")).to_have_count(1)
        expect(card.get_by_role("link", name="See Central", exact=True)).to_have_attribute("href", "#/hardware")
        expect(look_rows(page)).to_have_count(0)
        for name in ("Kitchen", "Hall", "Stairs"):
            _expect_tile(page, name, "Can't tell", "unknown")
        expect(_main(page).get_by_role("group", name="House", exact=True)).to_contain_text("3 Frames can't tell")
        # A Frame's own page still leads there.
        visit(page, "#/wall/frames/kitchen/overview")
        expect(cause_link(_main(page), "Kitchen")).to_have_attribute("href", "#/hardware")
        visit(page, "#/home")

        house.hub()                     # the hub answers again: the Frames' own rows are back
        expect(_row(page, "Hall")).to_be_visible(timeout=SOON)
        expect(house_problems(page)).to_have_count(0, timeout=SOON)


def test_no_photo_library_answering_is_the_house_card_with_the_way_to_its_settings(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("porch", "Porch"))
        house.shows(pi)
        house.library_unreachable(house.scene_reading("evenings", "library", "porch"))
        _open_home(page, origin)
        card = house_problems(page)
        expect(card).to_have_count(1, timeout=SOON)
        expect(card.get_by_role("paragraph")).to_have_text(
            "No photo library is answering. The Frames keep playing the photos they have.")
        expect(card.get_by_role("link", name="Open Settings › Photo library", exact=True)).to_have_attribute("href", "#/photo-library")
        _expect_tile(page, "Porch", "Needs a look", "notice")


# --- Nothing is asked of a Node here ------------------------------------------------------------------

def test_a_tiles_menu_holds_links_alone_and_a_reboot_asked_elsewhere_reads_getting_ready(page, registry):
    """The owner's answer N3 = A: Restart Player and Reboot the Node are on the Node's page."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.frame("spare", "Spare")
        house.shows(pi)
        house.verdict(pi, hall="app_absent")
        _open_home(page, origin)
        expect(_row(page, "Hall")).to_be_visible()
        for name in ("Kitchen", "Hall"):
            assert _menu_items(page, name) == MENU_LINKS
        expect(_tile(page, "Spare").get_by_role("button")).to_have_count(0)     # in setup: no menu at all

        house.reboot_asked(pi)
        for name in ("Kitchen", "Hall"):
            _expect_tile(page, name, "Getting ready", "notice", "Restarting")
        expect(look_rows(page)).to_have_count(0, timeout=SOON)
        expect(_main(page).get_by_role("list", name=re.compile("Reboot|Restart"))).to_have_count(0)
        expect(_main(page).get_by_role("button", name=re.compile("Reboot|Restart"))).to_have_count(0)


# --- Central not answering ------------------------------------------------------------------------

def test_a_failed_home_read_shows_the_house_as_last_read_with_its_rows(page, registry):
    """Central stops answering Home's read while the rest of the console still reads: the page
    says so once, every tile says Can't tell since the last read, the house word is Can't tell on
    every page; the rows stay as last read. The Frame's page reads Can't tell since the last read, with no
    Find the cause: what stands there may be over. Mutation probe: link from a stale read there -> fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.shows(pi)
        house.verdict(pi, hall="app_absent")
        _open_home(page, origin)
        expect(_house_word(page, "Not showing")).to_be_visible()

        page.route("**" + HOME, lambda route: route.abort())
        expect(_house_word(page, "Can't tell")).to_be_visible(timeout=SOON)
        banner = house_problems(page)
        expect(banner).to_have_count(1)
        expect(banner).to_contain_text(re.compile(rf"Central did not answer\. This is the house as last read at {TIME}\."))
        expect(banner).to_contain_text("Photo Wall keeps trying.")
        for name in ("Kitchen", "Hall"):
            expect(_tile(page, name)).to_contain_text(re.compile(rf"Can't tell since {TIME}"))
        _expect_row(page, "Hall", "Not showing", f"#/hardware/{pi.device_id}/player")

        visit(page, "#/wall/frames/hall/overview")
        expect(_house_word(page, "Can't tell")).to_be_visible()
        expect(_main(page)).to_contain_text(re.compile(rf"Can't tell\s*since {TIME}"))
        expect(_main(page).get_by_role("link", name=re.compile("^Find the cause"))).to_have_count(0)

        page.unroute("**" + HOME)
        expect(cause_link(_main(page), "Hall")).to_be_visible(timeout=SOON)
        expect(_main(page)).to_contain_text(re.compile(rf"Not showing\s*since {TIME}"))
        visit(page, "#/home")
        expect(_house_word(page, "Not showing")).to_be_visible(timeout=SOON)
        expect(house_problems(page)).to_have_count(0)
        expect(_tile(page, "Hall")).not_to_contain_text("Can't tell since")


# --- Intended darkness, and now and next ----------------------------------------------------------

def test_a_fault_while_the_display_is_off_on_purpose_says_when_it_will_matter(page, registry):
    """Finding F1: Hall's Player is stopped while every display is held off and off. That
    is not "Not showing" (nothing should be showing): Needs a look, with the way to the fault at once,
    and that it won't show when its display is next due on. Kitchen, on another Node, is Resting."""
    with home_server(registry) as (origin, house):
        house.hub()
        pis = {name: house.pi(serial, (name, name.capitalize()))
               for name, serial in (("kitchen", "10000000aaaa0001"), ("hall", "10000000bbbb0002"))}
        for pi in pis.values():
            house.shows(pi)
        house.all_off()
        for frame_id, pi in pis.items():
            house.display_answers(pi, frame_id, PowerResult.CONFIRMED, Power.OFF)
        house.verdict(pis["hall"], hall="app_absent")
        _open_home(page, origin)
        _expect_tile(page, "Hall", "Needs a look", "notice")
        _expect_tile(page, "Kitchen", POWER["resting"], "ok", "Held off")
        _expect_row(page, "Hall", "Needs a look", f"#/hardware/{pis['hall'].device_id}/player",
                    note=r"won't show (at \d\d:\d\d|when its display is next due on)")
        expect(_house_word(page, "Needs a look")).to_be_visible()


def test_each_wall_says_what_plays_now_and_a_frame_nothing_plays_on_is_resting(page, registry):
    """The now/next strip under a wall, from Central's read of the Runtime; and a bound Frame no
    Scene targets is dark on purpose: Resting, "Nothing to show right now", never a fault."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"))
        idle = house.pi("10000000bbbb0002")                 # a Node with no Frame yet
        house.frame("porch", "Porch")
        registry.bind("porch", node_of(registry, idle.player["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
        house.position("porch")
        idle = house.feeds(idle, "porch")
        house.shows(pi)
        house.shows(idle, porch=False)                      # black, and nothing is to play on it
        _open_home(page, origin)
        wall = page.get_by_role("region", name=WALL, exact=True)
        strip = wall.locator("dl")
        expect(strip.locator("dt")).to_have_text(["Now"])
        expect(strip.locator("dd")).to_have_text(["Show now: daily-aa0001"])
        _expect_tile(page, "Kitchen", "Showing", "ok", "Show now: daily-aa0001")
        _expect_tile(page, "Porch", POWER["resting"], "ok", "Nothing to show right now")
        expect(_house_word(page, "All good")).to_be_visible()
        expect(look_rows(page)).to_have_count(0)
        # Once a Scene is to play there, the same black Frame needs a look.
        house.plays("porch-scene", "porch")
        _expect_tile(page, "Porch", "Not showing", "alarm")
        expect(_row(page, "Porch")).to_be_visible(timeout=SOON)


# --- Landing --------------------------------------------------------------------------------------

def _expect_landed_on_home(page):
    expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
    assert current_hash(page) == "#/home"
    expect(page).to_have_title("Home · Photo Wall")
    nav = page.get_by_role("navigation", name="Sections", exact=True)
    expect(nav.get_by_role("link", name="Home", exact=True)).to_have_attribute("aria-current", "page")
    # The page updates by itself (0036 F2; console design §9): there is no Refresh button on it.
    expect(page.get_by_role("button", name="Refresh", exact=True)).to_have_count(0)


def test_the_console_lands_on_home_after_sign_in_with_a_token(page, registry):
    unchanged = []
    page.on("response", lambda response: unchanged.append(response.request.headers.get("if-none-match"))
            if response.url.endswith(HOME) and response.status == 304 else None)
    with home_server(registry) as (origin, house):
        sign_in(page, origin)
        _expect_landed_on_home(page)
        # A house with no Frame yet: nothing to be wrong, and where to start.
        expect(_house_word(page, "All good")).to_be_visible()
        expect(_main(page)).to_contain_text("No Frame yet. Each Frame you add shows here with its status.")
        expect(_main(page).get_by_role("link", name="Add your first Frame on the Wall", exact=True)).to_have_attribute(
            "href", "#/wall")
        # An unchanged house costs no body: the read names the document it holds, and Central says 304.
        with page.expect_response(lambda response: response.url.endswith(HOME) and response.status == 304, timeout=SOON):
            pass
        assert unchanged and all(tag for tag in unchanged), unchanged

        # A Frame added while Home is open shows by itself, with its status.
        house.hub()
        house.shows(house.pi("10000000aaaa0001", ("kitchen", "Kitchen")))
        expect(_chip(_tile(page, "Kitchen"))).to_have_text(_says("Showing"), timeout=SOON)
        expect(_main(page).get_by_role("group", name="House", exact=True)).to_contain_text("1 Frame showing")
        # A route the console does not know falls back to Home; a reload stays on it.
        visit(page, "#/nowhere")
        expect(page).to_have_url(re.compile(r"#/home$"))
        page.reload()
        _expect_landed_on_home(page)
        expect(_chip(_tile(page, "Kitchen"))).to_have_text(_says("Showing"))


def test_the_console_lands_on_home_after_sign_in_through_a_provider(page, registry):
    with provider_server(registry.db, registry.clock) as (origin, _fake):
        sign_in_with_provider(page, origin)
        _expect_landed_on_home(page)
        expect(_house_word(page, "All good")).to_be_visible()
        expect(page.get_by_role("dialog", name="Sign in to Photo Wall", exact=True)).to_be_hidden()


# --- The everyday actions (decision 0036, As built: slice 3; UX spec .claude/runs/home-actions/UX.md) -----------
#
# Each press goes to Central's real route and is judged there (central/wall_action_routes.py); what Home offers is
# Central's `can`. The harness runs no scheduler, so where the Planner would offer the next photo after a skip, the
# test offers it (`house.photo_on` again) and the Player's report of it presented comes with it.
#
# Mutation probes (each undone by reversing it): put Never show behind a submenu -> the two-taps test fails; mark a
# skip done on the route's answer -> the acknowledged test fails; draw an action not offered as disabled -> the
# absent test fails; draw the pause banner only for `power-hold` -> the pause test fails; ignore `stale` in
# `frameActions` -> the stale test fails; call `cancel` instead of `finish` -> the Back to normal test fails; give
# the banner a fixed min-width -> the phone test fails; build the header's list by hand -> the Frame page test fails.

ACTIONS = ["Skip this photo", "Previous photo", "Pause for 1 hour", "Never show this photo"]
SHOW_NOW_HERE = "Show now here…"
TABS_HEIGHT = 56                     # the phone's bottom tabs (design/tokens.css --spacing-tabs below the switch)


def _sheet(page, name):
    return page.get_by_role("dialog", name=f"More actions for {name}", exact=True)


def _ask(page, name, words):
    """The tile's request in progress says `words` (within SOON: Home is read every 5 s)."""
    expect(_tile(page, name).get_by_role("status")).to_contain_text(words, timeout=SOON)


def _earlier(registry, then):
    """`then()` five seconds ago on Central's clock."""
    registry.clock.wall -= 5
    try:
        then()
    finally:
        registry.clock.wall += 5


def _playing_photo(house, registry, serial="10000000aaaa0001", frame=("hall", "Hall")):
    """A Frame showing the photo "one", after "zero" (so Previous has a photo to go back to)."""
    house.hub()
    pi = house.pi(serial, frame)
    house.shows(pi)
    _earlier(registry, lambda: house.photo_on(pi, frame[0], "zero"))
    house.photo_on(pi, frame[0], "one")
    return pi


def _menu_actions(page, name):
    """The tile's menu entries (a wide screen), waiting until Central's `can` has been read."""
    expect(_more(page, name)).to_be_visible(timeout=SOON)
    return _menu_items(page, name)


def test_never_show_in_two_taps_on_a_phone(page, registry):
    page.set_viewport_size({"width": 390, "height": 844})
    with home_server(registry) as (origin, house):
        _playing_photo(house, registry)
        _open_home(page, origin)
        _expect_tile(page, "Hall", "Showing", "ok")
        taps = 0
        expect(_more(page, "Hall")).to_be_visible()
        # Wait for Central's `can` to be read: the sheet then lists the actions.
        for _ in range(3):
            _more(page, "Hall").click()
            taps += 1
            if _sheet(page, "Hall").get_by_role("button", name="Never show this photo", exact=True).count():
                break
            page.keyboard.press("Escape")
            taps = 0
            page.wait_for_timeout(5000)
        _sheet(page, "Hall").get_by_role("button", name="Never show this photo", exact=True).click()
        taps += 1
        assert taps == 2, taps
        toast = page.get_by_role("status").filter(has_text="this photo won't show again")
        expect(toast).to_have_text(re.compile(r"Hall: this photo won't show again\.\s*Undo"))
        undo = toast.get_by_role("button", name="Undo", exact=True)
        box, tabs = undo.bounding_box(), page.get_by_role("navigation", name="Main", exact=True).bounding_box()
        assert box["y"] + box["height"] <= tabs["y"] and box["height"] >= 44, (box, tabs)   # above the tabs, a thumb's
        assert_fits_width(page, "Home with the Never show toast")
        # It never comes back: it is on the list, and the Frame leaves it where it may skip it.
        listed = page.request.get(origin + "/v1/operator/never-show", headers={"Authorization": "Bearer " + ADMIN}).json()
        assert [entry["asset_id"] for entry in listed["entries"]] == [house.asset_of("one")]
        _ask(page, "Hall", "Sent, waiting for the Frame")


def test_skip_is_acknowledged_then_presented(page, registry):
    with home_server(registry) as (origin, house):
        pi = _playing_photo(house, registry)
        _open_home(page, origin)
        assert _menu_actions(page, "Hall")[:1] == ["Skip this photo"]
        _more(page, "Hall").click()
        page.get_by_role("menuitem", name="Skip this photo", exact=True).click()
        # Central took it; the Frame has not shown the next photo: never said as done early.
        _ask(page, "Hall", "Sent, waiting for the Frame")
        page.wait_for_timeout(6000)                         # a read or more: still waiting
        _ask(page, "Hall", "Sent, waiting for the Frame")
        house.photo_on(pi, "hall", "two")                   # the next photo, offered and presented
        _ask(page, "Hall", re.compile(rf"Presented · {TIME}"))


def test_skip_absent_when_not_offered(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("hall", "Hall"), ("study", "Study"))
        porch = house.pi("10000000bbbb0002", ("porch", "Porch"))
        house.shows(pi)
        house.shows(porch)
        _earlier(registry, lambda: house.photo_on(pi, "hall", "zero"))
        house.photo_on(pi, "hall", "one")
        house.hand_placed(porch, "porch", "placed")
        _open_home(page, origin)
        assert _menu_actions(page, "Hall") == [*ACTIONS, *MENU_LINKS]
        # Porch shows a photo placed by hand: no Skip and no Previous (the Scene says what plays there), absent and never
        # greyed; Study shows no photo of Central's plan: nothing to ask of its photo at all.
        for name, offered in (("Porch", ["Pause for 1 hour", "Never show this photo"]), ("Study", [])):
            expect(_more(page, name)).to_be_visible(timeout=SOON)
            _more(page, name).click()
            menu = page.get_by_role("menu")
            expect(menu.get_by_role("menuitem")).to_have_text([*offered, *MENU_LINKS])
            expect(menu.locator("[aria-disabled='true'], [data-disabled]")).to_have_count(0)
            page.keyboard.press("Escape")
            expect(menu).to_have_count(0)


def test_pause_and_carry_on(page, registry):
    with home_server(registry) as (origin, house):
        _playing_photo(house, registry)
        _open_home(page, origin)
        assert "Pause for 1 hour" in _menu_actions(page, "Hall")
        _more(page, "Hall").click()
        page.get_by_role("menuitem", name="Pause for 1 hour", exact=True).click()
        # The pause is Central's: its banner, the word stays Showing, and until when.
        banner = _main(page).get_by_role("region", name="Paused", exact=True)
        expect(banner).to_be_visible(timeout=SOON)
        expect(banner.get_by_role("heading")).to_have_text(re.compile(rf"^Paused — by .+ until {TIME}$"))
        expect(banner).to_contain_text("Hall")
        _expect_tile(page, "Hall", "Showing", "ok", re.compile(rf"Paused until {TIME}"))
        assert "Carry on" in _menu_items(page, "Hall") and "Pause for 1 hour" not in _menu_items(page, "Hall")
        # Power wins: under Night off the word is Resting and the banner stays, saying so, with Carry on.
        _altering(page, lambda home: [place["status"].update(word="resting", because={
            "row": "resting", "power": "night-off", "until": None}) for wall in home["walls"] for place in wall["frames"]])
        expect(banner.get_by_role("heading")).to_have_text(re.compile(r"the display is off for Night off$"), timeout=SOON)
        _expect_tile(page, "Hall", POWER["resting"], "ok")
        expect(banner.get_by_role("button", name="Carry on", exact=True)).to_be_visible()
        page.unroute("**" + HOME)
        banner.get_by_role("button", name="Carry on", exact=True).click()
        expect(banner).to_have_count(0, timeout=SOON)
        _expect_tile(page, "Hall", "Showing", "ok")


def test_stale_home_offers_links_only(page, registry):
    with home_server(registry) as (origin, house):
        _playing_photo(house, registry)
        _open_home(page, origin)
        assert _menu_actions(page, "Hall") == [*ACTIONS, *MENU_LINKS]
        page.route("**" + HOME, lambda route: route.abort())
        expect(_tile(page, "Hall")).to_contain_text("Can't tell since", timeout=SOON)
        assert _menu_items(page, "Hall") == MENU_LINKS
        page.unroute("**" + HOME)


def test_back_to_normal_reveals_the_schedule(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("kitchen", "Kitchen"))
        house.shows(pi)
        _open_home(page, origin)
        banner = _main(page).get_by_role("region", name=SCENE["showNow"], exact=True)
        expect(banner.get_by_role("heading")).to_have_text(re.compile(r"^Showing “daily-aa0001”( — by .+)? until you stop it$"))
        expect(banner).to_contain_text("Kitchen")
        _expect_tile(page, "Kitchen", "Showing", "ok", "Show now: daily-aa0001")
        with page.expect_response(lambda response: response.url.endswith("/finish")) as finished:
            banner.get_by_role("button", name="Back to normal", exact=True).click()
        assert finished.value.status == 200, finished.value.text()
        # Natural completion: the Run's last turn plays out (the Scene's 60 s cycle), and the banner stays until the
        # takeover is gone from Central's document.
        house.tick()
        page.wait_for_timeout(6000)
        expect(banner).to_have_count(1)
        registry.clock.wall += 61                            # past the turn, the scheduler's next tick: the Run ends
        house.tick()
        expect(banner).to_have_count(0, timeout=SOON)
        # The schedule's current state, which here has nothing for Kitchen: no Show now on its tile.
        expect(_tile(page, "Kitchen")).not_to_contain_text(SCENE["showNow"], timeout=SOON)


def test_phone_fits_with_every_banner(page, registry):
    page.set_viewport_size({"width": 390, "height": 844})
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi("10000000aaaa0001", ("hall", "Hall"), ("study", "Study"))
        house.shows(pi)
        house.photo_on(pi, "hall", "one")
        house.all_off()
        house.resume("hall")
        response = page.request.post(origin + "/v1/operator/pauses", headers={"Authorization": "Bearer " + ADMIN}, data={
            "request_id": "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c", "frame_ids": ["hall"], "seconds": 3600})
        assert response.status == 200, response.text()
        _open_home(page, origin)
        for name in ("Holds", "Paused", SCENE["showNow"]):
            expect(_main(page).get_by_role("region", name=name, exact=True)).to_be_visible(timeout=SOON)
        assert_fits_width(page, "Home at 390 px with every banner")
        for button in _main(page).locator("section[data-kind]").get_by_role("button").all():
            assert button.bounding_box()["height"] >= 44, button.inner_text()
        page.set_viewport_size({"width": 320, "height": 640})
        assert_fits_width(page, "Home at 320 px with every banner")


def test_frame_page_offers_the_same_actions(page, registry):
    with home_server(registry) as (origin, house):
        _playing_photo(house, registry)
        _open_home(page, origin)
        home = [item for item in _menu_actions(page, "Hall") if item in (*ACTIONS, SHOW_NOW_HERE)]
        visit(page, "#/wall/frames/hall/overview")
        actions = _main(page).get_by_role("group", name="Actions for Hall", exact=True)
        expect(actions.get_by_role("button", name="Skip this photo", exact=True)).to_be_visible(timeout=SOON)
        buttons = [each.inner_text().strip() for each in actions.get_by_role("button").all() if each.inner_text().strip() not in ("", "More")]
        actions.get_by_role("button", name="More actions for Hall", exact=True).click()
        expect(page.get_by_role("menu").get_by_role("menuitem").first).to_be_visible()
        menu = [item.inner_text().strip() for item in page.get_by_role("menu").get_by_role("menuitem").all()]
        page.keyboard.press("Escape")
        assert buttons == ["Skip this photo", "Pause for 1 hour"]
        assert sorted(buttons + menu) == sorted([*home, "Rename"]), (buttons, menu, home)
        # Nothing of a Node's on a Frame view.
        assert not re.search(r"\b(Restart|Reboot)\b", actions.inner_text())
        actions.get_by_role("button", name="Skip this photo", exact=True).click()
        expect(actions.get_by_role("status")).to_contain_text("Sent, waiting for the Frame", timeout=SOON)
