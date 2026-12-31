"""The Wall facets' pure parts (console DDD §19-§21; bead D1): domain/port-choice.ts (what a
free HDMI port is called where a Frame chooses one), players.js `enrolledFact`, health.js's Panel-at-enrollment words and the setup steps as domain/frame-status.ts
words Central's status (decision 0036), run under Node as
tests/test_console_players.py runs them, plus the source scans for the retired words and
modules. The browser half is tests/browser/test_console_frame_page_browser.py (the Frame
page's Position, Picture and Frame profile),
test_operator_binding_browser.py (Hardware) and test_player_page_browser.py.

Mutation probe: leave the port out of a choice's words -> two choices of one Node read the same, fails.
"""

import json
import re
import subprocess
from pathlib import Path

from support.console_status import STATUS_JS
from test_console_flow import _require_node

SRC = Path(__file__).parents[1] / "central/console/src"

SCRIPT = STATUS_JS + r"""
const health = await import(process.argv[1]);
const status = await import(process.argv[4]);
const players = await import(process.argv[2]);
const { factText } = await import(process.argv[3]);
const out = {};
const player = (id, extra = {}) => ({ id, device_id: `device-${id}`, authority_epoch: 4,
  registered_at: 10, last_seen: 940, retired_at: null, last_report_at: 995, ...extra });
const snapshot = { inventory: {
  read_at: 1000, silent_after_seconds: 30, socket_keepalive_seconds: 10,
  players: [player("p-bound"), player("p-retired", { retired_at: 900 })],
  outputs: [
    { device_id: "device-p-bound", output_id: "HDMI-A-1", observation: { connected: true } },
    { device_id: "device-p-bound", output_id: "HDMI-A-2", observation: { connected: true } },
    { device_id: "device-p-bound", output_id: "HDMI-A-3", observation: { connected: false } },
    { device_id: "device-p-retired", output_id: "HDMI-A-1", observation: { connected: true } },
  ],
  frames: [
    { id: "lobby", device_id: "device-p-bound", output_id: "HDMI-A-1", readiness: "position-needed" },
    { id: "spare", device_id: null, output_id: null, readiness: "unbound" },
  ],
} };
// --- portChoice: what a free port is called where a Frame chooses one (the Frame's Hardware tab).
const { portChoice } = await import(new URL("./domain/port-choice.ts", process.argv[1]).href);
const identity = { maker: "SAM", name: "Samsung 55\"", product: 1, serial: null };
const on = (output_id, seen) => ({ output_id, display: { identity: seen } });
const served = (device_id, reach) => ({ device_id, name: "unused", needs_you: [], host: null, facts: null,
  layers: { node: { reach }, player: null, ports: [on("HDMI-A-1", identity), on("HDMI-A-2", null)] } });
const hosts = { failed: false, error: null, read: { devices: [served("device-a", "online"), served("device-b", "offline")] } };
const boots = { devices: new Map([["device-a", { serial: "100000003f2a9c", name: "Node 3f2a9c" }], ["device-b", { serial: "1000000091c07b", name: "Hall Node" }]]) };
out.choices = [["device-a", "HDMI-A-1"], ["device-a", "HDMI-A-2"], ["device-b", "HDMI-A-1"], ["device-c", "HDMI-A-1"], ["device-b", "HDMI-A-2"]]
  .map(([device, output]) => portChoice(null, hosts, boots, device, output));
out.unread = [portChoice(null, null, boots, "device-a", "HDMI-A-1"),
  portChoice(null, { ...hosts, failed: true }, boots, "device-b", "HDMI-A-1")];
// --- enrolledFact: Central's enrollment record, a `set` fact with Central's age.
const enrolled = players.enrolledFact(player("p-bound"), 1000);
out.enrolled = [
  enrolled.kind, factText(enrolled),
  factText(players.enrolledFact(player("p-bound", { last_seen: null }), 1000)),
  factText(players.enrolledFact(player("p-bound"), null)),
  factText(players.enrolledFact(null, 1000)),
];
// --- A Frame in setup: Central serves the step (no status word); the console words it and opens
// the tab where that step is done.
const setup = (step) => {
  const served = frameStatus("lobby", null, { setup: step });
  return { ...status.frameChip(served), tab: status.tabForStatus(served, "overview"),
    line: status.statusLine(served) };
};
out.setup = ["check-position", "display-changed", "needs-a-pi"].map(setup);
out.noPanel = health.NO_PANEL_AT_ENROLLMENT;
out.panelWording = factText(players.panelAtEnrollment({ connected: false }, null, null));
console.log(JSON.stringify(out));
"""


