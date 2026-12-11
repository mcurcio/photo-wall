"""Behavioral browser checks for onboarding & binding at /console (Bead 9).

Reuses the existing operator browser harness (real Chromium against the
production create_app on an ephemeral loopback listener, the disposable-schema
`registry` fixture, and the autouse `page_errors` guard). Equipment is seeded
directly through the registry (as the `installation`/`enroll` fixtures do) so the
console renders real inventory: unbound Players, real Frame generations, and a
real returning-Pi reassociation. The boxes are on Hardware (Console by Domain E1 U1): a list
with one row per Pi and one page per Pi (one-pi-page S3), whose HDMI ports offer Identify on a free
port and whose Danger zone holds Disconnect every Frame and Retire; a Frame is connected and
disconnected from its own page's Hardware tab.

This is the redesign's OWN /console binding coverage. It does NOT touch or
inherit the legacy tests/browser/test_operator_browser.py (which asserts the old
flat page at /, unchanged until the Bead 17 cutover).

Every assertion is BEHAVIORAL — role/text/visible state — and locates Players and
Frames by identity/label, never by SVG coordinates or DOM structure (design §1c).
"""

import json
import os
import re

import pytest
from console_tasks import (
    connect,
    frame_name,
    go,
    hardware_list,
    open_frame,
    open_pi,
    player_name,
    visible_page,
)
from operator_harness import (
    POLL_MS,
    RequestGate,
    assert_fits_width,
    drive_poll,
    operator_server,
    pause_page_clock,
    run_page_clock,
    sign_in,
)
from playwright.sync_api import expect
from support.devices import node_of, seed_device
from support.frames import frame_create
from support.output_report import report_modes
from test_registry import ADMIN, enroll

from central.content_catalog.catalog import device_id_for_serial
from central.runtime import Contribution, Scene
from central.runtime_store import RuntimeStore

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)



def _placed_frame(registry, frame_id):
    # A frame with a distinct (non-origin) position so it renders on the plan and
    # is selectable by identity, rather than being routed to the Unplaced tray.
    registry.create_frame(frame_create(frame_id, x_mm=100, y_mm=100), by="console")


def _port(output_id):
    """The Frame page's name for an HDMI connector (health.js `portName`): HDMI-A-1 is HDMI 1."""
    return re.sub(r"^HDMI-[A-Z]-(\d+)$", r"HDMI \1", output_id)


def _option(scope, device_id, output_id="HDMI-A-1"):
    """A free Output in the chooser, by its one wording: handle · output id · Free (the
    handle is the Player id's last six characters when there is no netboot record)."""
    return scope.get_by_role("radio", name=f"{device_id[-6:]} · {_port(output_id)} · Free", exact=True)


def _choices(scope):
    """The binding chooser's radios alone: the Hardware tab also holds other radio groups (the
    turn control, "How the screen hangs"), so a count over every radio is not the chooser's."""
    return scope.get_by_role("radiogroup", name="Choose a Pi and HDMI port", exact=True
                             ).get_by_role("radio")


def _poll(page):
    """Run the paused page clock one poll interval and wait for that poll to finish."""
    drive_poll(page)


def _poll_under_dialog(page):
    """`_poll` while a modal dialog is open: the dialog hides the rest of the page from the
    accessibility tree, so the snapshot status is found among the hidden."""
    status = page.get_by_role("group", name="Snapshot status", exact=True, include_hidden=True)
    with page.expect_response("**/v1/operator/snapshot"):
        page.clock.run_for(POLL_MS)
    expect(status).not_to_have_attribute("aria-busy", "true")


def _dialog(page):
    return page.get_by_role("dialog")


def _retire_dialog(page, name):
    """The Pi page's Retire dialog: "Retire <the Pi's name>?" (domain/pi-equipment.tsx)."""
    return page.get_by_role("dialog", name=f"Retire {name}?", exact=True)


def _retire_opener(scope):
    """The Danger zone's Retire, offered once the Pi feeds no Frame."""
    return scope.get_by_role("region", name="Danger zone", exact=True).get_by_role(
        "button", name="Retire Pi…", exact=True)


def _type_handle_and_retire(page, player_id, name):
    dialog = _retire_dialog(page, name)
    dialog.get_by_label(f"Type {name[-6:]} to confirm", exact=True).fill(name[-6:])
    dialog.get_by_role("button", name=f"Retire {name}", exact=True).click()


def _port_row(page, port):
    """One HDMI port's row on the Pi page: the group named by its port ("HDMI 1")."""
    return page.get_by_role("region", name="HDMI ports", exact=True).get_by_role(
        "group", name=port, exact=True)


