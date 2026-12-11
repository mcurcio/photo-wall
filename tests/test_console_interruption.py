"""Output interruption in the console's model (console DDD §15, bead C1): health.js
`interruptionFor`, run under Node as tests/test_console_flow.py runs the flow kit, and what a
Frame's chip says beside it. Since decision 0036 the chip is Central's status, served on Home's
read and worded by domain/frame-status.ts: the console works no status out, so an interruption
row, a silent Pi or a Pi's dark verdict changes a chip only through what Central serves (its
decision table is tests/test_frame_status_policy.py's). The browser half is in
tests/browser/test_operator_health_browser.py and tests/browser/test_player_page_browser.py.
"""

import json
import subprocess
from pathlib import Path

from support.console_status import STATUS_JS
from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = STATUS_JS + r"""
const health = await import(process.argv[1]);
const facts = await import(process.argv[2]);
const out = {};
const join = await import(process.argv[3]);
const status = await import(process.argv[4]);
const LIVE = { current: { runs: [{ phase: "body", participants: [join.toTarget("lobby")] }] } };
const base = (interruptions, { silent = false, connected = true, runtime = LIVE, served = "showing" } = {}) => ({
  readAt: 1000,
  runtime,
  home: served === null ? null : homeOf([frameStatus("lobby", served), frameStatus("hall", "showing")]),
  outputInterruptions: interruptions,
  inventory: {
    read_at: 1000, silent_after_seconds: 30, socket_keepalive_seconds: 10,
    players: [{ id: "p-1", device_id: "device-1", authority_epoch: 2, registered_at: 10,
      last_seen: 10, retired_at: null, last_report_at: silent ? 900 : 995 }],
    outputs: [
      { device_id: "device-1", output_id: "HDMI-A-1", observation: { connected } },
      { device_id: "device-1", output_id: "HDMI-A-2", observation: { connected: true } },
    ],
    frames: [
      { id: "lobby", device_id: "device-1", output_id: "HDMI-A-1", generation: 3, readiness: "ready" },
      { id: "hall", device_id: "device-1", output_id: "HDMI-A-2", generation: 1, readiness: "ready" },
      { id: "spare", device_id: null, output_id: null, generation: 0, readiness: "unbound" },
    ],
  },
});
const row = { frame_id: "lobby", device_id: "device-1", output_id: "HDMI-A-1", binding_generation: 3,
  cause_layer: "display_host", interrupted_at: 940 };

const served = base([row]);
const found = health.interruptionFor(served, "lobby");
out.fact = { kind: found.fact.kind, text: facts.factText(found.fact), label: found.label };
// The Frame's chip is Central's status as served, whatever rows the snapshot holds beside it.
const chipOf = (snapshot, id) => status.frameChip(status.frameStatusIn(snapshot, id));
out.lobby = chipOf(served, "lobby");
// Another Frame on the same Player shows nothing: rows are keyed by Frame id only.
out.hall = [health.interruptionFor(served, "hall"), chipOf(served, "hall").label];
// Each producer owner names its layer.
out.layers = ["host_core", "app_manager", "app_effect_broker", "display_host", "player_runtime"]
  .map((cause_layer) => health.interruptionFor(base([{ ...row, cause_layer }]), "lobby").fact.basis);
// No live Run on the Frame: the fact alone, never a claimed Run; an ended Run is not live.
const idle = base([row], { runtime: null });
const ended = base([row], { runtime: { current: { runs: [{ phase: "ended",
  participants: [join.toTarget("lobby")] }] } } });
out.idle = [health.interruptionFor(idle, "lobby").label, health.interruptionFor(idle, "lobby").suffix,
  health.interruptionFor(ended, "lobby").suffix];
// No row, no served list, or no snapshot: nothing, never "not interrupted".
out.none = [health.interruptionFor(base([]), "lobby"), health.interruptionFor(base(undefined), "lobby"),
  health.interruptionFor(null, "lobby")];
// The console judges no precedence: a silent Player's record, an unplugged Panel or a row beside
// it leaves the chip at Central's word, and a status Central has not served is Can't tell.
out.served = [chipOf(base([row], { silent: true }), "lobby"), chipOf(base([row], { connected: false }), "lobby"),
  chipOf(base([row], { served: "not-showing" }), "lobby"), chipOf(base([], { served: null }), "lobby"),
  chipOf(null, "lobby")];
// A missing record time drops the age, never prints NaN; a clock step never prints a negative.
out.noTime = facts.factText(health.interruptionFor(base([{ ...row, interrupted_at: null }]), "lobby").fact);
out.future = facts.factText(health.interruptionFor(base([{ ...row, interrupted_at: 1010 }]), "lobby").fact);
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "health.js").as_uri(),
         (SRC / "facts.js").as_uri(), (SRC / "join.js").as_uri(), (SRC / "domain/frame-status.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


DISPLAY_HOST_REPORT = "Display Host reported the app surface invalidated or withdrawn"
WORDING = f"Output interrupted (Central's inference: {DISPLAY_HOST_REPORT} · recorded 1 min ago)"


def test_a_served_row_is_a_derived_fact_worded_with_its_layer_and_age():
    out = _run()
    assert out["fact"] == {"kind": "derived", "text": WORDING,
                           "label": WORDING + " · the Run continues"}


def test_a_served_row_does_not_change_its_frames_chip_which_is_centrals_status():
    """Decision 0036: an Output interruption has no row in Central's decision table, so the row is
    the Pi page's fact and the Frame's chip stays what Central served."""
    out = _run()
    assert out["lobby"] == {"severity": "ok", "label": "Showing"}


def test_only_the_rows_frame_is_interrupted_and_no_row_shows_nothing():
    out = _run()
    assert out["hall"] == [None, "Showing"]
    assert out["none"] == [None, None, None]


def test_each_cause_layer_is_worded_with_what_it_actually_reported():
    # contracts/node_protocol.py binds AppProcessFact to the broker and SurfaceFact to
    # Display Host; no other owner can cause a loss, so they get the neutral wording.
    assert _run()["layers"] == [
        "Host Management sent the evidence Central linked to this Output · recorded 1 min ago",
        "App Manager sent the evidence Central linked to this Output · recorded 1 min ago",
        "App Effect Broker reported the app process exited · recorded 1 min ago",
        f"{DISPLAY_HOST_REPORT} · recorded 1 min ago",
        "Player sent the evidence Central linked to this Output · recorded 1 min ago"]


def test_the_run_continues_only_when_a_live_run_targets_the_frame():
    assert _run()["idle"] == [WORDING, None, None]


def test_the_console_judges_no_precedence_the_chip_is_what_central_served_or_cant_tell():
    """The order of causes (a silent Pi, a dark verdict, the display) is Central's decision table,
    held by tests/test_frame_status_policy.py. Here: nothing in the snapshot beside Home's document
    moves the chip, and a status that was not served is Can't tell, never a guess."""
    showing, cant_tell = {"severity": "ok", "label": "Showing"}, {"severity": "unknown", "label": "Can't tell"}
    assert _run()["served"] == [showing, showing, {"severity": "alarm", "label": "Not showing"}, cant_tell, cant_tell]


