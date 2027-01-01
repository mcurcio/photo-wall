"""Fleet › Releases › Update the wall (console DDD Part E §25a, beads NU1 and B8) in the
production app.

Central is real for the Registry's Nodes, Frames and bindings, for each Frame's status (Home's document, a
Frame showing through `report_presenting`), and for the deployment Central ingests from the release
catalog (filled the way the media worker fills it). `Fleet` stands in for the Nodes themselves and serves
the contract's shapes: Central's Releases read with a version per Node (Q2 A 2026-10-16), the target's
download readiness set by the test (`Fleet.readiness`), each Node's newest reboot (its device read) and
what each Node states (its layers on the fleet host read, decision 0038: its version, its start, its
Player's word). So a Node can come back step by step between two reads, deterministically; `words` says
another status word for a Frame than Central's own. The send rules themselves are Central's elsewhere
(tests/browser/test_node_page_browser.py runs Reboot against Central's real owner); here the evidence is
the journey's ORDER: how many requests it sends, and when.

Every assertion is behavioural (role, text, request count). Mutation probe: Update the wall that
calls `installOnPlayer` per Node -> the main case's "no POST install" fails.
"""

import json
import os
import re

import pytest
from console_tasks import connect, node_name, visit
from operator_harness import (
    assert_fits_width,
    operator_server,
    reload_after,
    report_presenting,
    run_page_clock,
)
from playwright.sync_api import expect
from support.devices import node_of
from support.frames import frame_create
from support.position import save_position
from test_registry import enroll
from test_releases_browser import _catalog

pytestmark = pytest.mark.skipif(
    os.environ.get("PHOTO_WALL_BROWSER_TESTS") != "1",
    reason="set PHOTO_WALL_BROWSER_TESTS=1 and install Playwright Chromium",
)

OLD_APP = "11" * 32
JOURNEY = "#/releases/update/v9.0.0"
PUT_TITLE = "Put release v9.0.0 on the wall?"
REBOOT = "Put it on the wall and reboot"
NO_REBOOT = "No Node is rebooted; each gets it at its next start."
WALL_SCOPE = ("Every Node Central knows starts this release from its next start on. A Node that enrols later starts "
              "the newest ready release until it is given one.")
KEEP_WORDS = f"These are the Nodes this console knows. {WALL_SCOPE}"
OLD = "v8.0.0"


def _serial(device):
    """The serial its Node booted with, so its name ends as a real one's does."""
    return f"10000000{device[-8:]}"


# Each Node made by `_add_node`, by the Frame it feeds (central/fleet/node_names.py).
NAMES = {}


def _name(device):
    return NAMES[device]


def _reboot(request_id, reason, state, *times):
    """A `NodeRebootView` with the steps `times` reached."""
    steps = ("asked", "accepted", "online_again")
    return {"request_id": request_id, "by": "console", "reason": reason, "version": None, "state": state, "failure": None,
            "steps": [{"step": step, "at": dict(zip(steps, times, strict=False)).get(step)} for step in steps]}


