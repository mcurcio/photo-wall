"""A Pi's host readings on Home and on its Frame's page, against a stubbed fleet host read (G12): the
host-silence card among Home's problems with its link to the Node's page (decision 0036 folded Needs
attention into Home), no card for a spare, no incident without a served threshold, the served limit, and
the Overview's host chip. On Home a Pi's host fault follows Central's Frame problems and is not said when
one of them names that Pi. Hardware and a Node's page judge no reading (decision 0038): theirs are
tests/browser/test_hardware_browser.py and test_node_page_browser.py.

The rest of the app is real (production app on the loopback harness, node control on); only
`GET /v1/operator/node/hosts` is fulfilled by the test, so its `read_at` and receipts are
exact. Central's own G12 is proven in tests/test_node_fleet_hosts.py.
"""

import json
import os
import re

import pytest
from console_tasks import (
    connect,
    go,
    home_problems,
    open_frame,
    player_name,
)
from operator_harness import operator_server, report_presenting, report_readiness
from playwright.sync_api import expect
from support.devices import node_of
from support.frames import frame_create
from support.position import save_position
from test_registry import enroll

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

HOSTS = "**/v1/operator/node/hosts"
FRAME = "lobby-left"
THRESHOLDS = {"host_silent_after_seconds": 60,
              "metrics": [{"name": "soc_temperature", "unit": "celsius", "notice_at": 75, "alarm_at": 80}]}


