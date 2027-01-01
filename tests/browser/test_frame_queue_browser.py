"""A Frame's queue on its page (decision 0067): what comes next is read from its Node, changed there, and read
again. The Node is the real Content, asked as Central asks it (support/asked_node.py)."""
from __future__ import annotations

import json
import os
import re

import pytest
from console_tasks import axe_violations, connect, open_frame
from home_house import home_server
from playwright.sync_api import expect
from support.asked_node import AskedNode
from support.console_words import SCENE
from support.home_immich import ref
from support.photo_pools import photo, seed_pool

from central.db import ProcessTransactionClock
from central.infra.own_show_store import PgOwnShows
from central.own_shows.model import OwnShowChoice

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium")
SOON = 15_000
PICTURE = ('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200"><rect width="300" height="200" fill="#577"/>'
           '<circle cx="150" cy="100" r="60" fill="#9bb"/></svg>')


def test_what_comes_next_is_changed_from_the_frames_page(page, registry, tmp_path):
    """Photos are added, moved, given their own time, taken out and put back; another Photo source is shown and taken
    off; a Node that stops answering is said so, and what is open stays. Mutation probes: send Central's photo id to the Node as it is ->
    nothing is added, fails; leave `to` out of Put back -> it comes back last, fails;
    name each press anew -> six are added, fails."""
    node = AskedNode(tmp_path, "kitchen")
    node.pi.clock.wall = registry.clock.utc()
    seed_pool(registry, "family:1", [photo(f"p{number}", taken_at=1_741_000_000 + number * 86400)
                                     .model_copy(update={"upstream_id": ref(number)}) for number in (1, 2, 3)])
    with home_server(registry, node_calls=node) as (origin, house):
        house.hub()
        pi = house.pi("mantel01", ("kitchen", "Kitchen"))
        house.host_starts(pi)
        house.shows(pi)
        page.route("**/v1/operator/library/**", lambda route: route.fulfill(content_type="image/svg+xml", body=PICTURE)
                   if "thumbnail" in route.request.url else route.fallback())
        connect(page, origin)
        open_frame(page, "kitchen", "overview")
        queue = page.get_by_role("region", name="Up next", exact=True)
        expect(page.get_by_role("region", name="Put content on this Frame")).to_be_visible(timeout=SOON)
        expect(queue).to_have_count(0)                                     # its Node has no Photo source

        PgOwnShows(registry.db, times=ProcessTransactionClock(registry.clock)).keep(
            pi.device_id, OwnShowChoice(source_ref="family:1", seconds=60), by="console")
        queue.get_by_role("button", name="Add photos…").click(timeout=SOON)
        sheet = page.get_by_role("dialog", name="Add photos", exact=True)
        add = sheet.get_by_role("button", name=re.compile("^Add"))
        expect(add).to_be_disabled()
        pool = sheet.get_by_role("list", name="Photos to add").get_by_role("button")
        for number in (0, 1, 2):
            pool.nth(number).click(timeout=SOON)
        expect(pool.nth(0)).to_have_attribute("aria-pressed", "true")
        assert not (violations := axe_violations(page, "[role=dialog]")), json.dumps(violations, indent=2)
        # A Node that misses a question closes nothing; one whose answer is lost is asked again, and adds them once.
        node.away = True
        expect(page.get_by_text("Central can't ask the Node now")).to_have_count(1, timeout=SOON)
        node.away = False
        expect(page.get_by_text("Central can't ask the Node now")).to_have_count(0, timeout=SOON)
        node.deaf = True
        sheet.get_by_role("button", name="Add 3 photos", exact=True).click()
        expect(sheet).to_contain_text("No answer from the Node", timeout=SOON)
        node.deaf = False
        sheet.get_by_role("button", name="Add 3 photos", exact=True).click()
        expect(sheet).to_have_count(0, timeout=SOON)
        rows = queue.get_by_role("list", name="Up next on Kitchen").get_by_role("listitem")
        expect(rows).to_have_count(3, timeout=SOON)
        names = [rows.nth(number).get_attribute("aria-label") for number in range(3)]

        def act(row: int, what: str):
            rows.nth(row).get_by_role("button").click()
            page.get_by_role("menuitem", name=what, exact=True).click()

        def expect_order(*order):
            for place, number in enumerate(order):
                expect(rows.nth(place)).to_have_attribute("aria-label", names[number], timeout=SOON)

        act(2, "Show it next")
        expect_order(2, 0, 1)
        act(0, "Move down")
        expect_order(0, 2, 1)
        act(0, "How long it shows…")
        page.get_by_role("dialog").get_by_label("Shows for").select_option(label="5 min")
        page.get_by_role("dialog").get_by_role("button", name="Save", exact=True).click()
        expect(rows.nth(0)).to_contain_text("Shows for 5 min", timeout=SOON)
        act(0, "Take it out")
        expect(rows).to_have_count(2, timeout=SOON)
        page.get_by_role("button", name="Undo", exact=True).click()
        expect(rows).to_have_count(3, timeout=SOON)
        expect_order(0, 2, 1)
        expect(rows.nth(0)).to_contain_text("Shows for 5 min")
        assert not (violations := axe_violations(page, "main")), json.dumps(violations, indent=2)
        assert ref(1) not in page.content()

        queue.get_by_role("button", name="More actions for what comes next on Kitchen").click()
        page.get_by_role("menuitem", name="Show another Photo source…").click()
        dialog = page.get_by_role("dialog", name="Show another Photo source")
        dialog.get_by_label("Photo source").select_option(label="family")
        dialog.get_by_role("button", name=SCENE["showNow"], exact=True).click()
        expect(queue).to_contain_text("Getting another Photo source ready", timeout=SOON)
        queue.get_by_role("button", name="Back to normal", exact=True).click()
        expect(queue.get_by_role("button", name="Back to normal", exact=True)).to_have_count(0, timeout=SOON)
        expect_order(0, 2, 1)

        node.away = True
        expect(queue).to_contain_text("Central can't ask the Node now", timeout=SOON)
