"""Settings › Notifications (decision 0050) on the production app: a place is added, tried, turned off and
removed, a setting saves as it is changed, and the address typed is nowhere on the page or in any answer
afterwards.

Mutation probe: show the address in the channel's row -> the "never shown again" assertion fails."""

import os

import pytest
from console_tasks import connect
from operator_harness import operator_server
from playwright.sync_api import expect

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

# Nothing listens there: the test needs no far end, and none is reached.
ADDRESS = "http://127.0.0.1:9/hook/secret-token"


def test_a_place_is_added_tried_and_removed_and_a_setting_saves_as_it_changes(page, registry):
    answers = []
    page.on("response", lambda r: answers.append(r) if "/v1/operator/notifications" in r.url else None)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "notifications")
        where = page.get_by_role("region", name="Where to be told", exact=True)
        expect(where).to_contain_text("Choose where to be told.")

        where.get_by_role("radio", name="Discord", exact=True).click()
        where.get_by_label("Webhook address", exact=True).fill("https://example.org/not-discord")
        where.get_by_role("button", name="Add", exact=True).click()
        expect(where).to_contain_text("Not added: That is not a Discord webhook address.")

        where.get_by_role("radio", name="Webhook", exact=True).click()
        where.get_by_label("Name", exact=True).fill("Hallway")
        where.get_by_label("Address", exact=True).fill(ADDRESS)
        where.get_by_role("button", name="Add", exact=True).click()
        hallway = where.get_by_role("group", name="Hallway", exact=True)
        expect(hallway).to_contain_text("Webhook · 127.0.0.1")
        expect(hallway).to_contain_text("Not tried yet")
        expect(where.get_by_label("Address", exact=True)).to_have_value("")

        hallway.get_by_role("button", name="Send a test", exact=True).click()
        expect(hallway).to_contain_text("127.0.0.1 did not answer.")

        hallway.get_by_role("switch").click()
        expect(hallway).to_contain_text("Off")

        when = page.get_by_role("region", name="When to be told", exact=True)
        when.get_by_label("After it has been wrong for", exact=True).select_option(label="1 hour")
        expect(when).to_contain_text("Saved")
        # Never shown again: neither on the page nor in any answer (read before the reload drops them).
        assert "secret-token" not in page.content()
        assert answers and not any("secret-token" in answer.text() for answer in list(answers))
        page.reload()
        expect(when.get_by_label("After it has been wrong for", exact=True)).to_have_value("60")

        hallway.get_by_role("button", name="Remove…", exact=True).click()
        page.get_by_role("dialog").get_by_role("button", name="Remove", exact=True).click()
        expect(hallway).to_have_count(0)
        expect(where).to_contain_text("Choose where to be told.")