class Fleet:
    """What a few Nodes state and how their reboots stand, served from memory.

    `stated` is each Node's version, start (`boot`) and Player's word as its layers say them; `restart` is
    the Node back on a new start, all at once, and `starts_again` only Central saying its reboot is done."""

    def __init__(self, page, devices):
        self.page, self.target_app = page, None
        self.readiness = {"readiness": "ready", "readiness_reason": None, "missing_bytes": 0}
        # Central's Releases read, a version per Node: every Node on OLD. Each release's base
        # carries its own tag (scripts/node_release_artifacts.py), so a base names its release. `walls`: each Update the wall PUT's version;
        # `installs`: each Install POST (Update the wall sends none).
        self.base, self.old_base = "v9.0.0", OLD
        self.players = {device: {"version": OLD, "previous": None} for device in devices}
        self.walls, self.installs, self.wall_answer = [], [], None
        self.deployments = {}  # version -> the deployment Central's real Releases read says it became
        self.boxes = {device: {"reboot": None} for device in devices}
        self.stated = {device: self.on(OLD, "start-1") for device in devices}
        self.words = {}        # Frame -> a status word in place of Central's own
        self.reboots = []
        page.route(re.compile(r".*/v1/operator/node/devices/[^/]+(/[a-z-]+)?$"), self._device)
        page.route("**/v1/operator/node/hosts", self._hosts)
        page.route("**/v1/operator/home", self._home)
        page.route("**/v1/operator/releases", self._view)
        page.route("**/v1/operator/releases/wall", self._wall)
        page.route("**/v1/operator/players/*/install", self._install)

    @staticmethod
    def on(version, boot, player="running"):
        return {"version": version, "boot": boot, "player": player}

    def _hosts(self, route):
        """Every Node's layers as it states them (central/fleet/node_layers.py `NodeLayersView`)."""
        self._json(route, {"read_at": 1_759_363_300, "central": {"state": "working", "faults": [], "jobs": []},
                           "needs_you": {"count": 0, "severity": None}, "devices": [
            {"device_id": device, "serial": _serial(device), "name": _name(device), "needs_you": [], "host": None, "facts": None,
             "layers": {"node": {"reach": "online", "version": on["version"], "boot": on["boot"], "kind": None, "start": None,
                                 "wrong": [], "since": None, "last_heard": None},
                        "player": {"state": on["player"], "why_stopped": None, "notes": [], "version": None, "since": None},
                        "ports": []}}
            for device, on in self.stated.items()]})

    def _home(self, route):
        """Central's own document, but for the words the test gives (`words`)."""
        if not self.words:
            return route.continue_()
        headers = {name: value for name, value in route.request.headers.items() if name != "if-none-match"}
        response = route.fetch(headers=headers)
        if not response.ok:  # before sign-in
            return route.fulfill(response=response)
        body = response.json()
        for wall in body["walls"]:
            for place in wall["frames"]:
                if place["frame_id"] in self.words:
                    place["status"].update(word=self.words[place["frame_id"]], problem=None, progress=None)
        self._json(route, body)

    def view(self):
        """Central's ReleasesView: the target, the release every Node started before, each Node's version."""
        release = lambda version, base, app, extra: {  # noqa: E731
            "version": version, "stable": True, "problem": None, "deployment_id": self.deployments.get(version),
            "base_tag": base, "app_environment_sha256": app,
            "in_window": True, "discovered_at": 1_759_363_000, "readiness": "ready", "readiness_reason": None,
            "missing_bytes": 0, **extra}
        return {"read_at": 1_759_363_300, "default": "v9.0.0",
                "releases": [release("v9.0.0", self.base, self.target_app, self.readiness),
                             release(OLD, self.old_base, OLD_APP, {})],
                "players": [{"serial": _serial(device), "device_id": device, "name": _name(device), "version": entry["version"],
                             "chosen": True, "previous": entry["previous"], "install": None, "running": None,
                             "went_back": None}
                            for device, entry in self.players.items()]}

    def put_all(self, version):
        """Every Node's version becomes `version` (Update the wall, here or on another page)."""
        for entry in self.players.values():
            if entry["version"] != version:
                entry["previous"], entry["version"] = entry["version"], version

    def _view(self, route):
        """Central's real Releases read names the deployment each release became; the Nodes' versions and the target's readiness are this test's."""
        real = route.fetch().json()
        self.deployments.update({row["version"]: row["deployment_id"] for row in real["releases"]})
        self._json(route, self.view())

    def _wall(self, route):
        version = route.request.post_data_json["version"]
        self.walls.append(version)
        if self.wall_answer is not None and self.wall_answer[0] != 502:
            return self._json(route, {"error": self.wall_answer[1]}, self.wall_answer[0])
        self.put_all(version)
        if self.wall_answer is not None:  # recorded, but the answer never reaches the page
            return route.fulfill(status=502, body="bad gateway")
        self._json(route, self.view())

    def _install(self, route):
        self.installs.append(route.request.url)
        self._json(route, {"error": "unknown_player"}, 404)

    @staticmethod
    def _json(route, body, status=200):
        route.fulfill(status=status, content_type="application/json", body=json.dumps(body))

    def _device(self, route):
        request = route.request
        device, _, tail = request.url.split("/node/devices/", 1)[1].partition("/")
        box = self.boxes[device]
        if request.method == "GET" and tail == "":
            return self._json(route, {"device_id": device, "device_generation": 3, "read_at": 1_759_363_300,
                                      "host": {"received_at": 1_759_363_290},
                                      "reboot": box["reboot"], "boot_claims": []})
        body = request.post_data_json
        if tail == "reboots":
            self.reboots.append(device)
            # The Node's newest reboot as Central serves it (central/fleet/pi_reboot.py `NodeRebootView`), asked.
            box["reboot"] = _reboot(body["command_id"], body["reason"], "in_progress", 1_759_363_300)
            return self._json(route, {"duplicate": False})
        raise AssertionError(f"unexpected node request {request.method} {request.url}")

    def add(self, device):
        """A Node that enrolled after the test began, on its first start with the old release; Central gives
        it the wall's version (a Node with none starts the newest ready release)."""
        self.players[device] = {"version": "v9.0.0", "previous": None}
        self.boxes[device] = {"reboot": None}
        self.stated[device] = self.on(OLD, "start-1")

    def starts_again(self, device):
        """Central says this page's reboot is done (its Node states another start), and no more."""
        asked = self.boxes[device]["reboot"]
        self.boxes[device]["reboot"] = _reboot(asked["request_id"], asked["reason"], "done",
                                               1_759_363_300, 1_759_363_301, 1_759_363_380)

    def restart(self, device):
        """The Node is back: on another start, on its version, its Player running."""
        version = self.players[device]["version"]
        self.stated[device] = self.on(self.base if version == "v9.0.0" else self.old_base, f"start-after-{len(self.reboots)}")
        self.starts_again(device)


