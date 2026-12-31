"""Central's doubts in the console: Home's source card (the room lights Central is in doubt
of, with what to do and the Frames that use them), and House › Lights' "Can't read since …" and "Link
closed since …" lines. A Frame one of them blacks leads to House › Lights (test_cause_landing_browser.py).

The production app serves the console and the Frame (a real Registry); Central's error route
(GET /v1/operator/central-errors) and the house's lights
with their doubts (GET /v1/operator/house/lights) are the central lanes', so `_serve` answers them
with the contract's shapes (central/central_errors/views.py, central/room_light/views.py).

Mutation probes: draw nothing for a failed read of Central's errors (`sourcesToShow`) -> the failed
read case finds no problem on Home; `keptWords` says "Can't tell" for every reason -> the
House › Lights case never reads "Can't read since".
"""

import json
import os
import re

import pytest
from console_tasks import connect, visible_page
from operator_harness import operator_server
from playwright.sync_api import expect
from test_console_frame_page_browser import FRAME, _seed
from test_house_lights_browser import _states

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

# Central's clock: the doubts' "since".
SINCE = 1_791_000_000
HOME_ASSISTANT = "home-assistant"
FAMILY_ROOM_REF = {"source": HOME_ASSISTANT, "address": "light.family_room"}
WINDOW_REF = {"source": HOME_ASSISTANT, "address": "sensor.window_illuminance"}
UPDATE_GALLERIA = "Update Galleria in Home Assistant (HACS) to its newest release"


# Family Room Lights' colour line, following its bulb (its doubt added by `lights_view`).
BULB_LINE = {"colour": {"kind": "kelvin", "kelvin": 2700}, "source": "its-bulb", "sensor": None,
             "colour_from": "following", "stated_at": SINCE - 86400}


def lights_view(*, doubts=True, shape="doubt"):
    """House › Lights' RoomLightsView: Family Room Lights (reports itself, last heard off) and the
    daylight a smart Sensor measures. With `doubts`, Central can't read Family Room Lights and its link
    to the Sensor closed. `shape="cant_tell_since"` is the view before this delivery (no doubts)."""
    cant_read = {"reason": "cant-read", "since": SINCE} if doubts else None
    link_closed = {"reason": "link-closed", "since": SINCE - 600} if doubts else None

    def doubted(record, doubt):
        if shape == "doubt":
            return {**record, "doubt": doubt}
        return {**record, "cant_tell_since": None}

    family = doubted({
        "id": "family-room-lights",
        "light": {"kind": "reported", "name": "Family Room Lights", "reporter": FAMILY_ROOM_REF,
                  "colour": {"kind": "its-bulb", "typed_kelvin": 2700}},
        "entry": {"kind": "reported", "colour": {"kind": "kelvin", "kelvin": 2700},
                  "state": {"kind": "dimmer", "on": False, "brightness": 0}, "doubt": None},
        "heard_at": SINCE - 86400, "colour": doubted(BULB_LINE, cant_read), "named_by": [FRAME],
    }, cant_read)
    daylight = doubted({
        "id": "daylight",
        "light": {"kind": "measured", "name": "Daylight", "sensor": "window-meter", "colour": {"kind": "typed", "kelvin": 6500}},
        "entry": {"kind": "measured", "colour": {"kind": "kelvin", "kelvin": 6500}, "state": {"kind": "measured", "lux": 0},
                  "doubt": None},
        "heard_at": SINCE - 700,
        "colour": doubted({"colour": {"kind": "kelvin", "kelvin": 6500}, "source": "typed", "sensor": None,
                           "colour_from": "typed", "stated_at": None}, None),
        "named_by": [FRAME],
    }, None)
    meter = doubted({"id": "window-meter", "sensor": {"name": "Window meter", "at": WINDOW_REF},
                     "reading": {"kind": "measured", "lux": 0}, "heard_at": SINCE - 700, "reports": "daylight"},
                    link_closed)
    return {"lights": [family, daylight], "sensors": [meter], "colour_sensors": []}


IN_DOUBT = {"in_doubt": [{
    **FAMILY_ROOM_REF, "called": "light.family_room", "doubt": {"reason": "cant-read", "since": SINCE}, "lights": ["family-room-lights"],
    "frames": [FRAME], "what_to_do": UPDATE_GALLERIA,
}]}
def _json(route, body, status=200):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


def _serve(page, *, errors=IN_DOUBT, errors_status=200, lights=None):
    """Answer the central lanes' routes with the contract's shapes: Central's errors and the house's lights
    (GET only; writes pass through)."""
    lights = lights_view() if lights is None else lights
    page.route("**/v1/operator/central-errors", lambda route: _json(route, errors, errors_status))
    page.route("**/v1/operator/house/lights", lambda route: _json(route, lights) if route.request.method == "GET"
               else route.fallback())
    _states(page)


def _room_lights(page):
    """Home's room lights in doubt, among its problems."""
    return page.get_by_role("main").get_by_role("group", name="Room lights in doubt", exact=True)


def test_home_says_the_source_in_doubt_what_to_do_and_its_frames(page, registry):
    _seed(registry)
    with operator_server(registry.db, registry.clock) as origin:
        _serve(page)
        connect(page, origin, "home")
        section = _room_lights(page)
        expect(section).to_contain_text(re.compile(r"Family Room Lights: Can't read since \S+ \d"))
        expect(section).to_contain_text(f"Photo Wall can't read what its source reports. {UPDATE_GALLERIA}.")
        expect(section).to_contain_text("Until then, the Frames that use it draw with its last word.")
        expect(section.get_by_role("link", name="Open House › Lights", exact=True)).to_have_attribute("href", "#/lights")
        # The Frame by its name (the seed names it as its id), to its page.
        expect(section.get_by_role("link", name=FRAME, exact=True)).to_have_attribute(
            "href", re.compile(rf"^#/wall/frames/{FRAME}/"))


def test_home_never_says_nothing_is_wrong_when_central_did_not_answer(page, registry):
    with operator_server(registry.db, registry.clock) as origin:
        _serve(page, errors={"error": "store_unavailable"}, errors_status=503)
        connect(page, origin, "home")
        # A read that failed is itself listed among Home's problems, as Can't tell: never silence.
        expect(_room_lights(page)).to_contain_text("Central did not answer with the room lights it is in doubt of.")
        expect(_room_lights(page).locator("[data-severity]")).to_have_attribute("data-severity", "unknown")


def test_house_lights_says_cant_read_and_link_closed_with_the_last_word_kept(page, registry):
    with operator_server(registry.db, registry.clock) as origin:
        _serve(page)
        connect(page, origin, "lights")
        family = page.get_by_role("table", name="In the house", exact=True).get_by_role("row").filter(
            has=page.get_by_role("rowheader", name="Family Room Lights", exact=True))
        expect(family).to_contain_text(re.compile(r"Can't read since \S+ \d\d:\d\d \(keeping Off\)"))
        meter = page.get_by_role("table", name="Sensors in the house", exact=True).get_by_role("row").filter(
            has=page.get_by_role("rowheader", name="Window meter", exact=True))
        expect(meter).to_contain_text(re.compile(r"Link closed since \S+ \d\d:\d\d \(keeping 0 lx\)"))
        # What to do is Central's advice, and it names where (decision 0038, N3): first, and nowhere else.
        said, advice = visible_page(page).inner_text(), page.get_by_role(
            "group", name="Room lights in doubt", exact=True).inner_text()
        assert UPDATE_GALLERIA in advice and said.count(advice) == 1
        assert not re.search(r"home assistant|galleria", said.replace(advice, ""), re.I)