def _bound(registry, frame_id="bound-1", count=1):
    """A placed frame bound to a fresh Player's HDMI-A-1 (generation 1); the Player id."""
    identity, _, _ = enroll(registry, count=count)
    _placed_frame(registry, frame_id)
    registry.bind(frame_id, node_of(registry, identity["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
    return identity["player_id"]


def _disconnect_dialog(page, name):
    """The Frame page's Disconnect, the one confirm (domain/hdmi-port.tsx `DisconnectDialog`):
    "Disconnect <name> from <the Pi's name>?"."""
    return page.get_by_role("dialog", name=re.compile(rf"^Disconnect {re.escape(name)} from .+\?$"))


def _disconnect(dialog, name):
    """The Disconnect dialog's confirm: "Disconnect <name>" (a plain confirm, one-pi-page §2 D20)."""
    return dialog.get_by_role("button", name=f"Disconnect {name}", exact=True)


def _open_unbind(page, registry, frame_id="bound-1"):
    """The Frame's Hardware tab, its Disconnect dialog open; the tab, the dialog and the Frame's name."""
    name = frame_name(registry, frame_id)
    inspector = open_frame(page, frame_id, "hardware")
    inspector.get_by_role("button", name="Disconnect from this Pi", exact=True).click()
    dialog = _disconnect_dialog(page, name)
    expect(dialog).to_be_visible()
    return inspector, dialog, name


def _binding_requests(page):
    """Every unbind request the page sends, in order."""
    sent = []
    page.on("request", lambda request: sent.append(request.url)
            if request.method == "DELETE" and request.url.endswith("/binding") else None)
    return sent


def _disconnect_output(registry, player_id, output_id):
    """The Pi's Display Host reports no Panel on this Output now."""
    with registry.db.transaction() as conn:
        device_id = conn.execute("SELECT device_id FROM players WHERE id=%s", (player_id,)).fetchone()["device_id"]
    report_modes(registry, device_id, (output_id,), None)


def test_an_enrolled_player_appears_on_the_hardware_list(page, registry):
    # A freshly enrolled Player is unbound and not retired: one row on the list, by name.
    identity, _, _ = enroll(registry, count=2)
    name = player_name(registry, identity["player_id"])
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")

        players = hardware_list(page).get_by_role("table", name="Not driving a Frame", exact=True)
        row = players.get_by_role("row").filter(
            has=page.get_by_role("link", name=name, exact=True))
        expect(row).to_have_count(1)
        expect(row).to_contain_text("Standing: Feeds no Frame · enrolled")


def test_unbound_output_identify_requests_exact_output_and_explains_no_display(page, registry):
    identity, _, _ = enroll(registry, count=2)
    player_id = identity["player_id"]
    _disconnect_output(registry, player_id, "HDMI-A-2")
    name = player_name(registry, player_id)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, name)
        first = _port_row(page, "HDMI 1")
        identify = first.get_by_role("button", name="Identify HDMI 1", exact=True)
        no_display = _port_row(page, "HDMI 2").get_by_role("button", name="Identify HDMI 2", exact=True)
        expect(identify).to_be_enabled()
        expect(no_display).to_be_disabled()
        expect(no_display).to_have_accessible_description(
            "Connect a display")

        gate = RequestGate(page, "**/v1/operator/node/devices/*/outputs/*/identify")
        gate.holding = True
        identify.click()
        gate.wait_held()
        assert gate.seen == 1
        assert gate.held[0].request.url.endswith(
            f"/v1/operator/node/devices/{node_of(registry, player_id)}/outputs/HDMI-A-1/identify")
        expect(identify).to_be_disabled()  # a second click cannot duplicate the request
        gate.release(status=202, content_type="application/json", body=json.dumps({
            "request_id": "synthetic-request", "output_id": "HDMI-A-1",
            "expires_at": registry.clock.utc() + 15,
        }))
        expect(first.get_by_role("status")).to_have_text(
            "Identify requested for HDMI 1. Check the Display; "
            "this request expires in 15 seconds.")
        expect(identify).to_be_enabled()


@pytest.mark.parametrize("status, error, expected", [
    (404, "unknown_output", "This HDMI port changed or the Pi can no longer be asked. "
                            "Read the page again before trying again."),
    (409, "output_disconnected", "This HDMI port changed or the Pi can no longer be asked. "
                                 "Read the page again before trying again."),
    # Console DDD §19: Central's identify_unsupported names its cause.
    (409, "identify_unsupported", "This Pi's photo app does not offer Identify yet."),
    (503, "server_unavailable", "The outcome is unknown. Check the Display before trying again."),
    (422, "something_else", "Central refused Identify. Read the page again and try again."),
])
def test_unbound_output_identify_failure_is_honest(page, registry, status, error, expected):
    identity, _, _ = enroll(registry, count=1)
    name = player_name(registry, identity["player_id"])
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, name)
        first = _port_row(page, "HDMI 1")
        identify = first.get_by_role("button", name="Identify HDMI 1", exact=True)
        gate = RequestGate(page, "**/v1/operator/node/devices/*/outputs/*/identify")
        gate.holding = True
        identify.click()
        gate.wait_held()
        gate.release(status=status, content_type="application/json",
                     body=json.dumps({"error": error}))
        expect(first.get_by_role("alert")).to_have_text(expected)
        expect(identify).to_be_enabled()


def test_binding_pending_output_shows_review_and_calibrate_cta(page, registry):
    identity, _, _ = enroll(registry, count=1)  # an unbound Player with HDMI-A-1
    _placed_frame(registry, "wall-1")
    name = player_name(registry, identity["player_id"])
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        player = open_pi(page, name)
        expect(player).to_contain_text("Standing: Feeds no Frame")

        # Open the Frame's Hardware tab, choose the unbound Output and bind it.
        inspector = open_frame(page, "wall-1", "hardware")
        _option(inspector, node_of(registry, identity["player_id"])).check()
        inspector.get_by_role("button", name="Connect Frame wall-1", exact=True).click()

        # The tab shows the amber "Review required" state and the CTA...
        expect(inspector.get_by_text("Connected. Set this Frame", exact=False)).to_be_visible()
        cta = inspector.get_by_role("button", name="Set its position", exact=True)
        expect(cta).to_be_visible()

        # ...and the CTA switches the Frame page to its Position tab.
        cta.click()
        expect(inspector.get_by_role("tabpanel", name="Position", exact=True)).to_be_visible()

        # On its Pi page the Pi now feeds the Frame on HDMI 1 (refreshed via useMutate), with a
        # link to the Frame's page.
        player = open_pi(page, name)
        expect(player).to_contain_text("Standing: Feeds 1 Frame")
        frame = frame_name(registry, "wall-1")
        port = _port_row(page, "HDMI 1")
        expect(port).to_contain_text(f"Feeds {frame}")
        expect(port.get_by_role("link", name=frame, exact=True)).to_have_attribute(
            "href", "#/wall/frames/wall-1/overview")


def test_retiring_an_unbound_player_marks_it_retired_and_drops_its_output(page, registry):
    # Bead G1 (SR-retire): the console must re-host the legacy "Retire a Player"
    # control (legacy test_operator_browser.py:137-141) so the cutover keeps
    # content parity. Retiring an unbound Player marks it Retired on its page AND
    # removes its Output from the Binding facet's bind choices.
    identity, _, _ = enroll(registry, count=1)  # an unbound Player with HDMI-A-1
    _placed_frame(registry, "wall-r")
    player_id = identity["player_id"]
    name = player_name(registry, player_id)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)

        # Precondition: the Player's Output IS a bind candidate — the Binding
        # facet's chooser offers it.
        inspector = open_frame(page, "wall-r", "hardware")
        expect(_option(inspector, node_of(registry, player_id))).to_be_visible()

        # Retire the unbound Player from its Hardware page (a deliberate, labelled action),
        # typing its handle to confirm (slice 2 §7).
        player = open_pi(page, name)
        _retire_opener(player).click()
        _type_handle_and_retire(page, player_id, name)

        # Its page now reads Retired, offers no Retire, and its node records are not read.
        expect(player).to_contain_text("Standing: Retired")
        expect(_retire_opener(player)).to_have_count(0)
        expect(player).to_contain_text("Not read: this Pi is retired")

        # The retired Player's Output is not an option: no radio names it, and the
        # chooser says there is nothing free to bind (the Wall link returns to the frame).
        go(page, "wall")
        expect(inspector).to_be_visible()
        expect(_choices(inspector)).to_have_count(0)
        expect(inspector.get_by_text("No free HDMI port has a Display connected",
                                     exact=False)).to_be_visible()