def _add_node(registry, index):
    """One Node feeding Frame `frame-<index>`, positioned and showing: its device."""
    enrolled, _, _ = enroll(registry, count=1)
    player_id = enrolled["player_id"]
    frame = f"frame-{index}"
    registry.create_frame(frame_create(frame, x_mm=100 + 500 * index, y_mm=100), by="console")
    registry.bind(frame, node_of(registry, player_id), "HDMI-A-1", expected_generation=0, by="console")
    save_position(registry, frame)
    report_presenting(registry, player_id)
    device = node_of(registry, player_id)
    NAMES[device] = node_name(registry, player_id)
    return device


def _wall(registry, nodes=3):
    """`nodes` Nodes, each feeding one showing Frame, in the order the page lists them: {device: its Frame}."""
    fed = {_add_node(registry, index): f"frame-{index}" for index in range(nodes)}
    return dict(sorted(fed.items(), key=lambda entry: _name(entry[0])))


def _writes(page, method, fragment):
    sent = []
    page.on("request", lambda request: sent.append(request)
            if request.method == method and fragment in request.url else None)
    return sent


def _section(page, name):
    return page.get_by_role("region", name=name, exact=True)


def _put(page, label=REBOOT, says=None, double=False):
    """Put v9.0.0 on the wall: the ONE confirmation (every Node's version, and what it costs),
    confirmed with `label` (double-clicked when `double`)."""
    _section(page, "Choose").get_by_role("button", name="Put v9.0.0 on the wall…", exact=True).click()
    dialog = page.get_by_role("dialog", name=PUT_TITLE)
    expect(dialog).to_contain_text(WALL_SCOPE)  # releases.js `WALL_SCOPE`
    for text in says or ():
        expect(dialog).to_contain_text(text)
    button = dialog.get_by_role("button", name=label, exact=True)
    if double:
        button.dblclick()
    else:
        button.click()
    return dialog


def _rolling(page):
    """The Put landed with the gate open: rolling has begun, with no second confirmation."""
    section = _section(page, "Put on the wall")
    expect(section).to_be_visible(timeout=10_000)
    expect(section.get_by_role("status")).to_have_text(
        re.compile(r"^Rebooting one at a time · 0 of \d+ Nodes on this release$"))
    return section


