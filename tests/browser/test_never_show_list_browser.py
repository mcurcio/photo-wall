"""The Never show list in a real browser (decision 0036, As built: slice 3; UX spec §4,
.claude/runs/home-actions/UX.md).

Real Chromium against the production create_app (the operator browser harness): the photos are the
fixture library's, listed through Central's own route, and every word on the page is from Central's
list. Show again and its Undo go to Central's routes.

Mutation probes (each undone by reversing it): drop the `by` line from the card -> the who-and-when
assertion fails; drop the Undo of Show again -> the Undo assertion fails; draw the deleted photo's card
without `emptyText` -> the "Deleted in Immich" assertion fails.
"""

import os
import re
import uuid

import pytest
from console_tasks import axe_violations, visit
from home_house import home_server
from operator_harness import assert_fits_width, sign_in
from playwright.sync_api import expect
from test_registry import ADMIN

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

LIST = "/v1/operator/never-show"
TIME = r"\d\d:\d\d(:\d\d)?"
MARCH = 1_740_960_000.0             # 3 Mar 2025, 00:00 UTC
APRIL = 1_743_638_400.0             # 3 Apr 2025, 00:00 UTC
MARCH_WORDS = re.compile(r"^Photo from [23] Mar 2025$")
APRIL_WORDS = re.compile(r"^Photo from [23] Apr 2025$")


def _main(page):
    return page.get_by_role("main")


def _cards(page):
    return _main(page).get_by_role("list", name="Photos on the Never show list", exact=True).get_by_role("article")


def _never_show(page, origin, house, label):
    response = page.request.post(origin + LIST, headers={"Authorization": "Bearer " + ADMIN},
                                 data={"request_id": str(uuid.uuid4()), "asset_id": house.asset_of(label)})
    assert response.status == 200, response.text()


def _listed(page, origin):
    return page.request.get(origin + LIST, headers={"Authorization": "Bearer " + ADMIN}).json()["entries"]


def test_never_show_list(page, registry):
    with home_server(registry) as (origin, house):
        house.library_has("march", taken_at=MARCH)
        house.library_has("april", taken_at=APRIL)
        sign_in(page, origin)
        visit(page, "#/never-show")
        heading = _main(page).get_by_role("heading", level=1, name="Never show list", exact=True)
        expect(heading).to_be_visible()
        expect(_main(page)).to_contain_text(
            "Photos you chose never to show again. They stay in your photo library; only the wall skips them.")
        # Empty: what it is and where a photo is added from.
        expect(_main(page)).to_contain_text("No photo is on the Never show list.")
        expect(_main(page)).to_contain_text("Choose Never show this photo in a Frame's menu on Home.")

        registry.clock.wall -= 60                            # March's photo listed a minute before April's
        _never_show(page, origin, house, "march")
        registry.clock.wall += 60
        _never_show(page, origin, house, "april")
        page.reload()
        # Newest first, each in words, with who added it and when.
        expect(_cards(page)).to_have_count(2)
        titles = [card.get_attribute("aria-label") for card in _cards(page).all()]
        assert APRIL_WORDS.match(titles[0]) and MARCH_WORDS.match(titles[1]), titles
        for card in _cards(page).all():
            expect(card).to_contain_text(re.compile(rf"Added .*{TIME}.* by the console"))
        for scheme in ("light", "dark"):
            page.emulate_media(color_scheme=scheme)
            assert axe_violations(page) == [], scheme

        # Show again: the card leaves at once, the toast says so, and Undo puts the photo back on the list.
        first = _cards(page).first
        first.get_by_role("button", name=re.compile(r"^Show again: photo from [23] Apr 2025$")).click()
        expect(_cards(page)).to_have_count(1)
        toast = page.get_by_role("status").filter(has_text="can show again.")
        expect(toast).to_have_text(re.compile(r"Photo from [23] Apr 2025 can show again\.\s*Undo"))
        expect(_cards(page).first.get_by_role("button", name=re.compile("^Show again"))).to_be_focused()
        assert [entry["asset_id"] for entry in _listed(page, origin)] == [house.asset_of("march")]
        toast.get_by_role("button", name="Undo", exact=True).click()
        expect(_cards(page)).to_have_count(2, timeout=10_000)
        assert sorted(entry["asset_id"] for entry in _listed(page, origin)) == sorted(
            [house.asset_of("march"), house.asset_of("april")])

        # A photo the library no longer has: an empty well that says so, and Show again stays.
        def deleted(route):
            response = route.fetch()
            document = response.json()
            for entry in document["entries"]:
                if entry["asset_id"] == house.asset_of("march"):
                    entry.update(asset_id=None, kind=None, taken_at=None)
            route.fulfill(response=response, json=document)
        page.route("**" + LIST, deleted)
        page.reload()
        expect(_cards(page)).to_have_count(2)
        gone = _cards(page).last
        expect(gone).to_contain_text("Deleted in Immich")
        expect(gone.get_by_role("button", name=re.compile("^Show again"))).to_be_visible()
        page.unroute("**" + LIST)

        # A phone: one column, Show again full width and a thumb's height, no sideways scroll.
        page.set_viewport_size({"width": 390, "height": 844})
        assert_fits_width(page, "The Never show list at 390 px")
        button = _cards(page).first.get_by_role("button", name=re.compile("^Show again")).bounding_box()
        card = _cards(page).first.bounding_box()
        assert button["height"] >= 44 and button["width"] >= card["width"] - 40, (button, card)

        # Show again on both: the list is empty again; with the last one gone, focus is the heading.
        for _ in range(2):
            _cards(page).first.get_by_role("button", name=re.compile("^Show again")).click()
            page.wait_for_timeout(300)
        expect(_main(page)).to_contain_text("No photo is on the Never show list.", timeout=10_000)
        expect(heading).to_be_focused()
        assert _listed(page, origin) == []
