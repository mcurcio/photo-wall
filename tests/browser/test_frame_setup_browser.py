"""Setting a Frame up, on Overview: the toolbox, end to end (decisions 0048, 0066).

The real console and the real Central, with the picture tab's `FakePi`, which presents each drawing
Central sends. So a button works only once Central's own answer says the Frame shows the step.

Mutation probes: enable the buttons before `shown` -> the waiting case fails; keep the sitting when the
tab closes (use-frame-setup.ts) -> the leaving case fails; draw the rest of Overview while a step is
followed (pages/frame-page.tsx) -> the "alone" assertion fails.
"""

import os
import re

import pytest
from console_tasks import connect, open_frame
from operator_harness import operator_server
from playwright.sync_api import expect
from test_console_phone_rules_browser import PHONE, _broken
from test_display_identity import _sql
from test_frame_picture_browser import FRAME, FakePi, _off_thread, _seen
from test_registry import ADMIN

from central.frame_setup.setup_file import built_in
from central.frame_setup.tools import StepId, ToolId
from central.infra.frame_lighting_store import PgHouseLock
from central.infra.room_light_store import PgRoomLights
from central.room_light.model import LightStated, ReportedLight, ReporterRef, TypedColour
from contracts.room_light import Dimmer

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)


def _region(page, name):
    return page.get_by_role("region", name=name, exact=True)


def _rows(registry, query):
    return _off_thread(_sql, registry, query)


WORDS = built_in().steps                # the steps' own words: a change of wording needs no change here
NEXT = "First evening: go on with "
SOFA = ReporterRef(source="home-assistant", address="light.sofa")


def _step(page, step):
    return _region(page, WORDS[step].title)


def _answer(page, step, choice, press=None):
    """Press `choice` of `step`, once the Frame shows it; `press` first does what the step asks for."""
    shown = _step(page, step)
    expect(shown).to_be_visible()
    button = shown.get_by_role("button", name=WORDS[step].buttons[choice], exact=True)
    expect(button).to_be_enabled()
    if press is not None:
        press(shown)
    button.click()


def _start(page, origin):
    connect(page, origin, "wall")
    open_frame(page, FRAME, "overview")
    setup = page.get_by_role("region", name=re.compile("^Set up "))
    expect(setup).to_be_visible()
    return setup


def _tool(setup, tool):
    return setup.get_by_role("button", name=re.compile("^" + re.escape(built_in().tools[tool].name)))


def _through_the_tv(page, setup):
    setup.get_by_role("button", name="First evening: start with The TV's settings", exact=True).click()
    _answer(page, StepId.TV_SETTINGS, "next", lambda step: step.get_by_role("radio", name="Done", exact=True).first.click())
    setup.get_by_role("button", name=NEXT + "Does it hold?", exact=True).click()
    _answer(page, StepId.HANG, "yes")
    _answer(page, StepId.HOLDS_FIX, "next")
    _answer(page, StepId.HOLDS, "same")
    setup.get_by_role("button", name=NEXT + "Black", exact=True).click()
    _answer(page, StepId.BLACK, "yes")
    setup.get_by_role("button", name=NEXT + "Fine detail", exact=True).click()


def test_the_first_evening_from_the_tv_to_before_and_after(page, registry):
    """The big button goes through the tools in order: the TV by its own pictures, one card match, the greys, the difference."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _through_the_tv(page, setup)
        # One step is alone on the tab, with what the Frame should look like.
        expect(setup).to_have_count(0)
        expect(_step(page, StepId.BAND).get_by_role("img", name=WORDS[StepId.BAND].right.caption, exact=True)).to_be_visible()
        _answer(page, StepId.BAND, "even")
        _answer(page, StepId.LINES, "clean")
        setup.get_by_role("button", name=NEXT + "Contrast and color", exact=True).click()
        _answer(page, StepId.WHITES, "all")
        setup.get_by_role("button", name=NEXT + "Brightness, against paper", exact=True).click()
        _answer(page, StepId.HANG, "yes")
        _answer(page, StepId.PAPER, "same")
        _answer(page, StepId.DARK, "yes")
        _answer(page, StepId.HOLDS, "same")
        _answer(page, StepId.TV_PHOTO, "done")
        setup.get_by_role("button", name=NEXT + "Tonight's room", exact=True).click()
        _answer(page, StepId.REACHES, "tick")
        _answer(page, StepId.HANG, "yes")
        _answer(page, StepId.ROOM, "close-enough")
        _answer(page, StepId.COLOUR, "same")
        expect(setup).to_contain_text(built_in().endings["rough"])
        setup.get_by_role("button", name=NEXT + "Greys", exact=True).click()
        _answer(page, StepId.GREYS, "none")
        setup.get_by_role("button", name=NEXT + "See the difference", exact=True).click()
        _answer(page, StepId.DIFFERENCE, "swap")
        _answer(page, StepId.DIFFERENCE_BEFORE, "swap")
        _answer(page, StepId.DIFFERENCE, "good")
        expect(setup).to_contain_text("The first evening is done.")
        expect(setup.get_by_role("button", name=re.compile("^First evening"))).to_have_count(0)
    kinds = [row["kind"] for row in _rows(registry, "SELECT kind FROM setup_matches")]
    assert {"settings", "black", "plainest", "steady", "brightness", "white", "lines", "room", "greys", "difference"} <= set(kinds)
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings WHERE ended IS NULL") == []


def test_a_tool_opens_out_of_order_and_one_that_cant_be_told_ends_nothing(page, registry):
    """Patches that stay are asked once more, then the setup goes on; any tool can be next."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _tool(setup, ToolId.GREY_BAND).click()
        better = page.get_by_role("button", name=WORDS[StepId.BETTER_AFTER].buttons["anyway"], exact=True)
        expect(better).to_be_enabled()
        better.click()
        _answer(page, StepId.BAND, "patchy")
        _answer(page, StepId.BAND_FIX, "next")
        _answer(page, StepId.BAND_AGAIN, "patchy")
        _answer(page, StepId.LINES, "clean")
        expect(_tool(setup, ToolId.GREY_BAND)).to_contain_text("Hearth does without it")
        expect(_tool(setup, ToolId.GREYS)).to_contain_text("Skipped")
        _tool(setup, ToolId.SEAT).click()
        for step in (StepId.SEAT_GLASS, StepId.SEAT_EVEN, StepId.SEAT_ANGLE):
            _answer(page, step, "cant-tell")
        expect(setup.get_by_role("button", name="First evening: go on with The TV's settings", exact=True)).to_be_visible()


