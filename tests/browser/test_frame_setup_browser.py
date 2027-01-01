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

from central.frame_setup.setup_file import built_in
from central.frame_setup.tools import StepId, ToolId
from central.infra.setup_file_store import PgSetupFiles
from central.infra.transactions import PgTransactions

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


def _square(page, number):
    square = _step(page, StepId.BLACK).get_by_role("button", name=f"Square {number}", exact=True)
    expect(square).to_be_enabled()
    square.click()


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
    _answer(page, StepId.TV_PHOTO, "done")
    setup.get_by_role("button", name=NEXT + "Black", exact=True).click()
    _square(page, 3)
    _answer(page, StepId.BLACK_STILL, "yes")
    setup.get_by_role("button", name=NEXT + "The grey band", exact=True).click()


def test_the_first_evening_from_the_tv_to_before_and_after(page, registry):
    """The big button goes through the tools in order: the TV, one card match, the greys, the difference."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        _through_the_tv(page, setup)
        # One step is alone on the tab, with what the Frame should look like.
        expect(setup).to_have_count(0)
        expect(_step(page, StepId.BAND).get_by_role("img", name=WORDS[StepId.BAND].right.caption, exact=True)).to_be_visible()
        _answer(page, StepId.BAND, "even")
        setup.get_by_role("button", name=NEXT + "Does it hold?", exact=True).click()
        _answer(page, StepId.HOLDS, "same")
        setup.get_by_role("button", name=NEXT + "Brightness, against paper", exact=True).click()
        _answer(page, StepId.HANG, "yes")
        _answer(page, StepId.BRIGHTNESS, "close-enough")
        _answer(page, StepId.COLOUR, "same")
        expect(setup).to_contain_text("white on the screen matches paper")
        setup.get_by_role("button", name=NEXT + "Greys", exact=True).click()
        _answer(page, StepId.GREYS, "none")
        setup.get_by_role("button", name=NEXT + "See the difference", exact=True).click()
        _answer(page, StepId.DIFFERENCE, "swap")
        _answer(page, StepId.DIFFERENCE_BEFORE, "swap")
        _answer(page, StepId.DIFFERENCE, "good")
        expect(setup).to_contain_text("The first evening is done.")
        expect(setup.get_by_role("button", name=re.compile("^First evening"))).to_have_count(0)
    kinds = [row["kind"] for row in _rows(registry, "SELECT kind FROM setup_matches")]
    assert {"settings", "black", "plainest", "steady", "room", "greys", "difference"} <= set(kinds)
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []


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
        expect(_tool(setup, ToolId.GREY_BAND)).to_contain_text("Photo Wall does without it")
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
        for step, choice in ((StepId.TV_SETTINGS, "next"), (StepId.TV_PHOTO, "done")):
            _holds(page, step, choice, stops, broken)
        for tool, steps in ((ToolId.HOLDS, ((StepId.HOLDS, "same"),)), (ToolId.BRIGHTNESS, (
                (StepId.HANG, "yes"), (StepId.BRIGHTNESS, "close-enough"), (StepId.COLOUR, "same")))):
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
        _tool(setup, ToolId.WHITES).click()
        none = page.get_by_role("button", name=WORDS[StepId.WHITES].buttons["none"], exact=True)
        expect(none).to_be_disabled()
        page.wait_for_timeout(1500)
        expect(none).to_be_disabled()
        pi.presenting = True
        expect(none).to_be_enabled()

        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            page.get_by_role("tab", name="Hardware", exact=True).click()
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []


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
        assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []

        _slow(page, "open", 1200)
        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            _tool(setup, ToolId.SEAT).click()
            page.get_by_role("tab", name="Hardware", exact=True).click()
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []


def _find_steps(registry, number, news):
    def find():
        with PgTransactions(registry.db).begin() as tx:
            PgSetupFiles(built_in()).found_within(tx, {
                "number": number, "news": news,
                "tools": {"black": {"name": "The darkest squares", "about": "Can you see them?"}}}, etag=None, now=float(number))
    _off_thread(find)


def test_newer_steps_are_used_at_one_press_and_undone_at_another(page, registry):
    """A press on steps that changed meanwhile is refused, and the page reads at once what stands now (the
    idle read comes only every 10 s)."""
    _seen(registry)
    number = built_in().number + 1
    _find_steps(registry, number, "Old news.")
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        setup = _start(page, origin)
        expect(setup.get_by_text("Old news.")).to_be_visible()
        _find_steps(registry, number + 1, "A clearer name for Black.")
        setup.get_by_role("button", name="Use the new steps", exact=True).click()
        expect(setup.get_by_text("The steps changed meanwhile.")).to_be_visible()
        expect(setup.get_by_text("A clearer name for Black.")).to_be_visible(timeout=3000)
        expect(_tool(setup, ToolId.BLACK)).to_be_visible()
        setup.get_by_role("button", name="Use the new steps", exact=True).click()
        expect(setup.get_by_role("button", name=re.compile("^The darkest squares"))).to_be_visible()
        expect(setup.get_by_text("A clearer name for Black.")).to_have_count(0)
        setup.get_by_role("button", name="Go back to the steps before", exact=True).click()
        expect(_tool(setup, ToolId.BLACK)).to_be_visible()
        expect(setup.get_by_role("button", name="Use the new steps", exact=True)).to_be_visible()