def test_connect_with_a_rejected_token_shows_not_accepted_and_returns_to_login(page, registry):
    # Bead G3 (SR-parity, GAP 4), on the pass A sign-in screen: a rejected
    # operator token must surface an explicit "not accepted" message and stay on
    # the sign-in screen — NOT silently blank (legacy
    # test_operator_browser.py:99-104,164-177).
    identity, _, _ = enroll(registry, count=1)
    _placed_frame(registry, "auth-1")
    with operator_server(registry.db, registry.clock) as origin:
        # Sign in with a WRONG token: Central answers the sign-in with 401 and
        # issues no cookie.
        sign_in(page, origin, token="not-the-admin-token")

        # The 401 surfaces an explicit auth-rejected message...
        expect(page.get_by_role("alert")).to_contain_text("not accepted")
        # ...the field was cleared on submit (the token is kept nowhere), and the
        # console stays on the sign-in screen: NO connected content rendered.
        expect(page.get_by_label("Operator token")).to_have_value("")
        expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
        expect(page.get_by_role("region", name="Pis", exact=True)).to_have_count(0)

        # Recovery: the CORRECT token signs in and the real inventory renders,
        # and the rejection message is gone.
        page.get_by_label("Operator token").fill(ADMIN)
        page.get_by_role("button", name="Sign in", exact=True).click()
        go(page, "wall")
        expect(page.get_by_role("button", name="Frame auth-1", exact=True)).to_be_visible()
        expect(page.get_by_role("alert")).to_have_count(0)
        expect(page.get_by_role("button", name="Sign in", exact=True)).to_have_count(0)


