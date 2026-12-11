"""The console on the 2026-10-09 incident's state (1b C4, owner q3: "Central notices a silent
Player"): the production app with node management mounted, over the state
tests/test_central_silent_player.py builds through Central's owner services (`Incident`), read
at T + SILENT_AFTER_SECONDS + 1 on the registry's controlled clock. The Wall says
Can't tell (nothing on the Node's bus speaks for the Player) and links to the Node's page (`#/hardware/<device>`), whose Player section holds
the Player's last report with its age under Details, with no verdict: the Wall and the Frame page word
the silence, and the Node's own layers say how it is."""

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

NAME = f"Node {SERIAL[-6:]}"


def test_the_wall_marks_a_silent_players_frame_and_its_pages_show_the_apps_age_and_the_host_current(
        page, registry):
    incident = Incident(registry)
    silent_for = int(incident.read_at - incident.last_report_at)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        label = tile_health(page, FRAME)
        # Central's status (decision 0036, row 13): its Node states nothing of the Player, so nothing is
        # known of the Frame. Can't tell, never an alarm and never a guess from the session's silence.
        expect(label).to_have_text("Can't tell")
        expect(label).to_have_accessible_name(re.compile(
            r"^Can't tell since \d\d:\d\d(:\d\d)? · Its Pi has sent no report about this Frame\.$"))
        expect(label).to_have_class(re.compile(r"\bhealth--unknown\b"))

        inspector = open_frame(page, FRAME, "hardware")
        expect(inspector).to_contain_text("The Pi: Not heard from lately")
        inspector.get_by_role("link", name="See why on its page", exact=True).click()
        expect(page.get_by_role("heading", level=1, name=NAME, exact=True)).to_be_visible()
        player = page.get_by_role("region", name="Player", exact=True)
        player.get_by_role("button", name="Details of Player", exact=True).click()
        expect(player).to_contain_text(f"Last heard: {silent_for} s ago")
        expect(page.get_by_role("main")).not_to_contain_text("silent")
