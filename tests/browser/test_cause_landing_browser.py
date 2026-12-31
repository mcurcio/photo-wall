"""Find the cause (decision 0038; owner's answer N3 = A, 2026-12-11): followed from Home for every cause a Frame has,
to the page that says it, in the window, on a wide screen and a phone (`CAUSES`, held whole against Central's codes
by tests/test_frame_status_policy.py); and the fix within two presses. A Node's page opens at the part its address names,
once, and each place a Frame's cause is stated says the cause and what to do about it, in the window.

Against Central's real routes, with what each Node states through Central's link store (home_house.py);
only House › Lights' doubts, the planning pass's issues and the Player's readiness failures are handed
to the page, with their contracts' shapes. Every assertion is behavioural (role, text, focus, geometry).
"""

import os
import re

import pytest
from console_tasks import cause_link, connect, house_problems, look_rows, visit
from home_house import RUN, home_server
from playwright.sync_api import expect
from support.node_statements import (
    DARK,
    black_port,
    display_state,
    frame_report,
    port_out,
    port_state,
)
from test_central_error_console_browser import UPDATE_GALLERIA, _serve

from central.coordination import Coordinator
from central.frame_status.policy import CONTINUATION_LIMIT_SECONDS
from central.planner import Diagnostic
from central.runtime import Contribution, Scene
from contracts.layers import DisplayWord, PlayerNote, PlayerReason, PlayerWord, PortReason
from contracts.node_output import Power, PowerResult

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SERIAL = "10000000aaaa0001"
SIZES = [pytest.param({"width": 1280, "height": 800}, id="desk"), pytest.param({"width": 390, "height": 844}, id="phone")]
PARTS = {"node": "Node", "player": "Player", "HDMI-A-1": "HDMI 1", "HDMI-A-2": "HDMI 2"}
SOON = 15_000                       # ms: the page reads the lights in doubt every 5 s
# The Node's own time (support/node_statements.py `SINCE`), in the house's zone and the browser's locale.
SINCE = r" since .*08:10, by the Node's clock"


def _region(page, name):
    return page.get_by_role("region", name=name, exact=True)


def _hosts_read_again(page):
    """The page reads the Nodes at once, as when its tab is shown again (polledRead.js)."""
    with page.expect_response(lambda response: response.url.endswith("/node/hosts")):
        page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")


def _assert_landed(page, name):
    """`name`'s heading holds the focus, at the top of the window."""
    heading = page.get_by_role("heading", name=name, exact=True)
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport(ratio=1)
    page.wait_for_function("() => { const { top } = document.activeElement.getBoundingClientRect(); return top >= 0 && top < 60; }")


def _house(house):
    """A Node that feeds Kitchen on HDMI 1 and Hall on HDMI 2, both showing."""
    house.hub()
    pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
    house.host_starts(pi)
    house.shows(pi)
    return pi


def _player_says_why(house, pi, reason):
    """Kitchen is dark, with the Player's `reason`."""
    house.port_says(pi, black_port())
    house.reports(pi, frame_report("kitchen", showing=False, not_drawn=reason), frame_report("hall", "HDMI-A-2"))


def _snapshot(page, change):
    """The operator snapshot with `change(body)` made to it."""
    def altered(route):
        response = route.fetch(headers=route.request.headers)
        body = response.json()
        if response.ok:                     # refused until the page has signed in
            change(body)
        route.fulfill(response=response, json=body)

    page.route("**/v1/operator/snapshot", altered)


# --- Every cause, from Home to the words that say it --------------------------------------------------

SCENE = "evening"


def _scene(house):
    """A Scene on both Frames the console can edit, its one Photo source no longer saved."""
    Coordinator(house.db, house.registry.clock).runtime.command("set_scene", Scene(
        scene_id=SCENE, loop=True, cycle_seconds=60, contributions=tuple(
            Contribution(target=f"frame:{frame_id}", role=frame_id, kind="media", source_refs=("daily:1",))
            for frame_id in ("kitchen", "hall"))), by="console")


