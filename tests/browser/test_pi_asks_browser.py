"""What the console asks of a Pi, from its own page and from Home (one-pi-page S1; decision 0036 G3).

The Pi page offers Restart Player (its Player section: with or without Frames, while Central hears the
Node; decision 0038) and Reboot the Pi (its header), through Home's flow: Home's confirm dialog, the same steps, the one store of asks (domain/pi-asks.ts), so
one request of a Pi started on either page shows on the other and the Pi's buttons wait while it
has not ended. Against Central's real routes and worker handlers, with the house of Home's tests
(home_house.py): a recording broker for the restart, the real reboot handler for Reboot the Pi.

Every assertion is behavioural (role, text, what Central received).
"""

import os
import re

import pytest
from console_tasks import connect, open_node, visit
from home_house import RUN, home_server
from playwright.sync_api import expect

from central.fleet.player_restart import PLAYER_RESTART_SECONDS
from contracts.layers import PlayerNote, PlayerRestartStep, PlayerWord

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SOON = 15_000                       # ms: Home and the Pi page read every 5 s, a request's progress every 2 s
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
SERIAL = "10000000aaaa0001"
PAGE_NAME = f"Node {SERIAL[-6:]}"  # its own page's name for it (contracts/node_link.py `node_name`)
HOME_NAME = f"Pi {SERIAL[-6:]}"    # Home's, for the same request (decision 0038, step 7)


def _main(page):
    return page.get_by_role("main")


def _button(page, words):
    return page.get_by_role("region", name="Node", exact=True).get_by_role("button", name=words, exact=True)


def _player(page):
    return page.get_by_role("region", name="Player", exact=True)


def _restart(page):
    return _player(page).get_by_role("button", name="Restart Player", exact=True)


def _step(steps, label):
    return steps.get_by_role("listitem").filter(has_text=label)


def _posts(page, ending):
    sent = []
    page.on("request", lambda request: sent.append(request.post_data_json)
            if request.method == "POST" and request.url.endswith(ending) else None)
    return sent


def _confirm_reboot(page, name):
    """Press Reboot the Node and confirm the one dialog: the request is frozen from the Pi's
    node read at the press, so a press before that read landed says so and is pressed again."""
    _button(page, "Reboot the Node").click()
    dialog = page.get_by_role("dialog", name=f"Reboot {name}?", exact=True)
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("It cannot be taken back.")
    for _ in range(10):
        dialog.get_by_role("button", name="Reboot the Node", exact=True).click()
        try:
            expect(dialog).to_have_count(0, timeout=1500)
            return
        except AssertionError:
            expect(dialog.get_by_role("status")).to_contain_text("Still reading this Node's state from Central.")
    raise AssertionError("the reboot dialog never took the request")


