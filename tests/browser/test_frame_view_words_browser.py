"""What a Frame view says on the screen (owner, 2026-12-11, N3 = A, guidance): the Frame's status and where its
cause is. Home, the Wall, Now, Show now and every tab of a Frame's page never name a Node "Pi" or the Player
"photo app", and offer no restart or reboot. tests/test_console_frame_view_words.py holds the same of every
string those pages can say; this one reads the text (and the names a screen reader says) as drawn.

Mutation probe: put "photo app" in the Power tab's unbound line (domain/frame-power.tsx) -> the setup case fails.
"""
import os
import re

import pytest
from console_tasks import TABS, connect, go, open_frame, visit
from home_house import home_server
from playwright.sync_api import expect

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SERIAL = "10000000aa0001"
FORBIDDEN = re.compile(r"\bPis?\b|\bphoto app\b|\breboot\w*|\bRestart\b", re.IGNORECASE)


def _showing(house, pi):
    house.shows(pi)


def _player_stopped(house, pi):
    house.verdict(pi, kitchen="app_absent")


def _offline(house, pi):
    house.unreached(pi)


def _off_by_a_person(house, pi):
    house.all_off()


STATES = {"showing": _showing, "player-stopped": _player_stopped, "offline": _offline, "held-off": _off_by_a_person}


def _assert_plain(page, where):
    """No forbidden word in the page's text, nor in a name only a screen reader says."""
    main = page.get_by_role("main")
    said = [main.inner_text(), *main.locator("[aria-label]").evaluate_all("all => all.map((each) => each.getAttribute('aria-label'))")]
    found = sorted({match.group(0) for text in said for match in FORBIDDEN.finditer(text)})
    assert found == [], f"{where} says {found}"


@pytest.mark.parametrize("state", STATES)
def test_no_frame_view_names_a_pi_or_offers_a_restart(page, registry, state):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        house.frame("loft", "Loft")                     # in setup: no Node feeds it
        STATES[state](house, pi)
        connect(page, origin, "home")
        expect(page.get_by_role("main").get_by_role("link", name=re.compile("^Loft")).first).to_be_visible()
        _assert_plain(page, "Home")
        for section in ("wall", "now"):
            go(page, section)
            _assert_plain(page, section)
        visit(page, "#/now/show/scene")
        _assert_plain(page, "#/now/show/scene")
        for frame_id in ("kitchen", "loft"):
            for tab, label in TABS.items():
                open_frame(page, frame_id, tab)
                expect(page.get_by_role("tab", name=label, exact=True)).to_have_attribute("aria-selected", "true")
                page.wait_for_load_state("networkidle")
                _assert_plain(page, f"{frame_id}'s {label}")