def _run():
    _require_node()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", SCRIPT, "--", (SRC / "health.js").as_uri(),
         (SRC / "players.js").as_uri(), (SRC / "facts.js").as_uri(),
         (SRC / "domain/frame-status.ts").as_uri()],
        capture_output=True, text=True, timeout=30, check=True)
    return json.loads(result.stdout)


def test_each_choice_of_a_port_says_by_itself_which_one_it_is():
    out = _run()
    assert [(each["label"], each["reach"]) for each in out["choices"]] == [
        ('Node 3f2a9c · HDMI 1 · Samsung 55"', None),
        ("Node 3f2a9c · HDMI 2 · no display seen", None),
        # The same model of Display: its Node tells it apart, and that Node is offline.
        ('Hall Node · HDMI 1 · Samsung 55"', "Offline"),
        # Central does not serve the Node: nothing is said of its Display.
        ("Node device-c · HDMI 1", None),
        # Nobody hears from the Node: not that no display was seen.
        ("Hall Node · HDMI 2", "Offline")]
    assert out["choices"][1]["named"] == "HDMI 2 of Node 3f2a9c"
    # Nothing read, or Central away: how the Node is is not said.
    assert out["unread"][0]["label"] == "Node 3f2a9c · HDMI 1" and [each["reach"] for each in out["unread"]] == [None, None]


def test_the_enrolled_fact_is_centrals_record_with_centrals_age():
    assert _run()["enrolled"] == [
        "set",
        "Enrolled 1 min ago (authority epoch 4)",
        "Unknown: Central's enrollment record time is not served",
        "Unknown: Central's enrollment record time is not served",
        "Unknown: the Player has not enrolled",
    ]


def test_a_frame_in_setup_says_its_step_and_opens_where_it_is_done_and_the_panel_record_keeps_its_one_wording():
    out = _run()
    assert out["setup"] == [
        {"severity": "todo", "label": "Check its Position", "tab": "position",
         "line": "Check its Position: Check where the picture sits on its display."},
        # Another display on the Frame's port: the Hardware tab's card resolves it (confirm the
        # Frame profile, then Position), so it is worded as such and opens Hardware (1b K1).
        {"severity": "todo", "label": "Display changed", "tab": "hardware",
         "line": "Display changed: Another display is on its HDMI port: confirm it."},
        {"severity": "todo", "label": "Needs a Node", "tab": "hardware",
         "line": "Needs a Node: Choose its Node and HDMI port."},
    ]
    # The Panel-at-enrollment record is no status any more (it has no row in Central's decision
    # table, decision 0036); the Hardware page still words it in the one way panelAtEnrollment does.
    assert out["noPanel"] == out["panelWording"]


_RETIRED_WORDS = re.compile(r"Commission|commission|Trial\b|\bT1\b|\bT2\b")


def test_no_console_string_says_commissioning_trial_or_a_tier():
    offenders = []
    for module in [*SRC.rglob("*.js"), *SRC.rglob("*.jsx"), SRC / "routeSamples.json"]:
        for number, line in enumerate(module.read_text().splitlines(), 1):
            if _RETIRED_WORDS.search(line):
                offenders.append(f"{module.name}:{number}: {line.strip()}")
    assert offenders == []


def test_the_gated_seam_and_the_recovery_banner_are_deleted():
    for name in ("capability.js", "GatedArea.jsx", "recovery.js", "Commissioning.jsx"):
        assert not (SRC / name).exists(), name
    for module in [*SRC.rglob("*.js"), *SRC.rglob("*.jsx")]:
        text = module.read_text()
        for phrase in ("capability.js", "GatedArea", "recovery.js", "useRecovery", "Recovered",
                       "not yet available"):
            assert phrase not in text, (module.name, phrase)