def _settle(page, ms=5000, times=1):
    """Run the paused page clock (the 5 s active-row read) and let the answers land."""
    for _ in range(times):
        page.clock.run_for(ms)
        page.wait_for_timeout(250)


def _start(registry, monkeypatch, nodes=3):
    """The catalog's release (Central's real catalog and ingest) and a wall of `nodes` Nodes."""
    release, _ = _catalog(registry, monkeypatch)
    return release, _wall(registry, nodes)


def _rows(page):
    """The Nodes' rows, in order, while the page rolls or is paused."""
    return _section(page, "Put on the wall").get_by_role("list", name="Nodes to keep it on", exact=True).get_by_role("listitem")


def _journey(page, origin, registry, route=JOURNEY):
    connect(page, origin, "releases", paused_at=registry.clock.utc())
    visit(page, route)
    expect(page.get_by_role("heading", level=2, name="Update the wall with release v9.0.0")).to_be_visible()
    expect(_section(page, "Choose").or_(_section(page, "Put on the wall"))).to_be_visible(timeout=15_000)


def test_put_sends_one_put_then_one_reboot_at_a_time_each_after_the_previous_is_back_and_undo_puts_previous(
        page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        expect(_section(page, "Choose")).to_contain_text(KEEP_WORDS)
        expect(_section(page, "Choose")).to_contain_text("Download: Ready")
        # ONE confirmation names the Nodes, the reboot cost and the readiness; a double click
        # starts one rollout: one PUT, one reboot.
        _put(page, says=["Each Frame a Node feeds is blank while it reboots",
                         "Ready: Central has every file of v9.0.0."], double=True)
        keep = _rolling(page)
        assert fleet.walls == ["v9.0.0"]
        _settle(page)
        assert len(fleet.reboots) == 1
        first = fleet.reboots[0]
        rows = keep.get_by_role("list", name="Nodes to keep it on", exact=True)
        expect(rows.get_by_role("listitem").nth(0)).to_contain_text("Rebooting: Asked")
        _settle(page, times=4)  # 20 s of reads: the first Node is not back, so nothing more is sent
        assert len(fleet.reboots) == 1
        fleet.restart(first)
        _settle(page, times=2)
        expect(rows.get_by_role("listitem").nth(0)).to_contain_text("On v9.0.0 · Player running · its Frames are back")
        assert len(fleet.reboots) == 2 and fleet.reboots[1] != first
        _settle(page, times=3)
        assert len(fleet.reboots) == 2
        fleet.restart(fleet.reboots[1])
        _settle(page, times=2)
        assert len(fleet.reboots) == 3
        fleet.restart(fleet.reboots[2])
        _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 3 of 3 Nodes on this release")
        assert sorted(fleet.reboots) == sorted(wall)
        assert fleet.walls == ["v9.0.0"] and fleet.installs == []  # one PUT for the wall, no Install
        # Undo puts every Node back on the release they all started before, with no reboot.
        _section(page, "Done").get_by_role("button", name=f"Undo: put release {OLD} back…", exact=True).click()
        undo = page.get_by_role("dialog", name=f"Put release {OLD} back on every Node?")
        expect(undo).to_contain_text(NO_REBOOT)
        undo.get_by_role("button", name=f"Put {OLD} back", exact=True).click()
        expect(undo).to_be_hidden()
        assert fleet.walls == ["v9.0.0", OLD] and fleet.installs == []
        assert len(fleet.reboots) == 3


def test_a_reload_mid_rollout_sends_nothing_until_resume_and_rederives_the_rows(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        _put(page)
        _rolling(page)
        _settle(page)
        assert len(fleet.reboots) == 1
        reload_after(page, lambda: fleet.restart(fleet.reboots[0]))  # it comes back while the page is away
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 1 of 3 Nodes on this release", timeout=10_000)
        expect(keep).to_contain_text("Paused means this page sends no more reboots. Every Node already starts v9.0.0")
        rows = keep.get_by_role("list", name="Nodes to keep it on", exact=True).get_by_role("listitem")
        expect(rows).to_have_count(3)
        expect(rows.filter(has_text="On v9.0.0 · Player running")).to_have_count(1)
        expect(rows.filter(has_text="Waiting")).to_have_count(2)
        _settle(page, times=4)
        assert len(fleet.reboots) == 1
        # The reload forgot the frozen rollout: Resume first names the Nodes it will reboot.
        keep.get_by_role("button", name="Resume", exact=True).click()
        _settle(page, times=2)
        assert len(fleet.reboots) == 1
        dialog = page.get_by_role("dialog", name="Reboot these Nodes one at a time?")
        expect(dialog.get_by_role("list", name="Nodes this page reboots", exact=True).get_by_role("listitem")).to_have_count(3)
        dialog.get_by_role("button", name="Reboot one at a time", exact=True).click()
        _settle(page)
        assert len(fleet.reboots) == 2


def test_ten_minutes_without_a_word_pauses_with_zero_further_posts(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        _put(page)
        _rolling(page)
        _settle(page)
        assert len(fleet.reboots) == 1
        page.clock.fast_forward(10 * 60 * 1000)
        _settle(page)
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 0 of 3 Nodes on this release", timeout=10_000)
        expect(keep).to_contain_text("Not back after 10 minutes: it has not started again")
        _settle(page, times=4)
        assert len(fleet.reboots) == 1


def test_put_names_its_plan_and_a_node_skipped_in_choose_receives_no_reboot(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    skipped_device = list(wall)[1]
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        choose = _section(page, "Choose")
        plan = choose.get_by_role("list", name="Nodes this page reboots, in order", exact=True).get_by_role("listitem")
        expect(plan).to_have_count(3)
        plan.filter(has_text=_name(skipped_device)).get_by_role("button", name=re.compile("^Skip ")).click()
        expect(plan.filter(has_text=_name(skipped_device))).to_contain_text("Skipped")
        choose.get_by_role("button", name="Put v9.0.0 on the wall…", exact=True).click()
        dialog = page.get_by_role("dialog", name=PUT_TITLE)
        named = dialog.get_by_role("list", name="Nodes this page reboots", exact=True).get_by_role("listitem")
        expect(named).to_have_count(2)
        expect(named.filter(has_text=_name(skipped_device))).to_have_count(0)
        expect(dialog).to_contain_text("Skipped:")
        dialog.get_by_role("button", name=REBOOT, exact=True).click()
        _rolling(page)
        assert fleet.walls == ["v9.0.0"]
        for _ in range(2):
            _settle(page)
            assert len(fleet.reboots) >= 1
            fleet.restart(fleet.reboots[-1])
            _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 2 of 3 Nodes on this release", timeout=10_000)
        assert len(fleet.reboots) == 2 and skipped_device not in fleet.reboots


def test_a_node_enrolled_after_put_is_not_in_the_update_and_gets_zero_reboots(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        _put(page)
        keep = _rolling(page)
        late_device = _add_node(registry, 3)  # enrolls after the Keep confirmation named three
        fleet.add(late_device)
        run_page_clock(page, 15_000)  # the next fleet host read gives it its name
        rows = keep.get_by_role("list", name="Nodes to keep it on", exact=True).get_by_role("listitem")
        _settle(page, times=2)
        expect(rows).to_have_count(4)
        expect(rows.filter(has_text=_name(late_device))).to_contain_text("Not in this update")
        for _ in range(3):
            _settle(page)
            assert fleet.reboots and late_device not in fleet.reboots
            fleet.restart(fleet.reboots[-1])
            _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 3 of 3 Nodes on this release", timeout=10_000)
        _settle(page, times=3)
        assert len(fleet.reboots) == 3 and late_device not in fleet.reboots


def test_a_node_skipped_before_a_reload_gets_zero_reboots_after_resume(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    skipped_device = list(wall)[0]
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        choose = _section(page, "Choose")
        plan = choose.get_by_role("list", name="Nodes this page reboots, in order", exact=True).get_by_role("listitem")
        plan.filter(has_text=_name(skipped_device)).get_by_role("button", name=re.compile("^Skip ")).click()
        expect(plan.filter(has_text=_name(skipped_device))).to_contain_text("Skipped")
        assert "/skip/" in page.evaluate("window.location.hash")  # an operator choice: in the URL
        _put(page)
        _rolling(page)
        _settle(page)
        assert len(fleet.reboots) == 1 and skipped_device not in fleet.reboots
        reload_after(page, lambda: fleet.restart(fleet.reboots[0]))
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 1 of 3 Nodes on this release", timeout=10_000)
        rows = keep.get_by_role("list", name="Nodes to keep it on", exact=True).get_by_role("listitem")
        expect(rows.filter(has_text=_name(skipped_device))).to_contain_text("Skipped")
        keep.get_by_role("button", name="Resume", exact=True).click()
        dialog = page.get_by_role("dialog", name="Reboot these Nodes one at a time?")
        named = dialog.get_by_role("list", name="Nodes this page reboots", exact=True).get_by_role("listitem")
        expect(named).to_have_count(2)
        expect(named.filter(has_text=_name(skipped_device))).to_have_count(0)
        dialog.get_by_role("button", name="Reboot one at a time", exact=True).click()
        _settle(page)
        assert len(fleet.reboots) == 2
        fleet.restart(fleet.reboots[-1])
        _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 2 of 3 Nodes on this release", timeout=10_000)
        _settle(page, times=3)
        assert len(fleet.reboots) == 2 and skipped_device not in fleet.reboots


def _begin(page, origin, registry, release, wall):
    """The journey put on the wall and its first reboot sent: (the Nodes' stand-in, the first Node)."""
    fleet = Fleet(page, list(wall))
    fleet.target_app = release.app_environment.environment_sha256
    _journey(page, origin, registry)
    _put(page)
    _rolling(page)
    _settle(page)
    assert fleet.reboots == list(wall)[:1]
    return fleet, fleet.reboots[0]


def test_the_next_node_waits_for_the_version_the_player_and_the_frame_of_the_one_before(page, registry, monkeypatch):
    """Acceptance 1 and 3. Mutation probes: the next reboot ignores the Player's word, the Frames that were
    available, or the start it states -> a reboot is sent too early, fails."""
    release, wall = _start(registry, monkeypatch, nodes=2)
    with operator_server(registry.db, registry.clock) as origin:
        fleet, first = _begin(page, origin, registry, release, wall)
        row = _rows(page).nth(0)
        # Central says the reboot is done, and what the Node stated is still from before it: the old version,
        # then (read late) the new one on the old start.
        fleet.starts_again(first)
        for stale in (OLD, "v9.0.0"):
            fleet.stated[first] = fleet.on(stale, "start-1")
            _settle(page, times=2)
            expect(row).to_contain_text("Started again · its version is not stated yet")
            assert fleet.reboots == [first]
        fleet.words[wall[first]] = "getting-ready"
        fleet.stated[first] = fleet.on("v9.0.0", "start-2", "starting_up")
        _settle(page, times=2)
        expect(row).to_contain_text("On v9.0.0 · its Player is starting up")
        assert fleet.reboots == [first]
        fleet.stated[first] = fleet.on("v9.0.0", "start-2")
        _settle(page, times=2)
        expect(row).to_contain_text(re.compile(r"On v9\.0\.0 · waiting for Frame frame-\d"))
        assert fleet.reboots == [first]
        fleet.words.clear()  # Central's own word again: Showing
        _settle(page, times=2)
        expect(row).to_contain_text("On v9.0.0 · Player running · its Frames are back")
        assert fleet.reboots == list(wall)
        _settle(page, times=3)
        assert len(fleet.reboots) == 2


def test_a_frame_that_was_dark_before_is_not_waited_for_and_one_at_rest_is_back_at_rest(page, registry, monkeypatch):
    """Acceptance 2. Mutation probe: wait for every Frame the Node feeds -> the first Node is never back."""
    release, wall = _start(registry, monkeypatch, nodes=2)
    dark, resting = wall
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.words = {wall[dark]: "not-showing", wall[resting]: "resting"}
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        _put(page)
        _rolling(page)
        _settle(page)
        fleet.restart(dark)
        _settle(page, times=2)
        expect(_rows(page).nth(0)).to_contain_text("On v9.0.0 · Player running")
        expect(_rows(page).nth(0)).not_to_contain_text("waiting for")
        assert fleet.reboots == [dark, resting]
        fleet.restart(resting)
        _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 2 of 2 Nodes on this release")


def test_a_player_that_stopped_on_the_new_start_pauses_at_once_with_retry_and_skip(page, registry, monkeypatch):
    """Acceptance 4: nothing brings that Player back by itself, so the page waits for a person, not for ten
    minutes; Retry sends this Node one more reboot, and no other Node any."""
    release, wall = _start(registry, monkeypatch, nodes=2)
    with operator_server(registry.db, registry.clock) as origin:
        fleet, first = _begin(page, origin, registry, release, wall)
        fleet.starts_again(first)
        fleet.stated[first] = fleet.on("v9.0.0", "start-2", "stopped")
        _settle(page, times=2)
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 0 of 2 Nodes on this release")
        expect(keep).to_contain_text(f"Why: {_name(first)}: On v9.0.0, and its Player has stopped.")
        _settle(page, times=4)
        assert fleet.reboots == [first]
        expect(keep.get_by_role("button", name=f"Skip {_name(first)}", exact=True)).to_be_visible()
        keep.get_by_role("button", name=f"Retry {_name(first)}", exact=True).click()
        _settle(page)
        assert fleet.reboots == [first, first]


def test_a_node_waited_for_ten_minutes_pauses_saying_what_is_missing(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch, nodes=2)
    with operator_server(registry.db, registry.clock) as origin:
        fleet, first = _begin(page, origin, registry, release, wall)
        fleet.words[wall[first]] = "cant-tell"  # its Frame is gone with it, long before it is back
        _settle(page, times=2)
        fleet.restart(first)
        _settle(page, times=2)
        expect(_rows(page).nth(0)).to_contain_text("waiting for Frame frame-")
        page.clock.fast_forward(10 * 60 * 1000)
        _settle(page)
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 0 of 2 Nodes on this release", timeout=10_000)
        expect(keep).to_contain_text("Not back after 10 minutes: waiting for Frame frame-")
        _settle(page, times=4)
        assert fleet.reboots == [first]


def test_a_node_whose_version_does_not_tell_its_release_is_rebooted_to_make_sure(page, registry, monkeypatch):
    """Acceptance 5 and 6: one states no version (its release is older), the other the version this release
    shares with the one before. Both are rebooted, and both come back by what they state then. Mutation
    probe: compare the version with the release's tag, not its base's -> neither is ever back."""
    release, wall = _start(registry, monkeypatch, nodes=2)
    older, shared = wall
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        fleet.base = fleet.old_base = "v7.0.0"
        fleet.stated = {older: fleet.on(None, None), shared: fleet.on("v7.0.0", "start-1")}
        _journey(page, origin, registry)
        _put(page)
        _rolling(page)
        expect(_rows(page).nth(1)).to_contain_text("Waiting · on v7.0.0, which another release has too")
        _settle(page)
        assert fleet.reboots == [older]
        fleet.restart(older)
        _settle(page, times=2)
        expect(_rows(page).nth(0)).to_contain_text("On v9.0.0 · Player running")
        assert fleet.reboots == [older, shared]
        fleet.restart(shared)
        _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 2 of 2 Nodes on this release")


def test_the_page_fits_a_phone_at_every_step(page, registry, monkeypatch):
    """Acceptance 10, and with PHOTO_WALL_SCREENSHOTS the pull request's pictures, dark and light."""
    release, wall = _start(registry, monkeypatch, nodes=3)
    pictures = os.environ.get("PHOTO_WALL_SCREENSHOTS")

    def look(step):
        for width, height in ((1280, 900), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            for scheme in ("dark", "light"):
                page.emulate_media(color_scheme=scheme)
                assert_fits_width(page, f"Update the wall, {step}")
                if pictures:
                    page.screenshot(path=f"{pictures}/update-wall-{step}-{width}-{scheme}.png", full_page=True)

    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        look("choose")
        _put(page)
        _rolling(page)
        _settle(page)
        look("waiting")
        first = fleet.reboots[0]
        fleet.words[wall[first]] = "getting-ready"
        _settle(page, times=2)
        fleet.restart(first)
        _settle(page, times=2)
        look("coming-back")
        fleet.words.clear()
        _settle(page, times=2)
        second = fleet.reboots[1]
        fleet.starts_again(second)
        fleet.stated[second] = fleet.on("v9.0.0", "start-2", "stopped")
        _settle(page, times=2)
        expect(_section(page, "Put on the wall")).to_contain_text("Paused")
        look("paused")
        _section(page, "Put on the wall").get_by_role("button", name=re.compile("^Retry ")).click()
        for device in list(wall)[1:]:
            _settle(page)
            fleet.restart(device)
            _settle(page, times=2)
        expect(_section(page, "Done")).to_contain_text("Done · 3 of 3 Nodes on this release")
        look("done")
        visit(page, "#/releases")
        page.set_viewport_size({"width": 390, "height": 844})
        expect(page.get_by_role("list", name="Nodes", exact=True)).to_be_visible()
        assert_fits_width(page, "Releases")


def test_the_first_reboot_waits_for_centrals_download_then_rolls(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        fleet.readiness = {"readiness": "downloading", "readiness_reason": None, "missing_bytes": 1_500_000_000}
        _journey(page, origin, registry)
        expect(_section(page, "Choose")).to_contain_text("Download: Downloading · 1.5 GB left")
        _put(page, says=["Downloading: Central still has 1.5 GB of v9.0.0 to download",
                         "The first reboot waits until Central has downloaded it."])
        keep = _rolling(page)
        expect(keep).to_contain_text("Waiting for Central to download v9.0.0: 1.5 GB left")
        _settle(page, times=4)
        assert fleet.reboots == []
        fleet.readiness = {"readiness": "ready", "readiness_reason": None, "missing_bytes": 0}
        run_page_clock(page, 30_000)  # the next release read
        _settle(page, times=2)
        assert len(fleet.reboots) == 1


def test_a_lost_put_answer_starts_rolling_only_once_a_read_shows_every_node_on_it(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        fleet.wall_answer = (502, None)  # Central records it; the answer never reaches the page
        dialog = _put(page)
        expect(dialog.get_by_role("status")).to_contain_text("Outcome unknown: Central did not answer.")
        dialog.get_by_role("button", name="Close", exact=True).click()
        # The read after the lost answer shows every Node on the target: rolling starts, one reboot.
        _rolling(page)
        _settle(page)
        assert len(fleet.reboots) == 1


def test_a_refused_put_starts_no_rolling(page, registry, monkeypatch):
    release, wall = _start(registry, monkeypatch)
    with operator_server(registry.db, registry.clock) as origin:
        fleet = Fleet(page, list(wall))
        fleet.target_app = release.app_environment.environment_sha256
        _journey(page, origin, registry)
        fleet.wall_answer = (409, "not_deployable")
        dialog = _put(page)
        expect(dialog.get_by_role("alert")).to_have_text(
            "Central cannot put this release on a Node: its upload was refused.")
        dialog.get_by_role("button", name="Cancel", exact=True).click()
        _settle(page, times=4)
        expect(_section(page, "Choose")).to_be_visible()
        # Another page puts it on the wall meanwhile: this page shows Paused and sends no reboot,
        # because no Put of its own landed (no confirmation here started a rollout).
        fleet.put_all("v9.0.0")
        run_page_clock(page, 30_000)  # the next release read
        keep = _section(page, "Put on the wall")
        expect(keep.get_by_role("status")).to_have_text("Paused · 0 of 3 Nodes on this release", timeout=10_000)
        _settle(page, times=4)
        assert fleet.reboots == []
