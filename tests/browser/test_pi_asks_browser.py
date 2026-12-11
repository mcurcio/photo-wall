"""What the console asks of a Node, from its own page alone (owner's answer N3 = A, 2026-12-11; decision 0038).

A Node's page offers Restart Player (its Player section: with or without Frames, while Central hears the
Node) and Reboot the Node (its Node section). What was asked is kept outside the page (domain/pi-asks.ts), so
it is still there on coming back, and the Node's buttons wait while it has not ended. Against Central's real routes and worker handlers, with the house of Home's tests
(home_house.py): a recording broker for the restart, the real reboot handler for Reboot the Node.

Every assertion is behavioural (role, text, what Central received).
"""

import os
import re

import pytest
from console_tasks import connect, open_node, visit
from home_house import RUN, home_server
from playwright.sync_api import expect
from test_registry import ADMIN

from central.fleet.player_restart import PLAYER_RESTART_SECONDS, PLAYER_RESTARTS_PATH
from contracts.layers import PlayerNote, PlayerRestartStep, PlayerWord

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

SOON = 15_000                       # ms: a Node's page reads every 5 s, a request's progress every 2 s
TIME = r"\d\d:\d\d(:\d\d)?"         # a time of day as the console says it
SERIAL = "10000000aaaa0001"
PAGE_NAME = f"Node {SERIAL[-6:]}"  # its own page's name for it (contracts/node_link.py `node_name`)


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


def _stopped_player(house):
    """One Node feeding Kitchen and Hall, its Player stopped."""
    house.hub()
    pi = house.pi(SERIAL, ("kitchen", "Kitchen"), ("hall", "Hall"))
    house.shows(pi)
    house.verdict(pi, hall="app_absent")
    return pi


def _restarting(page):
    title = f"Restarting the Player on {PAGE_NAME}"
    return (_main(page).get_by_role("group", name=title, exact=True),
            _main(page).get_by_role("list", name=title, exact=True))


OTHER = "11111111-2222-4333-8444-555555555555"


def _asked_elsewhere(page, origin, pi):
    """Another tab's Restart Player of this Node."""
    answer = page.request.post(origin + PLAYER_RESTARTS_PATH.format(device_id=pi.device_id),
                               headers={"Authorization": "Bearer " + ADMIN}, data={"request_id": OTHER})
    assert answer.status == 200, answer.text()


def test_a_request_left_for_another_page_is_still_in_progress_on_coming_back(page, registry):
    """Design language §5, Feedback timing: the person may leave and come back. The steps are still there, the
    Node's buttons wait, and nothing was asked again."""
    with home_server(registry) as (origin, house):
        posts = _posts(page, "/player-restarts")
        pi = _stopped_player(house)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        _restart(page).click()
        progress, steps = _restarting(page)
        expect(_step(steps, "Asked")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        request_id = house.run_restart(pi)

        visit(page, "#/schedule")
        expect(steps).to_have_count(0)
        house.restart_reaches(pi, request_id, PlayerRestartStep.STOPPED)      # while the page is not shown
        open_node(page, PAGE_NAME)
        expect(_step(steps, "Stopped")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        expect(progress.get_by_role("status")).to_have_text("Waiting for “Starting up”.")
        expect(_button(page, "Reboot the Node")).to_be_disabled()
        assert posts == [{"request_id": request_id}] and house.broker.asked == [(pi.device_id, request_id)]


def test_a_restart_that_fails_says_not_restarted_with_retry_and_another_one_is_never_read_as_it(page, registry):
    """The broker could not stop the Player: the step it stopped at, the plain reason, Retry as a new
    request a person makes."""
    with home_server(registry) as (origin, house):
        posts = _posts(page, "/player-restarts")
        pi = _stopped_player(house)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        _restart(page).click()
        progress, steps = _restarting(page)
        expect(_step(steps, "Asked")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        request_id = house.run_restart(pi)
        house.restart_reaches(pi, request_id, PlayerRestartStep.COULD_NOT_STOP)

        failed = progress.get_by_role("alert")
        expect(failed).to_contain_text(f"{PAGE_NAME}: Not restarted.", timeout=SOON)
        expect(failed).to_contain_text("The Player could not be stopped, so nothing was started.")
        expect(failed).to_contain_text("Photo Wall does not try again by itself.")
        expect(_step(steps, "Stopped")).to_have_text(re.compile(r"Did not happen$"))
        expect(progress.get_by_role("status")).to_have_count(0)      # the card says why, once
        expect(_main(page)).not_to_contain_text(re.compile(r"could_not_stop|node_player_restart"))
        assert house.broker.asked == [(pi.device_id, request_id)]      # asked once; nothing retried by itself

        # Another restart of this Node follows (another tab's): Central's read answers the newest
        # only, and its steps never become this request's, which stays as it ended.
        _asked_elsewhere(page, origin, pi)
        house.restart_reaches(pi, house.run_restart(pi), PlayerRestartStep.STOPPED)
        page.wait_for_timeout(5000)                     # past two reads of the progress
        expect(failed).to_contain_text("The Player could not be stopped, so nothing was started.")
        expect(_step(steps, "Stopped")).to_have_text(re.compile(r"Did not happen$"))
        house.restart_reaches(pi, OTHER, PlayerRestartStep.COULD_NOT_START)   # and it ends

        failed.get_by_role("button", name="Retry", exact=True).click()
        expect(progress.get_by_role("alert")).to_have_count(0)
        expect(_step(steps, "Asked")).to_have_text(re.compile(rf"{TIME}$"), timeout=SOON)
        assert len(posts) == 2 and posts[0] != posts[1]                       # a new request, sent once


def test_a_restart_central_refuses_stops_at_asked_and_says_why_in_words(page, registry):
    """Another restart of the Node is already queued (another tab's): Central answers 409. The
    progress says the request was not taken, in words and never by its code, and nothing is "waiting"."""
    with home_server(registry) as (origin, house):
        pi = _stopped_player(house)
        connect(page, origin)
        open_node(page, PAGE_NAME)
        _asked_elsewhere(page, origin, pi)
        _restart(page).click()
        progress, steps = _restarting(page)
        refused = progress.get_by_role("alert")
        expect(refused).to_contain_text(f"{PAGE_NAME}: Not restarted.", timeout=SOON)
        expect(refused).to_contain_text("Another restart of this Player is already on its way.")
        expect(refused.get_by_role("button", name="Retry", exact=True)).to_be_visible()
        # The list agrees with the card: it stopped at its first step, and nothing is awaited.
        expect(steps.get_by_role("listitem")).to_have_text(
            [re.compile(r"Asked\s*Did not happen$"), re.compile(r"Stopped\s*Not yet$"),
             re.compile(r"Starting up\s*Not yet$"), re.compile(r"Running\s*Not yet$")])
        expect(progress.get_by_role("status")).to_have_count(0)
        expect(progress).not_to_contain_text("Waiting for")
        expect(_main(page)).not_to_contain_text("node_player_restart_outstanding")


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