def test_a_missing_or_later_record_time_never_prints_a_bad_age():
    out = _run()
    assert out["noTime"] == f"Output interrupted (Central's inference: {DISPLAY_HOST_REPORT})"
    assert out["future"].endswith("recorded 0 s ago)")


DARK_SCRIPT = STATUS_JS + r"""
const status = await import(process.argv[1]);
const time = await import(process.argv[2]);
time.setHouseClock({ zone: "Europe/London", clock: "24h" });
// 2026-10-20T07:10:37Z: Central's time of the change.
const SINCE = Date.UTC(2026, 9, 20, 7, 10, 37) / 1000;
const NOW = SINCE + 600;
const at = { kind: "node", device_id: "device-1", part: "player" };
const dark = frameStatus("hearth", "not-showing", { row: "dark", since: SINCE, cause_at: at });
const night = frameStatus("hearth", "needs-a-look", { row: "wont-show", since: SINCE, power: "night-off",
  until: SINCE + 3600, cause_at: at });
const held = (served, extra = {}) => ({ readAt: NOW, home: homeOf([served]), homeFailed: false, homeReadAt: NOW, ...extra });
const header = (snapshot, failed = false) => status.frameHeader(snapshot, failed, "hearth");
const out = {
  chip: status.frameChip(dark), line: status.statusLine(dark, NOW), tab: status.tabForStatus(dark, "overview"),
  tile: status.tileLine({ status: dark, playing: null }, NOW),
  night: [status.statusLine(night, NOW), status.laterNote(night, NOW), status.laterNote(dark, NOW)],
  setup: status.frameChip(frameStatus("hearth", null, { setup: "needs-a-pi" })),
  lit: status.frameChip(frameStatus("hearth", "showing")),
  resting: status.tileLine({ status: frameStatus("hearth", "resting", { row: "nothing-wanted" }), playing: null }, NOW),
  headers: {
    dark: header(held(dark)),
    unknown: header(held({ ...dark, cause_at: null })),
    showing: header(held(frameStatus("hearth", "showing", { since: SINCE }))),
    setup: header(held(frameStatus("hearth", null, { setup: "needs-a-pi" }))),
    // Central stopped answering: the whole snapshot, or Home's document alone.
    away: header(held(dark), true),
    homeAway: header(held(dark, { homeFailed: true, homeReadAt: NOW - 300 })),
    unread: header(null),
  },
};
time.setHouseClock({ zone: "Europe/London", clock: "12h" });
out.twelve = status.statusLine(dark, NOW);
console.log(JSON.stringify(out));
"""


