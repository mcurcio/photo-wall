"""Set up this Frame, on Overview: the display's part of the by-eye setup, end to end (decision 0048).

The real console and the real Central, with the picture tab's `FakePi`, which presents each drawing
Central sends. So a button works only once Central's own answer says the Frame shows the step.

Mutation probes: enable the buttons before `shown` -> the waiting case fails; keep the sitting when the
tab closes (use-frame-setup.ts) -> the leaving case fails; draw the rest of Overview while a step is
followed (pages/frame-page.tsx) -> the "alone" assertion fails.
"""

import os

import pytest
from console_tasks import connect, open_frame
from operator_harness import operator_server
from playwright.sync_api import expect
from test_console_phone_rules_browser import PHONE, _broken
from test_display_identity import _sql
from test_frame_picture_browser import FRAME, FakePi, _off_thread, _seen

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)


def _region(page, name):
    return page.get_by_role("region", name=name, exact=True)


def _rows(registry, query):
    return _off_thread(_sql, registry, query)


def _answer(page, title, button):
    """Give `button` as the answer to the step titled `title`, once the Frame shows it."""
    step = _region(page, title)
    expect(step).to_be_visible()
    choice = step.get_by_role("button", name=button, exact=True)
    expect(choice).to_be_enabled()
    choice.click()


def test_the_display_is_set_up_by_answering_four_questions(page, registry):
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        open_frame(page, FRAME, "overview")
        setup = _region(page, "Set up this Frame")
        expect(setup).to_contain_text("Not set up")
        setup.get_by_role("button", name="Start with the display", exact=True).click()

        _answer(page, "The plainest picture", "Yes, one even grey")
        # One step is alone on the tab.
        expect(setup).to_have_count(0)
        _answer(page, "Black", "Square 3")
        _answer(page, "The screen's own light", "Yes, it stays")
        _answer(page, "Greys", "None are")

        expect(setup).to_contain_text("The display is ready.")
        expect(setup.get_by_role("button", name="Next: Tonight's room", exact=True)).to_be_visible()
    assert [row["kind"] for row in _rows(registry, "SELECT kind FROM setup_matches ORDER BY at, kind")].count("black") == 1
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []


def test_patches_that_differ_are_asked_once_more_and_then_passed(page, registry):
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        open_frame(page, FRAME, "overview")
        _region(page, "Set up this Frame").get_by_role("button", name="Start with the display", exact=True).click()
        _answer(page, "The plainest picture", "No, the patches differ")
        _answer(page, "The plainest picture, once more", "No, go on without it")
        expect(_region(page, "Black")).to_be_visible()


def test_each_step_holds_to_the_phone_rules_with_stop_in_one_place(page, registry):
    """A person walks up to the wall with the phone: Stop never moves from step to step (mutation probe:
    give Stop to Section's `beside` -> it follows the title's length)."""
    page.set_viewport_size(PHONE)
    _seen(registry)
    stops, broken = set(), []
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        open_frame(page, FRAME, "overview")
        _region(page, "Set up this Frame").get_by_role("button", name="Start with the display", exact=True).click()
        for title, button in (("The plainest picture", "Yes, one even grey"), ("Black", "Square 3"),
                              ("The screen's own light", "Yes, it stays"), ("Greys", "None are")):
            step = _region(page, title)
            expect(step.get_by_role("button", name=button, exact=True)).to_be_enabled()
            stops.add(round(step.get_by_role("button", name="Stop for now", exact=True).bounding_box()["x"]))
            broken += [f"{title}: {line}" for line in _broken(page)]
            _answer(page, title, button)
    assert not broken, "\n".join(broken)
    assert len(stops) == 1, stops


def test_a_step_waits_for_the_frame_and_leaving_gives_the_photos_back(page, registry):
    _seen(registry)
    with FakePi(registry) as pi, operator_server(registry.db, registry.clock) as origin:
        pi.presenting = False
        connect(page, origin, "wall")
        open_frame(page, FRAME, "overview")
        _region(page, "Set up this Frame").get_by_role("button", name="Start with the display", exact=True).click()
        alike = _region(page, "The plainest picture").get_by_role("button", name="Yes, one even grey", exact=True)
        expect(alike).to_be_disabled()
        page.wait_for_timeout(1500)
        expect(alike).to_be_disabled()
        pi.presenting = True
        expect(alike).to_be_enabled()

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
    """Mutation probe: drop `stopping` or `left` in use-frame-setup.ts -> the part stays open."""
    _seen(registry)
    with FakePi(registry), operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        open_frame(page, FRAME, "overview")
        setup = _region(page, "Set up this Frame")
        setup.get_by_role("button", name="Start with the display", exact=True).click()
        _slow(page, "answer", 800)
        _answer(page, "The plainest picture", "Yes, one even grey")
        page.get_by_role("button", name="Stop for now", exact=True).click()
        expect(setup).to_be_visible()
        assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []

        _slow(page, "open", 1200)
        with page.expect_response(lambda response: response.url.endswith("/setup/stop") and response.ok):
            setup.get_by_role("button", name="Start with the display", exact=True).or_(
                setup.get_by_role("button", name="The display", exact=False)).first.click()
            page.get_by_role("tab", name="Hardware", exact=True).click()
    assert _rows(registry, "SELECT 1 FROM frame_setup_sittings") == []