def _planned(code, **more):
    def set_up(house, pi, page):
        _scene(house)
        house.planned(Diagnostic(code=code, scene_id=SCENE, **more))
    return set_up


def _dark(code):
    return lambda house, pi, page: house.verdict(pi, kitchen=code)


def _says(reason):
    return lambda house, pi, page: _player_says_why(house, pi, reason)


def _cannot_draw(house, pi, page):
    house.player_says(pi, PlayerWord.RUNNING, RUN, notes=(PlayerNote.CANNOT_DRAW,))
    _player_says_why(house, pi, PlayerReason.PLAYER_CANNOT_DRAW)


def _display(result):
    def set_up(house, pi, page):
        house.all_off()
        house.resume("hall")
        house.display_answers(pi, "kitchen", result, Power.OFF)
        house.display_says(pi, display_state(word=DisplayWord.CANT_TELL if result is PowerResult.DID_NOT_ANSWER
                                             else DisplayWord.ANOTHER_INPUT, last_power_change=result))
    return set_up


def _behind(house, pi, page):
    since = house.registry.clock.utc() - 2 * CONTINUATION_LIMIT_SECONDS
    house.reports(pi, frame_report("kitchen", continuing_since=since), frame_report("hall", "HDMI-A-2"))


def _light_in_doubt(house, pi, page):
    house.impeded(pi, "kitchen", "family-room-lights")
    _serve(page, errors={"in_doubt": [{"source": "home-assistant", "address": "light.family_room", "called": "light.family_room", "lights": ["family-room-lights"],
                                       "doubt": {"reason": "cant-read", "since": 1_791_000_000}, "frames": ["kitchen"],
                                       "what_to_do": UPDATE_GALLERIA}]})


# The cause, what brings it about, where Home leads (the Node's parts by their name), and what stands there.
CAUSES = {
    "the Node offline": (lambda house, pi, page: house.unreached(pi), "node", r"Offline$"),
    "the Player untold": (lambda house, pi, page: house.player_says(pi, PlayerWord.CANT_TELL, None), "player", r"Can't tell$"),
    "the Player stopped": (_dark("app_absent"), "player", r"Stopped$"),
    "the Player not responding": (_dark("app_unresponsive"), "player", r"Not responding$"),
    "out of open files": (_dark("app_descriptor_limit"), "player", r"Out of open files"),
    "could not start drawing": (_cannot_draw, "player", r"Could not start drawing"),
    "the port not reached": (_dark("screen_not_told"), "HDMI-A-1", r"the Player has not reached this port"),
    "a photo not drawn": (_says(PlayerReason.PHOTO_CANNOT_BE_DRAWN), "HDMI-A-1", r"the Player could not draw the photo"),
    "a photo not arrived": (_says(PlayerReason.PHOTO_NOT_ARRIVED), "HDMI-A-1", r"the photo has not arrived"),
    "no time": (_says(PlayerReason.NO_TIME), "HDMI-A-1", r"the Player has no time from Central"),
    "the display unplugged": (lambda house, pi, page: house.port_says(pi, port_out()), "HDMI-A-1", r"Disconnected$"),
    "another input": (_display(PowerResult.ANOTHER_INPUT), "HDMI-A-1", r"On another input"),
    "a display that did not answer": (_display(PowerResult.DID_NOT_ANSWER), "HDMI-A-1",
                                      r"It did not answer when it was asked to turn off"),
    "no instruction": (_dark("no_frame_placed"), "#/hardware", r"No instructions sent"),
    "a plan cut short": (_planned("intent_refused", target="frame:kitchen"), "#/hardware", r"Could not plan everything"),
    "played past the limit": (_behind, "#/hardware", r"Behind on instructions"),
    "a light in doubt": (_light_in_doubt, "#/lights", r"Family Room Lights: Can't read since"),
    "no photo fits": (_planned("no_eligible_candidates", target="frame:kitchen"), f"#/scenes/{SCENE}/edit/photos",
                      r"Kitchen: no photo fits it"),
    "no photo free": (_planned("no_photo_free", target="frame:kitchen"), f"#/scenes/{SCENE}/edit/photos",
                      r"Kitchen: every photo that fits is on another Frame"),
    "a photo not prepared": (_planned("asset_preparation_failed", target="frame:kitchen", source_ref="daily"),
                             f"#/scenes/{SCENE}/edit/photos", r"A photo of daily could not be prepared"),
    "a Photo source gone": (_planned("source_missing", target="frame:kitchen", source_ref="daily"),
                            f"#/scenes/{SCENE}/edit/photos", r"\(no longer saved\)"),
}


