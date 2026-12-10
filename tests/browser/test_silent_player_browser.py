"""The console on the 2026-10-09 incident's state (1b C4, owner q3: "Central notices a silent
Player"): the production app with node management mounted, over the state
tests/test_central_silent_player.py builds through Central's owner services (`Incident`), read
at T + SILENT_AFTER_SECONDS + 1 on the registry's controlled clock. The Wall marks the Frame with
the liveness cause and links to the Pi's page; there the photo app reads silent while Host
Management reads current.

The link lands on the Pi's one page (`#/hardware/<device>`), whose Software section shows the
photo app's last report with its age (no verdict: the Wall and the Frame page word the silence),
and whose Health and Connection sections show Host Management's reading."""

import os
import re

import pytest
from console_tasks import connect, open_frame
from operator_harness import operator_server, tile_health
from playwright.sync_api import expect
from test_central_silent_player import FRAME, Incident
from test_fleet_attempts import SERIAL

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

NAME = f"Pi {SERIAL[-6:]}"


def test_the_wall_marks_a_silent_players_frame_and_its_pages_show_the_apps_age_and_the_host_current(
        page, registry):
    incident = Incident(registry)
    silent_for = int(incident.read_at - incident.last_report_at)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        label = tile_health(page, FRAME)
        # Central's status (decision 0036, row 4): nothing can be said of a Frame whose Pi it has
        # not heard past the silence limit. Can't tell, never an alarm and never a guess.
        expect(label).to_have_text("Can't tell")
        expect(label).to_have_accessible_name(re.compile(
            r"^Can't tell since \d\d:\d\d(:\d\d)? · Can't reach its Pi since \d\d:\d\d(:\d\d)?: it stopped reporting\.$"))
        expect(label).to_have_class(re.compile(r"\bhealth--unknown\b"))

        inspector = open_frame(page, FRAME, "hardware")
        expect(inspector).to_contain_text("The Pi: Not heard from lately")
        inspector.get_by_role("link", name="See why on its page", exact=True).click()
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        software = page.get_by_role("region", name="Software", exact=True)
        expect(software).to_contain_text(f"Photo app: last heard {silent_for} s ago")
        software.get_by_role("button", name="Details", exact=True).click()
        expect(software.get_by_role("group", name="Player app", exact=True)).to_contain_text(
            f"Last reported: Player app last reported {silent_for} s ago")

        expect(page.get_by_role("region", name="Health", exact=True)).to_contain_text(
            re.compile(r"Host Management: Host Management last reported \d+ s ago"))
        connection = page.get_by_role("region", name="Connection", exact=True)
        connection.get_by_role("button", name="Details", exact=True).click()
        expect(connection.get_by_role("group", name="Host Management", exact=True)).to_contain_text(
            re.compile(r"Last reported: Host Management last reported \d+ s ago"))
        expect(page.get_by_text(re.compile("Host Management silent"))).to_have_count(0)
