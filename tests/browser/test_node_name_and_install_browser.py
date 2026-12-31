"""A Node's page names it and installs a newer release on it (decision 0061), over Central's real rename and a
Releases read served from memory (test_releases_browser.py `Releases`).

Mutation probes: read nothing again after Save name -> the heading keeps the old name, fails; offer the release
while one is installing -> the button stays, fails."""
from __future__ import annotations

import os

import pytest
from console_tasks import connect, hardware_list, open_node, visible_page
from home_house import home_server
from playwright.sync_api import expect
from test_console_phone_rules_browser import PHONE
from test_releases_browser import Releases, _player

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SERIAL, SPARE = "10000000aaaa0001", "10000000bbbb0002"
NAMED = "Mantel Pi"


def _heading(page, name):
    return page.get_by_role("heading", level=1, name=name, exact=True)


def _node(page):
    return page.get_by_role("region", name="Node", exact=True)


def _name_it(page, opener, title, name):
    visible_page(page).get_by_role("button", name=opener, exact=True).click()
    dialog = page.get_by_role("dialog", name=title, exact=True)
    dialog.get_by_role("textbox", name="Node name", exact=True).fill(name)
    dialog.get_by_role("button", name="Save name", exact=True).click()
    return dialog


def test_a_node_is_named_on_its_page_and_called_that_everywhere_until_the_name_is_taken_back(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi, spare = house.pi(SERIAL, ("kitchen", "Kitchen")), house.pi(SPARE)
        registry.name_node(spare.device_id, "Shelf Pi", by="console")
        house.shows(pi)
        connect(page, origin)
        open_node(page, "Kitchen Node")
        dialog = _name_it(page, "Name this Node…", "Name Kitchen Node", "shelf pi")
        expect(dialog.get_by_role("status")).to_have_text("That name is taken")         # another Node has it
        dialog.get_by_role("textbox", name="Node name", exact=True).fill(f"  {NAMED} ")
        dialog.get_by_role("button", name="Save name", exact=True).click()
        expect(_heading(page, NAMED)).to_be_visible()
        open_node(page, NAMED)                                                     # the list says it too
        expect(_name_it(page, "Rename…", f"Rename {NAMED}", "")).to_have_count(0)
        expect(_heading(page, "Kitchen Node")).to_be_visible()


def test_the_nodes_page_offers_the_newer_release_and_installs_it_on_that_node_alone(page, registry):
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        releases = Releases(page)
        releases.view["players"].append({**_player(pi.serial, "Kitchen Node", version="v8.0.0", previous=None),
                                         "device_id": pi.device_id})
        page.set_viewport_size(PHONE)
        connect(page, origin, "hardware")
        hardware_list(page).get_by_role("link", name="Kitchen Node", exact=True).click()
        expect(_node(page)).to_contain_text("v9.0.0 is available.")
        _node(page).get_by_role("button", name="Install v9.0.0…", exact=True).click()
        dialog = page.get_by_role("dialog", name="Install v9.0.0 on Kitchen Node?", exact=True)
        expect(dialog).to_contain_text("Every other Node keeps its own version.")
        dialog.get_by_role("button", name="Install and restart", exact=True).dblclick()
        expect(_node(page)).to_contain_text("Installing v9.0.0: Central is downloading it.")
        expect(_node(page).get_by_role("button", name="Install v9.0.0…", exact=True)).to_have_count(0)
        assert releases.installs == [(pi.serial, "v9.0.0")]