def _dark():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", DARK_SCRIPT, "--", (SRC / "domain/frame-status.ts").as_uri(),
         (SRC / "timeWords.js").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_a_dark_frame_says_its_word_and_centrals_time_and_never_why():
    """Issue #126, as the owner's answer N3 = A (2026-12-11) changes it: the Frame's word since when, on the house
    clock; why is its Player's to say, on the Node's page."""
    out = _dark()
    assert out["chip"] == {"severity": "alarm", "label": "Not showing"}
    # Nothing on the Frame's own page says the cause, so no tab of it is opened for one.
    assert (out["line"], out["tab"], out["tile"]) == ("Not showing since 08:10.", "overview", None)
    assert out["twelve"] == "Not showing since 8:10 am."


def test_the_frames_header_holds_a_link_only_where_a_cause_is_due_and_current():
    """Mutation probe: serve `cause` from the last read while Central is away -> `away` fails."""
    headers = _dark()["headers"]
    not_showing, cant_tell = {"severity": "alarm", "label": "Not showing"}, {"severity": "unknown", "label": "Can't tell"}
    at = {"kind": "node", "device_id": "device-1", "part": "player"}
    assert headers["dark"] == {"chip": not_showing, "since": "since 08:10", "cause": {"at": at}}
    assert headers["unknown"]["cause"] == {"at": None}                           # said as "cause not known"
    assert headers["showing"] == {"chip": {"severity": "ok", "label": "Showing"}, "since": "since 08:10", "cause": None}
    assert headers["setup"] == {"chip": {"severity": "todo", "label": "Needs a Node"}, "since": None, "cause": None}
    # What stands there may be over: Can't tell since the last read, and no link.
    assert headers["away"] == {"chip": cant_tell, "since": "since 08:20", "cause": None}
    assert headers["homeAway"] == {"chip": cant_tell, "since": "since 08:15", "cause": None}
    assert headers["unread"] == {"chip": None, "since": None, "cause": None}


def test_the_same_fault_under_night_off_says_when_it_will_matter_and_setup_is_not_status():
    out = _dark()
    assert out["night"] == ["Needs a look since 08:10.", "won't show at 09:10", None]
    assert out["setup"] == {"severity": "todo", "label": "Needs a Node"}
    assert out["lit"] == {"severity": "ok", "label": "Showing"}
    assert out["resting"] == "Nothing to show right now"      # dark on purpose: nothing is to play