@pytest.mark.parametrize("cause", CAUSES)
def test_find_the_cause_leads_from_home_to_the_words_that_say_it(page, registry, cause):
    """Mutation probe: serve a part of another layer (central/frame_status/policy.py `STATED_BY`) -> that row fails."""
    set_up, where, words = CAUSES[cause]
    page.emulate_media(reduced_motion="reduce")
    with home_server(registry) as (origin, house):
        pi = _house(house)
        set_up(house, pi, page)
        connect(page, origin, "home")
        for size in ({"width": 1280, "height": 800}, {"width": 390, "height": 844}):
            page.set_viewport_size(size)
            visit(page, "#/home")
            link = cause_link(page.get_by_role("main"), "Kitchen")
            href = where if where.startswith("#") else f"#/hardware/{pi.device_id}/{where}"
            expect(link).to_have_attribute("href", href, timeout=SOON)
            link.click()
            scope = page.get_by_role("main")
            if where in PARTS:
                _assert_landed(page, PARTS[where])
                scope = _region(page, PARTS[where])
            expect(scope.get_by_text(re.compile(words)).filter(visible=True).first).to_be_in_viewport(ratio=1, timeout=SOON)


@pytest.mark.parametrize(("set_up", "words"), [
    (lambda house: house.hub(reachable=False), "Can't reach any Node"),
    (lambda house: house.planned(Diagnostic(code="intent_refused")), "Could not plan everything"),
], ids=["hub", "plan"])
def test_a_house_cards_one_link_leads_to_central(page, registry, set_up, words):
    with home_server(registry) as (origin, house):
        _house(house)
        set_up(house)
        connect(page, origin, "home")
        expect(look_rows(page)).to_have_count(0)
        house_problems(page).get_by_role("link", name="See Central", exact=True).click(timeout=SOON)
        expect(page.get_by_role("region", name="Central", exact=True).get_by_text(words)).to_be_in_viewport()


@pytest.mark.parametrize("size", SIZES)
def test_the_fix_is_two_presses_from_home(page, registry, size):
    """The moment of truth: Find the cause, then the button there, without a scroll."""
    page.set_viewport_size(size)
    with home_server(registry) as (origin, house):
        pi = _house(house)
        house.verdict(pi, kitchen="app_absent")
        connect(page, origin, "home")
        cause_link(page.get_by_role("main"), "Kitchen").click(timeout=SOON)                                    # 1
        restart = _region(page, "Player").get_by_role("button", name="Restart Player", exact=True)
        expect(restart).to_be_in_viewport(ratio=1)
        with page.expect_response(lambda each: each.url.endswith("/player-restarts") and each.request.method == "POST") as sent:
            restart.click()                                                                                    # 2
        assert sent.value.status == 200
        request_id = house.run_restart(pi)
        house.restart_done(pi, request_id)
        house.verdict(pi)

        # A photo that cannot be drawn: the port says so, and its link lands on the same button.
        _player_says_why(house, pi, PlayerReason.PHOTO_CANNOT_BE_DRAWN)
        visit(page, "#/home")
        cause_link(page.get_by_role("main"), "Kitchen").click(timeout=SOON)                                    # 1
        _region(page, "HDMI 1").get_by_role("link", name="See Player", exact=True).click()                     # 2
        expect(restart).to_be_in_viewport(ratio=1)

        # Offline: what to do is in the window (there is nothing to press).
        house.unreached(pi)
        visit(page, "#/home")
        link = cause_link(page.get_by_role("main"), "Kitchen")
        expect(link).to_have_attribute("href", f"#/hardware/{pi.device_id}/node", timeout=SOON)
        link.click()
        expect(_region(page, "Node").get_by_text("Check that it has power and that its network is up.")).to_be_in_viewport(
            ratio=1, timeout=2 * SOON)


