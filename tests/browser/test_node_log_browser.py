"""A Node's log on its page (decision 0051), against Central's real routes: closed until asked for, newest
first by the Node's starts, filtered by Central, older lines on request, and saved whole as a file.

Mutation probes: read the log before it is opened -> the first assertion fails; keep the lines of the last
filter beside the new ones -> the filter's count fails."""
import os
import re

import pytest
from console_tasks import axe_violations, connect, visit
from home_house import home_server
from playwright.sync_api import expect

from central.infra.events import RecordEvent, record_events_in
from contracts.node_logs import (
    LOG_LINES_SUBJECT,
    LOG_RECORDS_STREAM,
    LogBatch,
    LogLine,
    encode_log_batch,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SERIAL = "10000000aaaa0001"
BOOTS = "a" * 32, "b" * 32


def _keep(registry, device_id, seq, boot, *lines, left_out=0):
    batch = LogBatch(boot, tuple(LogLine(1_700_000_000.0 + seq, source, level, text) for source, level, text in lines), left_out)
    with registry.db.transaction() as conn:
        record_events_in(conn, [RecordEvent(device_id, LOG_RECORDS_STREAM, "e1", seq, LOG_LINES_SUBJECT, None, {},
                                            encode_log_batch(batch), 1_700_000_000.0 + seq)])


def test_a_nodes_log_is_read_filtered_paged_and_saved(page, registry):
    asked = []
    page.on("request", lambda request: asked.append(request.url) if re.search(r"/log(\?|\.txt|$)", request.url) else None)
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL)
        house.host_starts(pi)
        connect(page, origin)
        visit(page, f"#/hardware/{pi.device_id}")
        log = page.get_by_role("region", name="Log", exact=True)
        opener = log.get_by_role("button", name="What this Node logged", exact=True)
        expect(opener).to_be_visible()
        assert asked == []
        opener.click()
        expect(log).to_contain_text("Nothing yet. A Node sends its log once it runs a version that can.")
        expect(log.get_by_role("link", name="Save the whole log")).to_have_count(0)

        _keep(registry, pi.device_id, 1, BOOTS[0], *[("photo-wall-host", 6, f"steady {n}") for n in range(199)],
              ("kernel", 3, "Out of memory"))
        _keep(registry, pi.device_id, 2, BOOTS[1], ("photo-wall-player", 4, "Central did not answer"), left_out=3)
        log.get_by_role("button", name="Read again", exact=True).click()
        latest = log.get_by_role("table", name="Since its latest start", exact=True)
        expect(latest.get_by_role("row")).to_have_count(3)      # its header, the warning, what is missing
        expect(latest).to_contain_text("3 lines are missing here")
        earlier = log.get_by_role("table", name=re.compile("^The start before, until "))
        expect(earlier).to_contain_text("Out of memory")
        assert not axe_violations(page, "main")

        log.get_by_role("radio", name="Warnings and errors", exact=True).click()
        expect(earlier.get_by_role("row")).to_have_count(2)
        log.get_by_label("Find in the log", exact=True).fill("KERNEL")
        log.get_by_role("button", name="Find", exact=True).click()
        expect(log).not_to_contain_text("Central did not answer")
        expect(log).to_contain_text("Out of memory")

        with page.expect_download() as saved:
            log.get_by_role("link", name="Save the whole log").click()
        assert saved.value.suggested_filename == "node-log.txt"
        text = saved.value.path().read_text()
        assert text.index("steady 0") < text.index("Out of memory") < text.index("Central did not answer")

        # On a phone nothing scrolls sideways.
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