def test_reboot_the_pi_from_its_page_confirms_then_shows_each_step_and_reaches_central_once(page, registry):
    """Acceptance 2: over the real route, the worker's handler and the Node's statement. Mutation probe:
    key the third step on the Frames' reports -> it never reads Online again, fails."""
    with home_server(registry) as (origin, house):
        sent = _posts(page, "/reboots")
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.host_starts(pi)
        house.shows(pi)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        _button(page, "Reboot the Node").click()
        dialog = page.get_by_role("dialog", name=f"Reboot {PAGE_NAME}?", exact=True)
        for name in ("Kitchen", "Hall"):
            expect(dialog).to_contain_text(name)
        dialog.get_by_role("button", name="Cancel", exact=True).click()
        expect(dialog).to_have_count(0)
        assert sent == []

        _confirm_reboot(page, PAGE_NAME)
        title = f"Rebooting {PAGE_NAME}"
        progress = _main(page).get_by_role("group", name=title, exact=True)
        steps = _main(page).get_by_role("list", name=title, exact=True)
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(rf"Asked\s*{TIME}$"), re.compile(r"Accepted\s*Now$"),
             re.compile(r"Online again\s*Not yet$")], timeout=SOON)
        house.run_reboot(pi)                               # the worker's job: the Pi's host accepts
        expect(_step(steps, "Accepted")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        house.shows(pi, kitchen=False, hall=False)         # its Frames went dark and never report again...
        house.host_starts(pi)                              # ...and the Node states another boot: that ends it
        expect(_step(steps, "Online again")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        expect(progress.get_by_role("status")).to_have_text("Finished.")
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(steps).to_have_count(0)
        expect(_button(page, "Reboot the Node")).to_be_enabled()
        assert len(sent) == 1                              # one press, one request; nothing repeated


def test_one_ask_per_pi_across_home_and_its_page(page, registry):
    """A restart asked on Home shows its progress on the Pi page, whose buttons wait; a reboot asked
    on the Pi page shows on Home, whose tiles say so."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
        house.shows(pi, hall=False)
        house.verdict(pi, hall="app_absent")
        connect(page, origin)
        visit(page, "#/home")
        expect(page.get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
        card = _main(page).get_by_role("group", name="Problems", exact=True).get_by_role("group").filter(
            has_text=re.compile(r"Hall: "))
        expect(card).to_have_count(1, timeout=SOON)
        card.get_by_role("button", name="Restart app", exact=True).click()
        restarting = f"Restarting the Player on {pi.handle}"
        expect(_main(page).get_by_role("list", name=restarting, exact=True)).to_be_visible(timeout=SOON)

        open_node(page, PAGE_NAME)
        restarting = f"Restarting the Player on {PAGE_NAME}"
        expect(_main(page).get_by_role("list", name=restarting, exact=True)).to_be_visible()
        expect(_restart(page)).to_be_disabled()
        expect(_button(page, "Reboot the Node")).to_be_disabled()

        # The restart runs to its end and is put away here; the reverse: a reboot asked here shows on Home.
        request_id = house.run_restart(pi)
        house.restart_reaches(pi, request_id, PlayerRestartStep.STOPPED)
        house.restart_done(pi, request_id)
        house.verdict(pi)
        house.shows(pi)
        progress = _main(page).get_by_role("group", name=restarting, exact=True)
        expect(progress.get_by_role("status")).to_have_text("Finished.", timeout=SOON)
        progress.get_by_role("button", name="Close", exact=True).click()
        expect(_button(page, "Reboot the Node")).to_be_enabled()
        _confirm_reboot(page, PAGE_NAME)
        visit(page, "#/home")
        expect(_main(page).get_by_role("list", name=f"Rebooting {HOME_NAME}", exact=True)).to_be_visible(timeout=SOON)
        wall = _main(page).get_by_role("region", name="Wall 1", exact=True)
        for name in ("Kitchen", "Hall"):
            expect(wall.get_by_role("group", name=name, exact=True)).to_contain_text(
                "Reboot requested — waiting for the Pi", timeout=SOON)


def _asked_steps(page, name):
    steps = _main(page).get_by_role("list", name=f"Restarting the Player on {name}", exact=True)
    expect(steps.get_by_role("listitem")).to_have_text(
        [re.compile(rf"Asked\s*{TIME}$"), re.compile(r"Stopped\s*Now$"),
         re.compile(r"Starting up\s*Not yet$"), re.compile(r"Running\s*Not yet$")], timeout=SOON)
    return steps


def test_restart_player_is_offered_with_or_without_frames_and_while_it_is_stopped(page, registry):
    """Mutation probe: offer it only while the Pi feeds a Frame, or only while the Player runs -> the
    spare Pi's stopped Player has no Restart Player, fails."""
    with home_server(registry) as (origin, house):
        posts = _posts(page, "/player-restarts")
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        spare = house.pi("10000000bbbb0002")
        house.player_says(spare, PlayerWord.STOPPED, None)
        house.shows(pi)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        expect(_player(page)).to_contain_text("Running")
        _player(page).get_by_role("button", name="Details of Player", exact=True).click()
        expect(_player(page)).to_contain_text("Software: 1.4.2")
        _restart(page).click()
        _asked_steps(page, PAGE_NAME)
        request_id = house.run_restart(pi)
        assert posts == [{"request_id": request_id}]
        assert house.broker.asked == [(pi.device_id, request_id)]
        house.restart_done(pi, request_id)

        spare_name = f"Node {spare.serial[-6:]}"
        open_node(page, spare_name)
        expect(_player(page)).to_contain_text("Stopped")
        _restart(page).click()
        _asked_steps(page, spare_name)
        started = house.run_restart(spare)
        assert house.broker.asked == [(pi.device_id, request_id), (spare.device_id, started)]


def test_the_players_word_and_notes_are_its_own_and_a_node_out_of_reach_reads_cant_tell(page, registry):
    """Each word is the Node's statement as Central holds it; with the Node not reached nothing it
    last said is shown, and Restart Player is not offered (decision 0038)."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        house.player_says(pi, PlayerWord.NOT_RESPONDING, RUN,
                          notes=(PlayerNote.OUT_OF_OPEN_FILES, PlayerNote.CANNOT_DRAW))
        connect(page, origin)
        open_node(page, PAGE_NAME)
        player = _player(page)
        expect(player).to_contain_text("Not responding")
        expect(player).to_contain_text("Out of open files")
        expect(player).to_contain_text("Could not start drawing")
        expect(_restart(page)).to_be_enabled()
        node = page.get_by_role("region", name="Node", exact=True)
        expect(node).to_contain_text("Online")
        expect(node).to_contain_text("Healthy")
        expect(node).to_contain_text("Version v1.4.2")

        house.unreached(pi)
        expect(player).to_contain_text("Can't tell", timeout=2 * SOON)   # the fleet host read comes every 15 s
        expect(player).not_to_contain_text("Not responding")
        expect(player).not_to_contain_text("Out of open files")
        expect(_restart(page)).to_have_count(0)
        # Acceptance 4: nothing the Node last said either, and no Reboot without a start to name.
        expect(node).to_contain_text("Offline")
        for gone in ("Healthy", "Version", "Raspberry"):
            expect(node).not_to_contain_text(gone)
        expect(page.get_by_role("main").get_by_role("button", name="Reboot the Node", exact=True)).to_have_count(0)


def test_a_restart_that_has_not_come_back_frees_the_pi_and_still_ends_when_it_does(page, registry):
    """Past Central's limit the progress says so and Retry is offered; the Player's later word still
    ends it. Mutation probe: stop reading once it is late -> it never finishes, fails."""
    with home_server(registry) as (origin, house):
        house.hub()
        pi = house.pi(SERIAL, ("kitchen", "Kitchen"))
        house.shows(pi)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        _restart(page).click()
        steps = _asked_steps(page, PAGE_NAME)
        request_id = house.run_restart(pi)
        house.restart_reaches(pi, request_id, PlayerRestartStep.STOPPED)
        house.age_restart(pi, request_id, PLAYER_RESTART_SECONDS + 20)
        progress = _main(page).get_by_role("group", name=f"Restarting the Player on {PAGE_NAME}", exact=True)
        expect(progress.get_by_role("alert")).to_contain_text("Has not come back", timeout=SOON)
        expect(progress.get_by_role("button", name="Retry", exact=True)).to_be_visible()
        expect(_restart(page)).to_have_count(0)            # not while it starts up: Retry is the way
        expect(_button(page, "Reboot the Node")).to_be_enabled()

        house.restart_done(pi, request_id)
        expect(_step(steps, "Running")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        expect(progress.get_by_role("status")).to_have_text("Finished.")
        expect(progress.get_by_role("alert")).to_have_count(0)