def test_a_photo_source_gone_is_changed_where_the_link_lands(page, registry):
    with home_server(registry) as (origin, house):
        _house(house)
        _scene(house)
        house.planned(Diagnostic(code="source_missing", target="frame:kitchen", scene_id=SCENE, source_ref="daily"))
        connect(page, origin, "home")
        cause_link(page.get_by_role("main"), "Kitchen").click(timeout=SOON)                                    # 1
        gone = page.get_by_role("article", name="daily (no longer saved)", exact=True)
        choose = gone.get_by_role("checkbox", name="Choose daily", exact=True)
        expect(choose).to_be_in_viewport(ratio=1)
        choose.click()                                                                                         # 2
        expect(gone).to_have_count(0)


# --- How each place opens, and what it says ---------------------------------------------------------------

@pytest.mark.parametrize("size", SIZES)
def test_a_nodes_page_opens_at_the_part_its_address_names_once(page, registry, size):
    """Mutation probes: focus at every read -> the second read moves the page, fails; land before the
    layers are read -> no heading holds the focus, fails."""
    page.set_viewport_size(size)
    page.emulate_media(reduced_motion="reduce")
    with home_server(registry) as (origin, house):
        pi = _house(house)
        connect(page, origin)
        for part, name in PARTS.items():
            visit(page, f"#/hardware/{pi.device_id}/{part}")
            _assert_landed(page, name)

        # Once: the reader scrolls back and goes on, and the next reads leave the page there.
        page.evaluate("() => { window.scrollTo(0, 0); document.activeElement.blur(); }")
        for _ in range(2):
            _hosts_read_again(page)
        page.wait_for_timeout(200)          # the read's render
        assert page.evaluate("() => [window.scrollY, document.activeElement === document.body]") == [0, True]

        # A part the page does not draw: its top, and nothing said, wherever the last page was.
        visit(page, f"#/hardware/{pi.device_id}/player")
        _assert_landed(page, "Player")
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-9")
        page.wait_for_function("() => window.scrollY === 0")
        expect(page.get_by_role("main").get_by_text("HDMI-A-9")).to_have_count(0)


def test_a_part_is_landed_on_after_a_page_load_too_and_again_from_its_own_link(page, registry):
    """"See Player" on a page opened at its Player changes no address, and still leads there. Reduced motion:
    Playwright jumps to the link it clicks, and a jump made while the page still glides cancels the next glide."""
    page.emulate_media(reduced_motion="reduce")
    with home_server(registry) as (origin, house):
        pi = _house(house)
        house.verdict(pi, kitchen="screen_not_told")
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/player")
        _assert_landed(page, "Player")
        page.reload()
        _assert_landed(page, "Player")
        _region(page, "HDMI 1").get_by_role("link", name="See Player", exact=True).click()
        _assert_landed(page, "Player")


def test_a_part_waits_for_the_first_read_that_answers(page, registry):
    """Central does not answer the first read: the page waits at its top, and opens at the part once the
    Node is read. Mutation probe: land before the read -> the visit is spent on a part not drawn yet, fails."""
    with home_server(registry) as (origin, house):
        pi = _house(house)
        page.route("**/v1/operator/node/hosts", lambda route: route.fulfill(status=503, json={"error": "store_unavailable"}))
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-1")
        expect(_region(page, "Player")).to_be_visible()
        expect(_region(page, "HDMI 1")).to_have_count(0)
        assert page.evaluate("() => window.scrollY") == 0
        page.unroute("**/v1/operator/node/hosts")
        _hosts_read_again(page)
        _assert_landed(page, "HDMI 1")