def test_each_step_holds_to_the_phone_rules_with_stop_in_one_place(page, registry):
    """A person walks up to the wall with the phone: Stop never moves from step to step (mutation probe:
    give Stop to Section's `beside` -> it follows the title's length)."""
    page.set_viewport_size(PHONE)
    _seen(registry)
    stops, broken = set(), []
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        broken += [f"the list: {line}" for line in _broken(page)]
        _tool(setup, ToolId.TV_SETTINGS).click()
        _holds(page, StepId.TV_SETTINGS, "next", stops, broken)
        for tool, steps in ((ToolId.HOLDS, ((StepId.HANG, "yes"), (StepId.HOLDS_FIX, "next"), (StepId.HOLDS, "same"))), (ToolId.BLACK, ((StepId.BLACK, "yes"),)), (ToolId.WHITES, ((StepId.WHITES, "all"),)), (ToolId.BRIGHTNESS, (
                (StepId.HANG, "yes"), (StepId.PAPER, "same"), (StepId.DARK, "yes"), (StepId.HOLDS, "same"), (StepId.TV_PHOTO, "done")))):
            _tool(setup, tool).click()
            for step, choice in steps:
                _holds(page, step, choice, stops, broken)
    assert not broken, "\n".join(broken)
    assert len(stops) == 1, stops


def _holds(page, step, choice, stops, broken):
    shown = _step(page, step)
    expect(shown.get_by_role("button", name=WORDS[step].buttons[choice], exact=True)).to_be_enabled()
    stops.add(round(shown.get_by_role("button", name="Stop for now", exact=True).bounding_box()["x"]))
    broken += [f"{step}: {line}" for line in _broken(page)]
    _answer(page, step, choice)


def test_a_step_waits_for_the_frame_and_leaving_gives_the_photos_back(page, registry):
    _seen(registry)
    with FakePi(registry) as pi, operator_server(registry.db, registry.clock) as origin:
        pi.presenting = False
        setup = _start(page, origin)
        _tool(setup, ToolId.TV_SETTINGS).click()
        ready = page.get_by_role("button", name=WORDS[StepId.TV_SETTINGS].buttons["next"], exact=True)
        expect(ready).to_be_disabled()
        page.wait_for_timeout(1500)
        expect(ready).to_be_disabled()
        pi.presenting = True
        expect(ready).to_be_enabled()

        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            page.get_by_role("tab", name="Hardware", exact=True).click()
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings WHERE ended IS NULL") == []


def test_a_page_that_was_left_keeps_what_was_said_and_says_why_the_tool_closed(page, registry):
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _tool(setup, ToolId.TV_SETTINGS).click()
        done = _step(page, StepId.TV_SETTINGS).get_by_role("radio", name="Done", exact=True)
        for line in (0, 1):
            with page.expect_response(lambda response: response.url.endswith("/setup/said") and response.ok):
                done.nth(line).click()
        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            page.get_by_role("tab", name="Hardware", exact=True).click()
        page.get_by_role("tab", name="Overview", exact=True).click()
        expect(setup).to_contain_text(re.compile("The TV's settings closed .*, when its page was left.*What you said of each setting is kept"))
        _tool(setup, ToolId.TV_SETTINGS).click()
        expect(done.nth(0)).to_be_checked()
        expect(done.nth(1)).to_be_checked()
        expect(done.nth(2)).not_to_be_checked()
        page.get_by_role("button", name="Stop for now", exact=True).click()
        expect(setup).to_be_visible()
        expect(setup).not_to_contain_text("when its page was left")


