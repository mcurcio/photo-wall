"""The Frame page's Power tab: the power method and its two switches, and Test off and on (roadmap
1b, slice K2; design-language §8 row B6; console design §5 Power; owner q1, 2026-10-10: "Test: turn
off" lasts 5 minutes, or less if Turn on is pressed).

Every write goes through the operator API the tab calls; the document change that carries a test is
recorded by the worker's own document source (`test_display_power_requests._projected`), and every
Output report travels the link store's commit and its judge (`_answer`), so the tab's words come from
Central's real status, never from the console alone.

Mutation probes: show the result before the report names the change -> the waiting case fails; make
Turn on post a test again -> the first case fails (a row is left); drop
the power tab from routes.js `TABS` -> tests/test_console_routes_r4.py's pin (and the first case here)
fails.
"""

import os
import re
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from console_tasks import connect, current_hash, open_frame
from operator_harness import operator_server
from playwright.sync_api import expect
from power_page import power_line
from support.console_words import POWER
from support.console_words import power as words
from test_display_identity import NO_SERIAL, _frame, enroll_pi
from test_display_identity import _report as _recorded
from test_display_power_requests import SERIAL, _answer, _bound_frame, _projected, _rows
from test_node_fleet_hosts import on_line

from contracts.node_output import (
    InForce,
    InForceKind,
    OutputReport,
    Power,
    PowerMethod,
    PowerResult,
    encode_output_report,
)
from contracts.node_switch import (
    POWER_SWITCH_KEY,
    AnsweredAsk,
    PowerAsk,
    PowerSwitches,
    SwitchedPort,
    SwitchSaid,
    encode_power_switches,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

WAITING = "Waiting for the Frame"


def _off_thread(call, *args, **kwargs):
    """A recording helper off Playwright's thread, whose event loop is running."""
    with ThreadPoolExecutor(1) as pool:
        return pool.submit(call, *args, **kwargs).result()


def _change(registry) -> int:
    """The worker's source projects (and records) HDMI-A-1's document now; its change."""
    return _off_thread(_projected, registry).change


def _reported(registry, for_change: int, result: PowerResult, in_force: InForce | None) -> None:
    _off_thread(_answer, registry, for_change, result, in_force)


def _seen_frame(registry) -> str:
    """A bound Frame whose Node reported a no-serial display and answered the standing document."""
    frame, _ = _bound_frame(registry)
    _off_thread(_recorded, registry, SERIAL, "HDMI-A-1", NO_SERIAL)
    _reported(registry, _change(registry), PowerResult.CONFIRMED, InForce(InForceKind.TIMETABLE, Power.ON, None, None, None))
    return frame


def _power(page):
    return page.get_by_role("region", name="Power", exact=True)


def _tests(page) -> list:
    """Every Test: turn off (POST) and Turn on (DELETE) the page sends, by method."""
    sent = []
    page.on("request", lambda request: sent.append(request.method)
            if request.url.endswith("/power-tests") and request.method in ("POST", "DELETE") else None)
    return sent


def test_test_off_waits_for_the_pi_then_reads_confirmed_off_and_turn_on_ends_it(page, registry):
    frame = _seen_frame(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        sent = _tests(page)
        power = _power(open_frame(page, frame, "power"))
        assert current_hash(page).endswith(f"/frames/{frame}/power")
        turn_on = power.get_by_role("button", name="Turn on", exact=True)
        expect(turn_on).to_be_disabled()                # no test: nothing to end

        power.get_by_role("button", name="Test: turn off", exact=True).click()
        status = power.get_by_role("status")
        expect(status).to_have_text(WAITING)
        assert sent == ["POST"]

        test_id = _rows(registry, "SELECT id FROM power_requests")[0]["id"]
        carrying = _change(registry)                    # the document that carries the test
        page.wait_for_timeout(2500)                     # a poll later: the Pi still names the older change
        expect(status).to_have_text(WAITING)
        expect(power).not_to_contain_text("Display confirmed")

        _reported(registry, carrying, PowerResult.CONFIRMED, InForce(InForceKind.TEST, Power.OFF, str(test_id), 299, None))
        expect(status).to_have_text("Display confirmed off")
        assert sent == ["POST"]                         # posted once

        # Owner q1, 2026-10-10: Turn on ends the test and the request underneath takes over.
        turn_on.click()
        expect(status).to_have_text(WAITING)
        assert _rows(registry, "SELECT id FROM power_requests") == []
        _reported(registry, _change(registry), PowerResult.CONFIRMED, InForce(InForceKind.TIMETABLE, Power.ON, None, None, None))
        expect(status).to_have_text("Display confirmed on")
        # The tab's one power line (Why's): the request underneath is in force.
        line = power_line("On")
        expect(power.locator("p", has_text=line)).to_have_text(re.compile("^" + re.escape(line) + r"\b"))
        expect(turn_on).to_be_disabled()
        assert sent == ["POST", "DELETE"]


def test_an_unanswered_test_reads_display_did_not_answer(page, registry):
    frame = _seen_frame(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        power = _power(open_frame(page, frame, "power"))
        power.get_by_role("button", name="Test: turn off", exact=True).click()
        expect(power.get_by_role("status")).to_have_text(WAITING)
        test_id = _rows(registry, "SELECT id FROM power_requests")[0]["id"]
        _reported(registry, _change(registry), PowerResult.DID_NOT_ANSWER, InForce(InForceKind.TEST, Power.OFF, str(test_id), 299, None))
        expect(power.get_by_role("status")).to_have_text(POWER["didNotAnswer"])


def test_a_method_change_saves_by_itself(page, registry):
    frame = _seen_frame(registry)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        power = _power(open_frame(page, frame, "power"))
        method = power.get_by_role("combobox", name="Power method", exact=True)
        expect(method).to_have_value("best-detected")
        with page.expect_request(lambda request: "/power-settings" in request.url
                                 and request.method == "PUT") as captured:
            method.select_option("ddc-ci")
        assert captured.value.post_data_json == {
            "power_method": "ddc-ci", "switch_input_on_power_on": True, "never_off_on_other_input": True,
            "power_switch": None}
        expect(power.locator('[data-setting="Power method"]')).to_contain_text("Saved")
        assert _off_thread(_projected, registry).method is PowerMethod.DDC_CI

        open_frame(page, frame, "overview")
        power = _power(open_frame(page, frame, "power"))
        expect(power.get_by_role("combobox", name="Power method", exact=True)).to_have_value("ddc-ci")


def _says_of_its_switch(registry, seq: int, ports: tuple[SwitchedPort, ...] = ()) -> None:
    """The Node's `power-switch`: what Home Assistant last told it of its switches (decision 0065)."""
    _off_thread(on_line, registry, SERIAL, POWER_SWITCH_KEY, encode_power_switches(PowerSwitches(ports=ports)), seq,
                line="display")


def test_a_home_assistant_switch_is_chosen_and_its_word_is_never_said_as_the_displays(page, registry):
    """Decision 0065. Mutation probe: word an external controller's answer as a display's own -> the last part fails."""
    frame = _seen_frame(registry)
    heard = [{"kind": "light", "entity": entity, "name": name, "reports": None, "heard_at": 1_791_000_000}
             for entity, name in (("light.lamp", "Lamp"), ("switch.hall_tv", "Hall TV"))]
    page.route("**/v1/operator/integrations/home-assistant", lambda route: route.fulfill(json={
        "galleria": {"version": None, "kinds": [], "heard_at": None, "central_version": "1.0.0", "update": False},
        "heard_at": 1_791_000_000, "entities": heard, "refused": []}))
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        power = _power(open_frame(page, frame, "power"))
        method = power.get_by_role("combobox", name="Power method", exact=True)
        expect(method).to_be_visible()
        expect(method.locator("option", has_text=POWER["externalController"])).to_have_count(0)   # the Node has none

        _says_of_its_switch(registry, 1)
        open_frame(page, frame, "overview")
        power = _power(open_frame(page, frame, "power"))
        power.get_by_role("combobox", name="Power method", exact=True).select_option("external-controller")
        switch = power.get_by_role("combobox", name=POWER["externalSwitch"], exact=True)
        expect(switch.locator("option:not([disabled])")).to_have_text(["Hall TV (switch.hall_tv)"])
        switch.select_option("switch.hall_tv")
        expect(power.locator(f'[data-setting="{POWER["externalSwitch"]}"]')).to_contain_text("Saved")
        assert _rows(registry, "SELECT power_method, power_switch FROM displays") == [
            {"power_method": "external-controller", "power_switch": "switch.hall_tv"}]

        power.get_by_role("button", name="Test: turn off", exact=True).click()
        expect(power.get_by_role("status")).to_have_text(WAITING)
        test_id = str(_rows(registry, "SELECT id FROM power_requests")[0]["id"])
        _off_thread(_recorded, registry, SERIAL, "HDMI-A-1", NO_SERIAL, data=encode_output_report(OutputReport(
            "HDMI-A-1", True, NO_SERIAL, (), (PowerMethod.SIGNAL_OFF,), PowerMethod.EXTERNAL, _change(registry),
            PowerResult.CONFIRMED, InForce(InForceKind.TEST, Power.OFF, test_id, 299, None), None)))
        ask = PowerAsk(id=uuid.uuid4(), wanted=Power.OFF)
        _says_of_its_switch(registry, 2, (SwitchedPort(output_id="HDMI-A-1", ask=ask, said=SwitchSaid(
            output_id="HDMI-A-1", reads=Power.OFF, answered=AnsweredAsk(ask=ask.id, followed=True), waiting=None)),))
        expect(power.get_by_role("status")).to_have_text(words("externalConfirmed", power="off"))
        expect(power).not_to_contain_text("Display confirmed")
        expect(power).to_contain_text(POWER["externalReads"])


def test_an_unbound_frame_asks_which_pi_and_hdmi_port_feeds_it(page, registry):
    enroll_pi(registry, SERIAL)
    frame = _frame(registry, "hallway")
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "wall")
        power = _power(open_frame(page, frame, "power"))
        expect(power).to_contain_text("Choose which Node and HDMI port feeds this Frame")
        expect(power.get_by_role("button", name="Test: turn off", exact=True)).to_have_count(0)
        power.get_by_role("link", name="Choose on the Hardware tab", exact=True).click()
        assert current_hash(page).endswith(f"/frames/{frame}/hardware")