@pytest.mark.parametrize(("reason", "why", "then", "link"), [
    (PortReason.NO_PLAYER, "the Player has not reached this port.", "If this stays, restart the Player.", "See Player"),
    (PlayerReason.PHOTO_CANNOT_BE_DRAWN, "the Player could not draw the photo.", "If this stays, restart the Player.", "See Player"),
    (PlayerReason.NO_TIME, "the Player has no time from Central, so it cannot start the show.",
     "It gets the time when it connects to Central. If this stays, restart the Player.", "See Player"),
    (PlayerReason.PHOTO_NOT_ARRIVED, "the photo has not arrived.", "It comes from Central. If this stays,", "see Central"),
])
def test_a_dark_port_says_why_since_when_and_what_to_do(page, registry, reason, why, then, link):
    """Gaps 3 and 4, and the time, which is the Node's. Mutation probe: say it as Central's -> fails."""
    page.set_viewport_size({"width": 390, "height": 844})
    with home_server(registry) as (origin, house):
        pi = _house(house)
        if isinstance(reason, PortReason):
            house.port_says(pi, black_port(why_nothing=reason))
        else:
            _player_says_why(house, pi, reason)
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-1")
        _assert_landed(page, "HDMI 1")
        port = _region(page, "HDMI 1")
        line = port.get_by_text(re.compile(f"No picture{SINCE}: {re.escape(why)}"))
        expect(line).to_be_in_viewport(ratio=1)
        expect(port.get_by_text(then)).to_be_in_viewport(ratio=1)
        expect(port.get_by_role("link", name=link, exact=True)).to_have_attribute(
            "href", f"#/hardware/{pi.device_id}/player" if link == "See Player" else "#/hardware")
        # Whose a Frame's own time is, where the Node's stands, and nowhere else.
        port.get_by_text("Details of HDMI 1", exact=True).click()
        expect(port.get_by_text("A Frame's own time is when Central first recorded it, so it can be a little later.")).to_be_visible()
        expect(_region(page, "HDMI 2").get_by_text(re.compile("Frame's own time"))).to_have_count(0)


def test_a_display_that_did_not_answer_says_so_in_the_window(page, registry):
    """Gap 5: it read only "Can't tell"."""
    with home_server(registry) as (origin, house):
        pi = _house(house)
        house.all_off()
        house.display_answers(pi, "kitchen", PowerResult.DID_NOT_ANSWER, Power.OFF)
        house.port_says(pi, port_state())
        house.display_says(pi, display_state(word=DisplayWord.CANT_TELL, last_power_change=PowerResult.DID_NOT_ANSWER))
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-1")
        _assert_landed(page, "HDMI 1")
        port = _region(page, "HDMI 1")
        expect(port.get_by_text("It did not answer when it was asked to turn off.")).to_be_in_viewport(ratio=1)
        expect(port.get_by_role("link", name="Test its power", exact=True)).to_have_attribute(
            "href", "#/wall/frames/kitchen/power")


def test_what_the_player_could_not_do_with_a_photo_stands_under_its_ports_details(page, registry):
    """Gap 6, for the Frame on this port alone, with its age on Central's clock. Dropped with the Node."""
    def failed(body):
        body["readiness_diagnostics"] = [
            {"frame_id": "kitchen", "output_id": "HDMI-A-1", "failure_code": "decode", "received_at": body["read_at"] - 120}]

    with home_server(registry) as (origin, house):
        pi = _house(house)
        _snapshot(page, failed)
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-1")
        _assert_landed(page, "HDMI 1")
        port = _region(page, "HDMI 1")
        port.get_by_text("Details of HDMI 1", exact=True).click()
        line = port.get_by_text(re.compile("Last photo not ready, 2 min ago: The Player could not decode a photo or video"))
        expect(line).to_be_in_viewport(ratio=1)
        expect(_region(page, "HDMI 2").get_by_text(re.compile("could not decode"))).to_have_count(0)
        house.unreached(pi)
        _hosts_read_again(page)
        expect(line).to_have_count(0)