def test_an_open_page_says_why_its_tool_closed_and_shows_what_another_phone_said(page, registry):
    """Mutation probe: take `closed` out of `take` in use-frame-setup.ts -> the page says another one closed it."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _tool(setup, ToolId.TV_SETTINGS).click()
        radios = _step(page, StepId.TV_SETTINGS).get_by_role("radio")
        expect(radios.first).to_be_enabled()
        control = next(line.control for line in built_in().checklist)
        said = page.request.put(f"{origin}/v1/operator/frames/{FRAME}/setup/said", data={"control": control, "said": "greyed-out"},
                                headers={"Authorization": "Bearer " + ADMIN})
        assert said.ok, said.text()
        expect(radios.nth(2)).to_be_checked()
        _rows(registry, "UPDATE frame_setup_sittings SET lease_until=lease_until-700 RETURNING 1")
        expect(setup).to_contain_text("because its page was closed or asleep for too long. What you said of each setting is kept.")

        _tool(setup, ToolId.TV_SETTINGS).click()
        expect(radios.nth(2)).to_be_checked()
        [seen] = _rows(registry, "SELECT display_id FROM outputs WHERE display_id IS NOT NULL")
        _rows(registry, "UPDATE outputs SET display_id=NULL WHERE display_id IS NOT NULL RETURNING 1")
        expect(radios).to_have_count(0)
        _rows(registry, f"UPDATE outputs SET display_id='{seen['display_id']}' WHERE output_id='HDMI-A-1' RETURNING 1")  # noqa: S608
        expect(setup).to_contain_text("because the TV it was for went away", timeout=15000)


def _slow(page, path, hold):
    """Hold the answers of `path` back for `hold` ms, after Central gave them."""
    def later(route):
        answer = route.fetch()
        page.wait_for_timeout(hold)
        route.fulfill(response=answer)
    page.route(f"**/setup/{path}", later)


def test_stop_and_leaving_count_while_an_answer_is_on_its_way(page, registry):
    """Mutation probe: drop `stopping` or `left` in use-frame-setup.ts -> the tool stays open."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _tool(setup, ToolId.SEAT).click()
        _slow(page, "answer", 800)
        _answer(page, StepId.SEAT_GLASS, "no")
        page.get_by_role("button", name="Stop for now", exact=True).click()
        expect(setup).to_be_visible()
        assert _rows(registry, "SELECT 1 FROM frame_setup_sittings WHERE ended IS NULL") == []

        _slow(page, "open", 1200)
        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            _tool(setup, ToolId.SEAT).click()
            page.get_by_role("tab", name="Hardware", exact=True).click()
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings WHERE ended IS NULL") == []


def test_a_match_that_started_again_says_why_and_can_carry_on(page, registry):
    """A lamp changes between two presses: what it did, the way back in one press, and the choice on the list."""
    def house():
        lights = PgRoomLights(registry.db, PgHouseLock())
        lights.save_room_light("sofa", ReportedLight(name="Sofa lamp", reporter=SOFA, colour=TypedColour(kelvin=2700)), by="console")
        return lights
    lights = _off_thread(house)
    def say(level):
        _off_thread(lights.record_light_state, SOFA, LightStated(state=Dimmer(on=True, brightness=level), colour=None))
    say(.8)
    page.set_viewport_size(PHONE)
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _tool(setup, ToolId.ROOM).click()
        page.get_by_role("button", name=WORDS[StepId.BETTER_AFTER].buttons["anyway"], exact=True).click()
        _answer(page, StepId.REACHES, "tick")
        _answer(page, StepId.HANG, "yes")
        _answer(page, StepId.ROOM, "dimmer")
        step = _step(page, StepId.ROOM)
        brighter = step.get_by_role("button", name=WORDS[StepId.ROOM].buttons["brighter"], exact=True)
        expect(brighter).to_be_enabled()
        # As if the tool was opened a minute ago: a lamp that changes sooner holds the buttons until 30 s have gone.
        _rows(registry, "UPDATE frame_setup_sittings SET lamps_at = lamps_at - 60 RETURNING 1")
        say(.3)
        brighter.scroll_into_view_if_needed()
        brighter.click()
        # Pressed with the eyes on the wall: the word comes into view by itself, and a press more does not take it away.
        way_back = step.get_by_role("button", name="Carry on where I was", exact=True)
        expect(way_back).to_be_in_viewport()
        expect(step.get_by_role("heading", name=WORDS[StepId.ROOM].title, exact=True)).to_be_in_viewport()
        brighter.click()
        expect(brighter).to_be_enabled()
        expect(way_back).to_be_visible()
        expect(step).to_contain_text("Sofa lamp went from 80 % to 30 % while you matched, so this match started again")
        way_back.click()
        expect(step).not_to_contain_text("started again")
        expect(way_back).to_have_count(0)
        _answer(page, StepId.ROOM, "close-enough")
        _answer(page, StepId.COLOUR, "same")
        setup.get_by_role("button", name="If a light changes during a match: carry on", exact=True).click()
        setup.get_by_role("radio", name="Start the match again", exact=True).click()
        expect(setup.get_by_role("button", name="If a light changes during a match: start the match again", exact=True)).to_be_visible()
    assert _rows(registry, "SELECT light_changes FROM frame_setup_choices")[0]["light_changes"] == "start-again"