def _players(registry, *, bound=True):
    """A bound Player on Frame lobby-left (when `bound`) and an Unbound one; their device ids
    and names."""
    bound_identity, _, bound_request = enroll(registry, count=1)
    spare_identity, _, spare_request = enroll(registry, count=1)
    registry.create_frame(frame_create(FRAME, x_mm=100, y_mm=100), by="console")
    if bound:
        registry.bind(FRAME, node_of(registry, bound_identity["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
    return ((bound_request.device_id, player_name(registry, bound_identity["player_id"])),
            (spare_request.device_id, player_name(registry, spare_identity["player_id"])))


def _row(device_id, received_at, temperature, *, off_hub=None):
    # A host whose receipt is old (before 990) is off Central's reachable hub unless the case says
    # otherwise: with an old receipt, silence (decision 0034). Else no link is served.
    off_hub = received_at < 990 if off_hub is None else off_hub
    link = {"linked": False, "changed_at": 800.0, "hub": "reachable"} if off_hub else None
    return {"device_id": device_id, "bus_link": link,
            "host": {"received_at": received_at, "fault_code": None,
                     "metrics": [{"name": "soc_temperature", "value": temperature,
                                  "unit": "celsius", "source": "host_sampler"}]}}


# A Node that is reached and well, as Central serves its layers; its ports are not what these tests read.
_WELL = {"node": {"reach": "online", "last_heard": None, "since": None, "boot": "boot", "version": "v1", "kind": None,
                  "start": None, "wrong": []},
         "player": {"state": "running", "since": None, "notes": [], "version": "1", "why_stopped": None}, "ports": []}


def _served(document):
    """`document` with what the read says of Central and of each Node's layers: nothing wrong."""
    return {"central": {"state": "working", "faults": [], "jobs": []}, "needs_you": {"count": 0, "severity": None},
            **document, "devices": [{"serial": None, "name": f"Node {row['device_id']}", "layers": _WELL, "needs_you": [],
                                     **row} for row in document["devices"]]}


def _stub(page, document):
    """Fulfil the shell's fleet host read with `document` (a dict, re-read on every poll)."""
    page.route(HOSTS, lambda route: route.fulfill(status=200, content_type="application/json",
                                                  body=json.dumps(_served(document))))


def _home(page):
    return page.get_by_role("main")


STOPPED = "It has stopped reporting its own health."
# The words Home never says outside Details (decision 0036, Copy; design language §7).
INTERNAL = re.compile(r"\b(Player|Host Management)\b")


def _incidents(page):
    """Home's cards for a Pi's own host faults (hostHealth.js `hostIncidents`, worded for Home by
    domain/home-reports.ts): "Pi <handle>: Pi fault." then what it reports and the Frames it feeds,
    listed among Home's problems after Central's own. The fleet page's own line is under Details."""
    return home_problems(page).get_by_role("group").filter(has_text=re.compile(r"Pi \S+: (Pi fault|No Pi report)\."))


def test_a_silent_bound_player_raises_one_row_with_both_links_and_an_unbound_one_none(page, registry):
    (bound, bound_name), (spare, spare_name) = _players(registry)
    document = {"read_at": 1000.0, "thresholds": THRESHOLDS,
                "devices": [_row(bound, 880.0, 95), _row(spare, 880.0, 95)]}
    _stub(page, document)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        rows = _incidents(page).filter(has_text=STOPPED)
        expect(rows).to_have_count(1)
        # In Home's words: the box is "Pi …" and the Frame its name; nothing internal on the page.
        expect(rows.get_by_role("paragraph")).to_have_text(re.compile(rf"^{re.escape(STOPPED)} It feeds Frame \d+\.$"))
        assert not INTERNAL.search(_home(page).inner_text())
        # The fleet page's own line is the evidence, under Details.
        rows.get_by_role("button", name="Details", exact=True).click()
        expect(rows).to_contain_text(
            f"{bound_name} (Frame {FRAME}) — Host Management silent · last reported 2 min ago")
        rows.get_by_role("button", name="Details", exact=True).click()
        # Its one fix: the Pi's own page.
        expect(rows.get_by_role("link")).to_have_text(["Open the Pi"])
        expect(rows.get_by_role("link", name="Open the Pi", exact=True)).to_have_attribute(
            "href", f"#/hardware/{bound}")
        expect(_home(page)).not_to_contain_text(spare_name)


def test_no_served_threshold_raises_nothing(page, registry):
    (bound, _), _ = _players(registry)
    _stub(page, {"read_at": 1000.0, "thresholds": {"host_silent_after_seconds": 60, "metrics": []},
                 "devices": [_row(bound, 996.0, 95)]})
    with operator_server(registry.db, registry.clock) as origin:
        with page.expect_response(HOSTS):
            connect(page, origin, "home")
        expect(_home(page)).not_to_contain_text("Host Management")
        expect(_incidents(page)).to_have_count(0)


def test_the_served_limit_composes_and_moves_the_silence_judgement(page, registry):
    (bound, _), _ = _players(registry)
    document = {"read_at": 1000.0, "thresholds": {**THRESHOLDS, "host_silent_after_seconds": 150},
                "devices": [_row(bound, 880.0, 50)]}
    _stub(page, document)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        # 120 s against a served 150 s: reporting, no card.
        expect(_home(page)).not_to_contain_text(STOPPED)
        document["thresholds"] = {**THRESHOLDS, "host_silent_after_seconds": 90}
        page.reload()
        go(page, "hardware")
        go(page, "home")
        expect(_incidents(page).filter(has_text=STOPPED)).to_have_count(1)


# N1 (console DDD §62-§63): the firmware flags.
_FLAGS = ("under_voltage", "frequency_capped", "throttled", "soft_temperature_limit")
N1_THRESHOLDS = {"host_silent_after_seconds": 60, "metrics": [
    *THRESHOLDS["metrics"],
    *({"name": f"{flag}_now", "unit": "boolean", "notice_at": None, "alarm_at": 1} for flag in _FLAGS),
    *({"name": f"{flag}_occurred", "unit": "boolean", "notice_at": 1, "alarm_at": None} for flag in _FLAGS)]}


def _n1_row(device_id, bits):
    row = _row(device_id, 996.0, 50)
    row["host"]["metrics"] += [
        {"name": f"{flag}_{when}", "value": (bits >> (index + shift)) & 1, "unit": "boolean", "source": "firmware"}
        for when, shift in (("now", 0), ("occurred", 16)) for index, flag in enumerate(_FLAGS)]
    return row


# A1 (console DDD §61-§62): Home lists a Pi's host fault too, after Central's problems; the Status chip.


def _frames_with_players(registry, frame_ids, device_ids=None, *, positioned=False):
    """One Frame per id, each bound to its own newly enrolled Player: (player id, device id,
    name) each. `device_ids` fixes the boxes' ids (else random, so name order is random).
    `positioned`: each Frame's Position is saved, so it is past setup and has a status."""
    boxes = []
    for index, frame_id in enumerate(frame_ids):
        identity, _, request = enroll(registry, count=1, device_id=device_ids[index] if device_ids else None)
        registry.create_frame(frame_create(frame_id, x_mm=100 + 400 * index, y_mm=100), by="console")
        registry.bind(frame_id, node_of(registry, identity["player_id"]), "HDMI-A-1", expected_generation=0, by="console")
        if positioned:
            save_position(registry, frame_id)
        boxes.append((identity["player_id"], request.device_id, player_name(registry, identity["player_id"])))
    return boxes


def test_home_lists_frame_problems_first_then_a_pis_host_fault(page, registry):
    (host_player, host_device, host_name), _, _ = _frames_with_players(
        registry, ["host-sick", "quiet-a", "quiet-b"], positioned=True)
    # The two other Players are never heard: Central can't tell about their Frames after four
    # minutes. host-sick's Pi is heard and presents, so its host's silence is its only fault.
    registry.clock.advance(240)
    report_presenting(registry, host_player)
    _stub(page, {"read_at": 1000.0, "thresholds": THRESHOLDS, "devices": [_row(host_device, 880.0, 50)]})
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        cards = home_problems(page).get_by_role("group")
        expect(cards).to_have_count(3)
        # Central's Frame problems first, then the Pi's; no host item on any Frame card.
        expect(cards.last).to_contain_text(re.compile(r"Pi \S+: Pi fault\."))
        expect(cards.last.get_by_role("paragraph")).to_have_text(re.compile(rf"^{re.escape(STOPPED)} It feeds Frame \d+\.$"))
        for index in range(2):
            expect(cards.nth(index)).to_contain_text("Can't tell since")
            expect(cards.nth(index)).not_to_contain_text("its own health")
        # One page, one name for the box: no card says "Player" or names the host's service.
        assert host_name.startswith("Pi ") and not INTERNAL.search(_home(page).inner_text())
        expect(cards.last.get_by_role("link", name="Open the Pi", exact=True)).to_have_attribute(
            "href", f"#/hardware/{host_device}")


def test_a_pi_one_of_centrals_problems_names_is_not_said_twice(page, registry):
    """A Pi Central can't hear is already a problem naming the Pi: its host's silence, read by the
    console beside it, raises no second card. A Pi that presents and runs hot is its own card."""
    boxes = _frames_with_players(registry, ["a-quiet", "b-quiet", "c-hot"], positioned=True)
    registry.clock.advance(240)
    report_presenting(registry, boxes[2][0])
    _stub(page, {"read_at": 1000.0, "thresholds": THRESHOLDS, "devices": [
        _row(boxes[0][1], 880.0, 50), _row(boxes[2][1], 999.0, 82)]})
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        expect(home_problems(page).get_by_role("group")).to_have_count(3)
        expect(_incidents(page)).to_have_count(1)
        expect(_incidents(page).get_by_role("paragraph")).to_have_text(re.compile(r"^It reports: 82 °C · hot\. It feeds Frame \d+\.$"))
        expect(_home(page)).not_to_contain_text(STOPPED)


def test_a_pis_host_fault_alone_is_an_alarm_card(page, registry):
    ((player_id, device, name),) = _frames_with_players(registry, [FRAME], positioned=True)
    report_presenting(registry, player_id)  # the Frame presents: no Frame problem
    _stub(page, {"read_at": 1000.0, "thresholds": N1_THRESHOLDS, "devices": [_n1_row(device, 0x4)]})
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        expect(_incidents(page)).to_have_count(1)
        expect(_incidents(page).locator("[data-severity]")).to_have_attribute("data-severity", "alarm")
        expect(_incidents(page).get_by_role("paragraph")).to_have_text(re.compile(r"^It reports: throttled now\. It feeds Frame \d+\.$"))
        assert name.startswith("Pi ") and not INTERNAL.search(_home(page).inner_text())


def test_a_failing_host_read_claims_no_health_and_no_host_fault(page, registry):
    ((player_id, _, _),) = _frames_with_players(registry, [FRAME])
    report_readiness(registry, player_id)
    page.route(HOSTS, lambda route: route.fulfill(status=500, content_type="application/json",
                                                  body=json.dumps({"detail": "boom"})))
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin, "home")
        expect(_home(page).get_by_role("heading", level=1, name="Home", exact=True)).to_be_visible()
        expect(_home(page)).not_to_contain_text("Host Management")
        expect(_incidents(page)).to_have_count(0)
        # The Overview's host chip does not judge a box it could not read: in plain words on
        # the page, in the classifier's words under Details.
        inspector = open_frame(page, FRAME, "overview")
        now = inspector.get_by_role("region", name="Now", exact=True)
        expect(now.get_by_role("link", name="Can't tell how its Pi is", exact=True)).to_have_attribute(
            "data-severity", "unknown")
        now.get_by_role("button", name="Details", exact=True).click()
        expect(inspector.get_by_role("link", name=re.compile(r"· host health not read$"))).to_have_attribute(
            "data-severity", "unknown")


def test_the_overview_chip_names_the_worst_item_and_links_to_the_pis_hardware_page(page, registry):
    ((player_id, device, name),) = _frames_with_players(registry, [FRAME])
    report_readiness(registry, player_id)
    document = {"read_at": 1000.0, "thresholds": N1_THRESHOLDS, "devices": [_n1_row(device, 0x4)]}
    _stub(page, document)
    with operator_server(registry.db, registry.clock) as origin:
        connect(page, origin)
        inspector = open_frame(page, FRAME, "overview")
        now = inspector.get_by_role("region", name="Now", exact=True)
        # On the page, the Pi's health in plain words, leading to its Hardware page.
        plain = now.get_by_role("link", name="Its Pi has a problem", exact=True)
        expect(plain).to_have_attribute("href", f"#/hardware/{device}")
        expect(now).to_contain_text("Photo Wall is sending nothing to this Frame now")
        # Under Details, the classifier's chip and the Frame's planned fact (console DDD §34, S1).
        now.get_by_role("button", name="Details", exact=True).click()
        chip = inspector.get_by_role("link", name=f"{name} · throttled now", exact=True)
        expect(chip).to_have_attribute("href", f"#/hardware/{device}")
        expect(now).to_contain_text(
            "On top: nothing · no Run puts a layer on this Frame now (Central's Runs; the Panel "
            "is not observed)")
        document["devices"] = [_row(device, 880.0, 50)]
        page.reload()
        now.get_by_role("button", name="Details", exact=True).click()
        expect(inspector.get_by_role("link", name=f"{name} · Host Management silent 2 min", exact=True)
               ).to_be_visible()
        document["devices"] = [_row(device, 997.0, 50)]
        page.reload()
        now.get_by_role("button", name="Details", exact=True).click()
        chip = inspector.get_by_role("link", name=f"{name} · Host Management last reported 3 s ago", exact=True)
        expect(chip).to_be_visible()
        chip.click()
        expect(page.get_by_role("heading", level=1, name=f"Node {device}", exact=True)).to_be_visible()