def test_house_lights_says_the_light_in_doubt_first_with_what_to_do_and_its_frames(page, registry):
    """Gap 1: the light that blacks a Frame, at the top of the page the link opens, with no link to itself."""
    with home_server(registry) as (origin, house):
        _house(house)
        errors = {"in_doubt": [{"source": "home-assistant", "address": "light.family_room", "called": "light.family_room", "lights": ["family-room-lights"],
                                "doubt": {"reason": "cant-read", "since": 1_791_000_000}, "frames": ["kitchen"],
                                "what_to_do": UPDATE_GALLERIA}]}
        _serve(page, errors=errors)
        connect(page, origin)
        visit(page, "#/lights")
        doubts = page.get_by_role("group", name="Room lights in doubt", exact=True)
        expect(doubts).to_contain_text(re.compile(r"Family Room Lights: Can't read since \S+ \d"))
        expect(doubts).to_contain_text(f"{UPDATE_GALLERIA}.")
        expect(doubts).to_be_in_viewport(ratio=1)
        expect(doubts.get_by_role("link", name="Kitchen", exact=True)).to_have_attribute(
            "href", "#/wall/frames/kitchen/overview")
        expect(doubts.get_by_role("link", name=re.compile("House › Lights"))).to_have_count(0)
        table = page.get_by_role("table", name="In the house", exact=True)
        expect(table).to_be_visible()
        assert doubts.bounding_box()["y"] < table.bounding_box()["y"]
        # Nothing in doubt: nothing drawn.
        page.unroute("**/v1/operator/central-errors")
        _serve(page, errors={"in_doubt": []})
        expect(doubts).to_have_count(0, timeout=SOON)


def test_a_scenes_photos_step_says_which_frame_got_no_photo(page, registry):
    """Gap 2, of this Scene alone, above the Photo sources."""
    with home_server(registry) as (origin, house):
        _house(house)
        _scene(house)

        def unplanned(body):
            body["planning"] = {"since": body["read_at"] - 60, "issues": [
                {"code": "no_eligible_candidates", "target": "frame:kitchen", "scene_id": SCENE, "run_id": "r",
                 "source_ref": None, "reason": None},
                {"code": "no_photo_free", "target": "frame:hall", "scene_id": "another", "run_id": "r",
                 "source_ref": None, "reason": None}]}

        _snapshot(page, unplanned)
        connect(page, origin)
        visit(page, f"#/scenes/{SCENE}/edit/photos")
        said = page.get_by_role("list", name="What could not be shown", exact=True)
        expect(said).to_have_text("Kitchen: no photo fits it.")
        expect(said).to_be_in_viewport(ratio=1)
        expect(page.get_by_text(re.compile("From the last planning pass, the same since"))).to_be_visible()
        sources = page.get_by_role("group", name="Photo sources", exact=True)
        assert said.bounding_box()["y"] < sources.bounding_box()["y"]


def test_a_scene_central_refused_says_why_where_open_the_scene_lands(page, registry):
    """Finding of the fix round: the refusal's reason was served and drawn nowhere."""
    with home_server(registry) as (origin, house):
        _house(house)
        _scene(house)

        def refused(body):
            body["planning"] = {"since": body["read_at"] - 60, "issues": [
                {"code": "intent_refused", "target": None, "scene_id": SCENE, "run_id": "r", "source_ref": None,
                 "reason": "Its Frames have no common size"}]}

        _snapshot(page, refused)
        connect(page, origin)
        visit(page, f"#/scenes/{SCENE}/edit/photos")
        said = page.get_by_role("list", name="What could not be shown", exact=True)
        expect(said).to_have_text("Central could not plan it: Its Frames have no common size.")
        expect(said).to_be_in_viewport(ratio=1)


def test_every_reason_a_port_is_dark_is_worded(page, registry):
    """No code a Node states leaves the port's section without a "No picture" or the way to whoever says."""
    with home_server(registry) as (origin, house):
        pi = _house(house)
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}/HDMI-A-1")
        port = _region(page, "HDMI 1")
        for code, (_, reason) in DARK.items():
            if not isinstance(reason, PlayerReason):
                continue
            _player_says_why(house, pi, reason)
            _hosts_read_again(page)
            expect(port.get_by_text(re.compile("^No picture since")), code).to_be_visible()
            expect(port).not_to_contain_text(reason.value)