def test_stale_generation_bind_surfaces_the_reload_review_message(page, registry):
    identity, _, _ = enroll(registry, count=1)
    _placed_frame(registry, "stale-1")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)

        # The operator chooses the Output while the console holds the Frame at
        # generation 0: the choice captures that generation.
        inspector = open_frame(page, "stale-1", "hardware")
        _option(inspector, node_of(registry, identity["player_id"])).check()

        # Server-side, advance the Frame's generation (bind then unbind each bump it),
        # and let a poll deliver the new generation to the console. The Output is free
        # again, so the choice stands.
        registry.bind("stale-1", node_of(registry, identity["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
        registry.unbind("stale-1", expected_generation=1, by="console")
        _poll(page)
        expect(_option(inspector, node_of(registry, identity["player_id"]))).to_be_checked()

        # The bind carries the CAPTURED generation (0), not the live one (2) -> 409
        # binding_generation_conflict -> the distinctive reload/review wording.
        inspector.get_by_role("button", name="Connect Frame stale-1", exact=True).click()
        expect(
            inspector.get_by_text("This Frame changed", exact=False)
        ).to_be_visible()
        assert registry.inventory().frames[0].device_id is None

        # The attempt spent the stale choice: nothing is checked and Bind is disabled.
        # Choosing again captures the live generation (2), and that bind succeeds.
        option = _option(inspector, node_of(registry, identity["player_id"]))
        expect(option).not_to_be_checked()
        bind_button = inspector.get_by_role("button", name="Connect Frame stale-1", exact=True)
        expect(bind_button).to_be_disabled()
        option.check()
        bind_button.click()
        expect(inspector.get_by_text("Connected. Set this Frame", exact=False)).to_be_visible()
        assert registry.inventory().frames[0].device_id == node_of(registry, identity["player_id"])


def test_the_second_output_of_a_bound_player_is_bindable_and_stored(page, registry):
    # The tracer (slice 2 §10): a two-output Player has HDMI-A-1 bound; the operator
    # binds an unbound Frame to HDMI-A-2, chosen explicitly.
    identity, _, _ = enroll(registry, count=2)
    player_id = identity["player_id"]
    _placed_frame(registry, "left")
    registry.create_frame(frame_create("right", x_mm=600, y_mm=100), by="console")
    registry.bind("left", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector = open_frame(page, "right", "hardware")

        # The bound HDMI-A-1 is not offered; HDMI-A-2 is, and nothing is selected.
        expect(_choices(inspector)).to_have_count(1)
        second = _option(inspector, node_of(registry, player_id), "HDMI-A-2")
        expect(second).not_to_be_checked()
        second.check()
        inspector.get_by_role("button", name="Connect Frame right", exact=True).click()
        expect(inspector.get_by_text("Connected. Set this Frame", exact=False)).to_be_visible()

        frames = {frame.id: frame for frame in registry.inventory().frames}
        assert (frames["right"].device_id, frames["right"].output_id) == (node_of(registry, player_id), "HDMI-A-2")
        assert (frames["left"].device_id, frames["left"].output_id) == (node_of(registry, player_id), "HDMI-A-1")


def test_bind_is_disabled_until_the_operator_chooses(page, registry):
    identity, _, _ = enroll(registry, count=1)
    _placed_frame(registry, "choose-1")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector = open_frame(page, "choose-1", "hardware")
        # One option, and still nothing is chosen for the operator.
        option = _option(inspector, node_of(registry, identity["player_id"]))
        expect(option).not_to_be_checked()
        bind_button = inspector.get_by_role("button", name="Connect Frame choose-1", exact=True)
        expect(bind_button).to_be_disabled()
        option.check()
        expect(bind_button).to_be_enabled()


def test_a_chosen_output_that_vanishes_on_a_poll_is_cleared_and_announced(page, registry):
    identity, _, _ = enroll(registry, count=1)
    player_id = identity["player_id"]
    _placed_frame(registry, "mine")
    registry.create_frame(frame_create("theirs", x_mm=600, y_mm=100), by="console")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)
        inspector = open_frame(page, "mine", "hardware")
        _option(inspector, node_of(registry, player_id)).check()

        # Another operator binds that Output elsewhere; the next poll removes it.
        registry.bind("theirs", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
        _poll(page)

        expect(inspector.get_by_role("status")).to_contain_text(
            f"{node_of(registry, player_id)[-6:]} · HDMI 1 · Free is no longer available")
        expect(_choices(inspector)).to_have_count(0)
        expect(inspector.get_by_role("button", name="Connect Frame mine", exact=True)).to_be_disabled()


def test_no_display_and_retired_outputs_are_never_offered(page, registry):
    dark, _, _ = enroll(registry, count=2)
    gone, _, _ = enroll(registry, count=1)
    _disconnect_output(registry, dark["player_id"], "HDMI-A-2")
    registry.retire(node_of(registry, gone["player_id"]), by="console")
    _placed_frame(registry, "only")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector = open_frame(page, "only", "hardware")
        # Exactly the one free Output: the no-display HDMI-A-2 and the retired Player's
        # HDMI-A-1 are excluded.
        expect(_choices(inspector)).to_have_count(1)
        expect(_option(inspector, node_of(registry, dark["player_id"]), "HDMI-A-1")).to_be_visible()
        expect(inspector.get_by_role("radio", name=node_of(registry, gone["player_id"])[-6:], exact=False)
               ).to_have_count(0)


def test_a_returning_bound_player_shows_its_enrollment_on_its_page_and_no_wall_banner(
        page, registry):
    # Console DDD §19 (gap 19): the Wall's "Recovered" banner, a browser diff of epochs, is
    # gone; the Pi page's Connection › Details carries Central's enrollment record instead.
    identity, key, request = enroll(registry, count=2)
    player_id = identity["player_id"]
    _placed_frame(registry, "rec-2")
    registry.bind("rec-2", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    name = player_name(registry, player_id)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        expect(page.get_by_role("button", name="Frame rec-2", exact=True)).to_be_visible()

        # The box reboots: re-enrolling by the same serial keeps the Player and its Binding
        # and bumps its authority epoch.
        registry.clock.advance(90)
        enroll(registry, key=key, device_id=request.device_id, count=2)
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(page.get_by_role("button", name="Frame rec-2", exact=True)).to_be_visible()
        expect(page.get_by_text("Recovered", exact=False)).to_have_count(0)

        open_pi(page, name)
        connection = page.get_by_role("region", name="Connection", exact=True)
        connection.get_by_role("button", name="Details", exact=True).click()
        expect(connection).to_contain_text(
            "Enrollment: Player app enrolled 0 s ago (authority epoch 2)")


def test_a_bound_players_free_second_output_can_be_identified_from_both_homes(page, registry):
    # Console DDD §19: Central identifies any connected, unbound Output of an active Player,
    # so one rule (players.js identifyOffer) offers it on the Pi page and on an unbound
    # Frame's picker, whatever the Player's standing; a port that feeds a Frame offers none
    # (one-pi-page §2 D24: its Frame already says which display it is).
    identity, _, _ = enroll(registry, count=2)
    player_id = identity["player_id"]
    _placed_frame(registry, "taken")
    _placed_frame(registry, "spare")
    registry.bind("taken", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    name = player_name(registry, player_id)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        player = open_pi(page, name)
        expect(player).to_contain_text("Standing: Feeds 1 Frame · HDMI 2 free")
        bound = _port_row(page, "HDMI 1").get_by_role("button", name=re.compile("^Identify"))
        second = _port_row(page, "HDMI 2")
        free = second.get_by_role("button", name="Identify HDMI 2", exact=True)
        expect(bound).to_have_count(0)
        expect(free).to_be_enabled()

        sent = []
        page.route("**/v1/operator/node/devices/*/outputs/*/identify", lambda route: (
            sent.append(route.request.url),
            route.fulfill(status=202, content_type="application/json", body=json.dumps({
                "request_id": "synthetic-request", "output_id": "HDMI-A-2",
                "expires_at": registry.clock.utc() + 15})))[-1])
        free.click()
        expect(second.get_by_role("status")).to_contain_text("Identify requested for HDMI 2")

        inspector = open_frame(page, "spare", "hardware")
        expect(_choices(inspector)).to_have_count(1)
        picker = inspector.get_by_role("radiogroup", name="Choose a Pi and HDMI port", exact=True)
        picker.get_by_role("button", name="Identify HDMI 2", exact=True).click()
        expect(inspector.get_by_role("status").filter(
            has_text="Identify requested for HDMI 2. Check the Display; this request expires in 15 seconds."
        )).to_be_visible()
        assert [url.endswith(f"/v1/operator/node/devices/{node_of(registry, player_id)}/outputs/HDMI-A-2/identify")
                for url in sent] == [True, True]


# --- One confirmation pattern (slice 2 §7).


def test_retire_is_enabled_only_by_typing_the_handle(page, registry):
    identity, _, _ = enroll(registry, count=1)
    player_id = identity["player_id"]
    name = player_name(registry, player_id)
    handle = name[-6:]  # a Pi's name ends with its handle (players.js `piHandle`)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        player = open_pi(page, name)
        opener = _retire_opener(player)
        opener.click()
        dialog = _retire_dialog(page, name)
        expect(dialog).to_contain_text("No undo, even after re-imaging")
        confirm = dialog.get_by_role("button", name=f"Retire {name}", exact=True)
        typed = dialog.get_by_label(f"Type {handle} to confirm", exact=True)
        expect(confirm).to_be_disabled()
        typed.fill("x" + handle[1:])
        expect(confirm).to_be_disabled()
        typed.fill(handle.upper())  # case-insensitive
        expect(confirm).to_be_enabled()

        # Esc cancels while idle: nothing is sent and focus returns to the opener.
        page.keyboard.press("Escape")
        expect(dialog).to_have_count(0)
        expect(opener).to_be_focused()
        assert registry.inventory().players[0].retired_at is None

        opener.click()
        _type_handle_and_retire(page, player_id, name)
        expect(player).to_contain_text("Standing: Retired")
        # Focus successor: the Pi's name, the page's heading; a status line says what happened.
        expect(page.get_by_role("heading", level=1, name=name, exact=True)).to_be_focused()
        expect(page.get_by_text(f"{name} is retired.", exact=True)).to_be_visible()


def test_esc_is_blocked_while_an_unbind_is_in_flight_even_when_repeated(page, registry):
    _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector, dialog, name = _open_unbind(page, registry)
        gate = RequestGate(page, "**/v1/operator/frames/*/binding")
        gate.holding = True
        _disconnect(dialog, name).click()
        gate.wait_held()

        page.keyboard.press("Escape")
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role("button", name="Cancel", exact=True)).to_be_disabled()

        gate.holding = False
        gate.release()
        expect(dialog).to_have_count(0)
        # Focus successor: the Frame's output chooser, now that it is unbound.
        expect(inspector.get_by_role("radiogroup", name="Choose a Pi and HDMI port")).to_be_focused()
        expect(inspector.get_by_role("status")).to_have_text(f"{name} is disconnected from its Pi.")
        assert registry.inventory().frames[0].device_id is None


def test_the_disconnect_dialog_says_what_goes_dark_and_what_is_planned_again(page, registry):
    player_id = _two_bound(registry, live_run_on="left")
    left, right = frame_name(registry, "left"), frame_name(registry, "right")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        _inspector, dialog, _name = _open_unbind(page, registry, "left")
        expect(dialog).to_contain_text(f"{left} goes dark now on HDMI 1.")
        expect(dialog.get_by_role("list", name="Scenes on it now").get_by_role("listitem")
               ).to_have_text(["lobby-loop"])
        expect(dialog).to_contain_text(f"The Pi's other Frames are planned again too: {right}.")
        # A plain confirm (one-pi-page §2 D20); Cancel sends nothing and leaves it connected.
        dialog.get_by_role("button", name="Cancel", exact=True).click()
        expect(dialog).to_have_count(0)
        assert {frame.id: frame.device_id for frame in registry.inventory().frames}["left"] == node_of(registry, player_id)


def test_an_unbind_with_a_stale_generation_is_changed_terminal_and_never_resent(page, registry):
    player_id = _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)
        sent = _binding_requests(page)
        _inspector, dialog, name = _open_unbind(page, registry)  # captures generation 1

        # The Frame changes under the open dialog (unbound, then bound again: generation
        # 3), and a poll delivers that to the console.
        registry.unbind("bound-1", expected_generation=1, by="console")
        registry.bind("bound-1", node_of(registry, player_id), "HDMI-A-1", expected_generation=2, by="console")
        _poll_under_dialog(page)

        _disconnect(dialog, name).click()
        expect(dialog.get_by_role("status")).to_have_text(
            "Changed since you opened this. Reopen to review.")
        # Ended: no confirm remains, only Close, and exactly one request was ever sent.
        expect(_disconnect(dialog, name)).to_have_count(0)
        expect(dialog.get_by_role("button", name="Close", exact=True)).to_be_visible()
        page.wait_for_timeout(300)
        assert len(sent) == 1
        assert registry.inventory().frames[0].device_id == node_of(registry, player_id)


def test_an_unbind_that_already_happened_reads_already_done(page, registry):
    _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)
        _inspector, dialog, name = _open_unbind(page, registry)
        registry.unbind("bound-1", expected_generation=1, by="console")
        _disconnect(dialog, name).click()
        expect(dialog.get_by_role("status")).to_have_text("Already done.")
        expect(dialog.get_by_role("alert")).to_have_count(0)
        expect(_disconnect(dialog, name)).to_have_count(0)


def test_an_unbind_that_gets_no_answer_reads_outcome_unknown(page, registry):
    _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        _inspector, dialog, name = _open_unbind(page, registry)
        page.route("**/v1/operator/frames/*/binding", lambda route: route.abort()
                   if route.request.method == "DELETE" else route.continue_())
        _disconnect(dialog, name).click()
        expect(dialog.get_by_role("status")).to_have_text(
            "Central did not answer. Check this after the next refresh.")
        expect(_disconnect(dialog, name)).to_have_count(0)


def test_an_unbind_answered_by_a_gateway_error_reads_outcome_unknown(page, registry):
    # A 5xx from Central or a gateway says nothing about whether the write applied.
    _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        _inspector, dialog, name = _open_unbind(page, registry)
        page.route("**/v1/operator/frames/*/binding", lambda route: route.fulfill(
            status=502, content_type="text/html", body="<h1>Bad Gateway</h1>")
            if route.request.method == "DELETE" else route.continue_())
        _disconnect(dialog, name).click()
        expect(dialog.get_by_role("status")).to_have_text(
            "Central did not answer. Check this after the next refresh.")
        expect(dialog.get_by_role("alert")).to_have_count(0)
        expect(_disconnect(dialog, name)).to_have_count(0)


def test_a_refresh_failure_after_an_unbind_is_not_a_refusal(page, registry):
    _bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector, dialog, name = _open_unbind(page, registry)
        page.route("**/v1/operator/snapshot", lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"error": "boom"}'))
        _disconnect(dialog, name).click()

        # The write is done: the dialog closes with the status line, and the failed
        # refresh shows only as "last refresh failed" -- never as a refusal.
        expect(dialog).to_have_count(0)
        expect(inspector.get_by_role("status")).to_have_text(f"{name} is disconnected from its Pi.")
        expect(page.get_by_text("last refresh failed", exact=False)).to_be_visible()
        expect(page.get_by_role("alert")).to_have_count(0)
        # The stale snapshot still reads bound, so no chooser: focus falls back to the
        # Disconnect button.
        expect(inspector.get_by_role("button", name="Disconnect from this Pi", exact=True)).to_be_focused()
        assert registry.inventory().frames[0].device_id is None


def test_a_disconnect_ends_the_set_its_position_call(page, registry):
    # The call after a taken bind belongs to that binding: once the Frame is disconnected it does
    # not come back, even when the Frame is connected again by someone else (Bind.forget).
    identity, _, _ = enroll(registry, count=1)
    player_id = identity["player_id"]
    _placed_frame(registry, "again")
    name = frame_name(registry, "again")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)
        inspector = open_frame(page, "again", "hardware")
        _option(inspector, node_of(registry, player_id)).check()
        inspector.get_by_role("button", name="Connect Frame again", exact=True).click()
        call = inspector.get_by_role("button", name="Set its position", exact=True)
        expect(call).to_be_visible()

        inspector.get_by_role("button", name="Disconnect from this Pi", exact=True).click()
        dialog = _disconnect_dialog(page, name)
        _disconnect(dialog, name).click()
        expect(dialog).to_have_count(0)
        expect(inspector.get_by_role("status")).to_have_text(f"{name} is disconnected from its Pi.")

        # Another operator connects it again (generation 2 -> 3); the next poll shows it bound.
        registry.bind("again", node_of(registry, player_id), "HDMI-A-1", expected_generation=2, by="console")
        _poll(page)
        expect(inspector.get_by_role("button", name="Disconnect from this Pi", exact=True)).to_be_visible()
        expect(call).to_have_count(0)


# --- Boot facts (slice 2 §5): each box's serial, from the shell's one fleet host read.

SERIAL = "10000000c0ffee42"
HOSTS = "**/v1/operator/node/hosts"


def _netbooted_player(registry, serial=SERIAL):
    """A Player whose Pi booted: a `devices` row (seeded by SQL, as the node boot path
    writes it) shares the Player's device_id, both derived from the serial."""
    device_id = device_id_for_serial(serial)
    with registry.db.transaction() as conn:
        seed_device(conn, device_id, serial, at=registry.clock.utc())
    identity, _, _ = enroll(registry, count=1, device_id=device_id)
    return identity["player_id"]


def _serial_option(scope, serial=SERIAL, output_id="HDMI-A-1"):
    return scope.get_by_role("radio", name=f"{serial[-6:]} · {_port(output_id)} · Free", exact=True)


def test_the_devices_serial_shows_in_the_chooser_and_on_the_pi_page(page, registry):
    _netbooted_player(registry)
    _placed_frame(registry, "boot-1")
    with operator_server(registry.db, registry.clock) as origin:
        sign_in(page, origin)
        inspector = open_frame(page, "boot-1", "hardware")
        # The handle is the serial's suffix (joined on device_id, not the Player id).
        expect(_serial_option(inspector)).to_be_visible()
        # The Player is named by its serial handle; the serial is its claim, served by the
        # fleet host read: no V1 boot record is shown.
        player = open_pi(page, f"Pi {SERIAL[-6:]}")
        connection = page.get_by_role("region", name="Connection", exact=True)
        connection.get_by_role("button", name="Details", exact=True).click()
        expect(connection).to_contain_text(
            f"Serial: Serial {SERIAL} (claimed at boot by the box, unverified)")
        expect(player).not_to_contain_text("Legacy netboot")


def test_the_hardware_list_names_boxes_by_their_distinct_serial_handles(page, registry):
    first_player = _netbooted_player(registry, SERIAL)
    second_player = _netbooted_player(registry, "10000000c0ffee93")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        players = hardware_list(page)
        first = players.get_by_role("link", name="Pi ffee42", exact=True)
        second = players.get_by_role("link", name="Pi ffee93", exact=True)
        expect(first).to_be_visible()
        expect(second).to_be_visible()

        # Each link opens that box's page; the Registry Player id is an identifier there.
        first.click()
        player = visible_page(page)
        expect(page.get_by_role("heading", level=1, name="Pi ffee42", exact=True)
               ).to_be_visible()
        expect(_retire_opener(player)).to_be_visible()
        expect(player.get_by_text(second_player, exact=False)).to_have_count(0)
        connection = page.get_by_role("region", name="Connection", exact=True)
        connection.get_by_role("button", name="Details", exact=True).click()
        expect(connection).to_contain_text(f"Serial {SERIAL}")
        expect(connection).to_contain_text(f"Registry Player {first_player}")


def test_missing_boot_facts_do_not_show_a_fallback_serial_handle(page, registry):
    identity, _, _ = enroll(registry, count=1)
    player_id = identity["player_id"]
    name = player_name(registry, player_id)
    page.route(HOSTS, lambda route: route.fulfill(
        status=503, content_type="application/json", body='{"error": "content_unavailable"}'))
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        listing = hardware_list(page)
        expect(listing).to_contain_text("Boot records unavailable")
        # Named by its device id, never by a guessed serial.
        expect(listing.get_by_role("link", name=name, exact=True)).to_be_visible()
        assert name == f"Pi {registry.inventory().players[0].device_id}"
        # The existing action remains available even when serial enrichment fails.
        player = open_pi(page, name)
        expect(_retire_opener(player)).to_be_visible()


def test_a_player_that_never_netbooted_is_named_by_its_device_id_handle(page, registry):
    identity, _, _ = enroll(registry, count=1)
    _placed_frame(registry, "boot-2")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        open_pi(page, player_name(registry, identity["player_id"]))
        # Its Boot facts, under Connection's Details, hold node records only, once read.
        connection = page.get_by_role("region", name="Connection", exact=True)
        expect(connection).to_contain_text(re.compile("Read from Central at|Not read from Central: "))
        connection.get_by_role("button", name="Details", exact=True).click()
        boot = connection.get_by_role("group", name="Boot", exact=True)
        expect(boot).not_to_contain_text("not read yet")
        expect(boot).not_to_contain_text("Netboot base")
        # Without a serial the handle is the device id's hash suffix.
        inspector = open_frame(page, "boot-2", "hardware")
        expect(_option(inspector, node_of(registry, identity["player_id"]))).to_be_visible()


def test_a_failed_boot_facts_read_keeps_the_serials(page, registry):
    _netbooted_player(registry)
    _placed_frame(registry, "boot-3")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        sign_in(page, origin)
        inspector = open_frame(page, "boot-3", "hardware")
        expect(_serial_option(inspector)).to_be_visible()

        # The next fleet host read (every 15 s) is refused, and Central answers 503.
        page.route(HOSTS, lambda route: route.fulfill(
            status=503, content_type="application/json", body='{"error": "content_unavailable"}'))
        with page.expect_response(HOSTS):
            run_page_clock(page, 35000)
        expect(inspector.get_by_text("Boot records unavailable", exact=False)).to_be_visible()
        # The last known serial is kept.
        expect(_serial_option(inspector)).to_be_visible()


def test_a_401_from_the_boot_facts_read_does_not_log_the_operator_out(page, registry):
    identity, _, _ = enroll(registry, count=1)
    _placed_frame(registry, "boot-4")
    name = player_name(registry, identity["player_id"])
    page.route(HOSTS, lambda route: route.fulfill(
        status=401, content_type="application/json", body='{"error": "unauthorized"}'))
    with operator_server(registry.db, registry.clock) as origin:
        with page.expect_response(HOSTS):
            sign_in(page, origin)
        go(page, "hardware")
        listing = hardware_list(page)
        expect(listing).to_contain_text("Boot records unavailable")
        # The session is untouched: a refresh still authenticates and applies.
        page.get_by_role("button", name="Refresh", exact=True).click()
        expect(page.get_by_text(re.compile(r"updated [01] s ago"))).to_be_visible()
        expect(page.get_by_text("not accepted", exact=False)).to_have_count(0)
        expect(listing.get_by_role("link", name=name, exact=True)).to_be_visible()


# --- The Pi page's HDMI ports and Danger zone (console DDD §9, one-pi-page S3).


def _danger(page):
    return page.get_by_role("region", name="Danger zone", exact=True)


def _two_bound(registry, *, live_run_on=None):
    """A two-output Player with frames `left` (HDMI-A-1) and `right` (HDMI-A-2), each at
    generation 1; optionally a live Run targeting one of them."""
    identity, _, _ = enroll(registry, count=2)
    player_id = identity["player_id"]
    _placed_frame(registry, "left")
    registry.create_frame(frame_create("right", x_mm=600, y_mm=100), by="console")
    registry.bind("left", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    registry.bind("right", node_of(registry, player_id), "HDMI-A-2", expected_generation=0, by="console")
    if live_run_on is not None:
        store = RuntimeStore(registry.db, registry.clock)
        store.command("set_scene", Scene(
            scene_id="lobby-loop", loop=True, cycle_seconds=30,
            contributions=(Contribution(target="frame:" + live_run_on,
                                        source_refs=("lobby-photos:1",)),)), by="console")
        store.command("activate", "lobby-loop", "lobby-activation", registry.clock.utc(), by="console")
    return player_id


def _open_unbind_all(page, registry, player_id):
    """The Danger zone's Disconnect every Frame, its dialog open (by role alone: once it ends, its
    title says what was done)."""
    name = player_name(registry, player_id)
    open_pi(page, name)
    _danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True).click()
    expect(page.get_by_role("dialog", name=f"Disconnect every Frame from {name}?", exact=True)).to_be_visible()
    return page.get_by_role("dialog")


def test_the_pi_page_lists_each_port_with_its_state_and_offers_no_retire_while_it_feeds_a_frame(
        page, registry):
    identity, _, _ = enroll(registry, count=2)
    player_id = identity["player_id"]
    name = player_name(registry, player_id)
    _placed_frame(registry, "lobby-left")
    registry.bind("lobby-left", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    _disconnect_output(registry, player_id, "HDMI-A-2")
    frame = frame_name(registry, "lobby-left")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        player = open_pi(page, name)
        expect(player).to_contain_text("Standing: Feeds 1 Frame")
        ports = page.get_by_role("region", name="HDMI ports", exact=True).get_by_role("group")
        expect(ports).to_have_count(2)
        first, second = _port_row(page, "HDMI 1"), _port_row(page, "HDMI 2")
        expect(first).to_contain_text(f"Feeds {frame}")
        expect(first.get_by_role("link", name=frame, exact=True)).to_have_attribute(
            "href", "#/wall/frames/lobby-left/overview")
        first.get_by_role("button", name="Details", exact=True).click()
        expect(first).to_contain_text(
            "Display now: Display Host reported Panel connected now · first received")
        expect(second).to_contain_text("No Frame yet")
        expect(second.get_by_role("link", name="Connect it from a Frame's Hardware tab", exact=True)
               ).to_have_attribute("href", "#/wall")
        second.get_by_role("button", name="Details", exact=True).click()
        expect(second).to_contain_text(
            "Display now: Display Host reported No Panel connected now · first received")
        # While it feeds a Frame: Disconnect every Frame, and Retire later.
        expect(_retire_opener(player)).to_have_count(0)
        expect(_danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True)).to_be_visible()
        expect(_danger(page)).to_contain_text("Retire is offered once this Pi feeds no Frame.")


def test_unbind_all_lists_each_frame_and_its_live_runs(page, registry):
    player_id = _two_bound(registry, live_run_on="left")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        dialog = _open_unbind_all(page, registry, player_id)
        expect(dialog.get_by_role("button", name="Disconnect 2 Frames", exact=True)).to_be_visible()
        frames = dialog.get_by_role("list", name="Frames to disconnect").get_by_role("listitem")
        expect(frames).to_have_text([
            f"{frame_name(registry, 'left')} on HDMI 1 · Scenes on it now: lobby-loop",
            f"{frame_name(registry, 'right')} on HDMI 2",
        ])


def test_unbind_all_reports_each_frame_and_never_resends_a_conflict(page, registry):
    player_id = _two_bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        connect(page, origin)
        sent = _binding_requests(page)
        dialog = _open_unbind_all(page, registry, player_id)  # captures left@1, right@1
        # `right` changes under the open dialog (generation 3), and a poll delivers it.
        registry.unbind("right", expected_generation=1, by="console")
        registry.bind("right", node_of(registry, player_id), "HDMI-A-2", expected_generation=2, by="console")
        _poll_under_dialog(page)

        dialog.get_by_role("button", name="Disconnect 2 Frames", exact=True).click()
        expect(dialog.get_by_role("status")).to_have_text("1 of 2 disconnected")
        expect(dialog).to_have_accessible_name(
            f"Disconnected 1 of 2 Frames from {player_name(registry, player_id)}")
        left, right = frame_name(registry, "left"), frame_name(registry, "right")
        expect(dialog.get_by_role("list", name="Result for each Frame").get_by_role("listitem")
               ).to_have_text([f"{left}: disconnected", f"{right}: changed since you opened this"])
        page.wait_for_timeout(300)
        assert len(sent) == 2
        # Only Close is left; at Close focus lands on the Danger zone's Disconnect every Frame
        # (the Pi still feeds `right`, so Retire is not offered yet).
        expect(dialog.get_by_role("button", name="Disconnect 2 Frames", exact=True)).to_have_count(0)
        dialog.get_by_role("button", name="Close", exact=True).click()
        expect(dialog).to_have_count(0)
        expect(_danger(page).get_by_role("button", name="Disconnect every Frame…", exact=True)).to_be_focused()
        frames = {frame.id: frame for frame in registry.inventory().frames}
        assert frames["left"].device_id is None and frames["right"].device_id == node_of(registry, player_id)


def test_unbind_all_stops_at_an_unknown_outcome(page, registry):
    player_id = _two_bound(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        dialog = _open_unbind_all(page, registry, player_id)
        page.route("**/v1/operator/frames/*/binding", lambda route: route.abort()
                   if route.request.method == "DELETE" else route.continue_())
        dialog.get_by_role("button", name="Disconnect 2 Frames", exact=True).click()
        expect(dialog.get_by_role("status")).to_have_text("0 of 2 disconnected")
        left, right = frame_name(registry, "left"), frame_name(registry, "right")
        expect(dialog.get_by_role("list", name="Result for each Frame").get_by_role("listitem")
               ).to_have_text([f"{left}: outcome unknown", f"{right}: not attempted"])


def test_a_dialog_survives_a_poll_that_changes_its_players_standing(page, registry):
    identity, _, _ = enroll(registry, count=1)
    player_id = identity["player_id"]
    name = player_name(registry, player_id)
    handle = name[-6:]  # a Pi's name ends with its handle (players.js `piHandle`)
    _placed_frame(registry, "lobby-left")
    with operator_server(registry.db, registry.clock) as origin:
        pause_page_clock(page, registry.clock.utc())
        connect(page, origin)
        player = open_pi(page, name)
        _retire_opener(player).click()
        dialog = _retire_dialog(page, name)
        dialog.get_by_label(f"Type {handle} to confirm", exact=True).fill(handle)

        # Another operator connects a Frame to the Pi; the poll makes it feed one.
        registry.bind("lobby-left", node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
        _poll_under_dialog(page)
        expect(page.get_by_text(re.compile("Standing: Feeds 1 Frame")).first).to_be_attached()

        # The dialog is still open with what was typed; Central refuses the retire.
        expect(dialog).to_be_visible()
        dialog.get_by_role("button", name=f"Retire {name}", exact=True).click()
        expect(dialog.get_by_role("status")).to_contain_text(
            "This Pi still feeds a Frame. Disconnect every Frame first.")
        assert registry.inventory().players[0].retired_at is None


def test_the_hardware_list_says_when_there_are_no_pis(page, registry):
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        expect(hardware_list(page)).to_contain_text(
            "No Pis yet. Power on one Pi on this network; it appears here.")
        expect(hardware_list(page).get_by_role("table")).to_have_count(0)


def test_the_fleet_pages_never_scroll_sideways_at_390_px(page, registry):
    long_id = "reception-" + "north-wall-left-of-the-main-entrance-" * 2 + "panel"
    identity, _, _ = enroll(registry, count=2)
    _two_bound(registry)
    registry.create_frame(frame_create(long_id, x_mm=100, y_mm=900), by="console")
    page.set_viewport_size({"width": 390, "height": 844})
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "hardware")
        expect(hardware_list(page).get_by_role("table").first).to_be_visible()
        assert_fits_width(page, "Hardware list")
        player = open_pi(page, player_name(registry, identity["player_id"]))
        assert_fits_width(page, "Pi page")
        for details in player.get_by_role("button", name="Details", exact=True).all():
            details.click()
        assert_fits_width(page, "Pi page with every Details open")
