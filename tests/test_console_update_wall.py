"""Update the wall, its pure parts (console DDD Part E §25a, beads NU1 and B8): updateWall.js
(`journeyStep` over every row of the step table, the one Put-on-the-wall confirmation and its
download wait, `keepPlan`'s order, `keepRow` over every row of the Keep table,
`nextReboot`'s one-in-flight rule, `keepPause`) on Central's ReleasesView (a version per Node,
Q2 A 2026-10-16), bundled by the console's own esbuild and run under Node, and the static rule
that the journey's modules name no route (every write goes through its verb's one send function)
and never send an Install. The journey has no app steps (Try, Qualify, Look, Back out): they left
with the Pi's old path (S4c-2a-iii). Without Node it skips on a
developer machine, but FAILS where the checks are meant to run in full. The browser half is in
tests/browser/test_update_wall_browser.py.
"""

import json
import re
import subprocess
import tempfile
from pathlib import Path

from test_console_flow import _require_node
from test_console_layer_words import _imported
from test_console_routes_r4 import ESBUILD, _require_esbuild

SRC = Path(__file__).parents[1] / "central/console/src"
OLD_APP = "11" * 32
NEW_APP = "22" * 32

SCRIPT = r"""
const { uw } = await import(process.argv[1]);
const [OLD_APP, NEW_APP] = [process.argv[2], process.argv[3]];
const out = {};

const release = (version, base, app, extra = {}) => ({ version, discovered_at: 900, base_tag: base,
  app_environment_sha256: app, stable: true, problem: null, in_window: true, readiness: "ready",
  readiness_reason: null, missing_bytes: 0, ...extra });
const releases = [release("v2.0.0", "v1.0.0", NEW_APP), release("v2.1.0", "v1.0.0", null),
  release("v3.0.0", "v3.0.0", NEW_APP)];
// The release every Node starts before the journey.
const OLD = release("v1.0.0", "v1.0.0", OLD_APP);
// A release whose upload Central refused.
const REJECTED = release("v4.0.0", null, null, { problem: "node_release_invalid", readiness: null });
const version = (serial, on, previous) => ({ serial, device_id: `dev-${serial}`, name: serial, version: on, chosen: true,
  previous, install: null, running: null });
// `on`: the release every Node starts next (the target once Put on the wall gave it to them).
const readOf = ({ on = "v1.0.0", previous = null, rows = releases } = {}) => ({ read_at: 1000, default: "v2.0.0",
  releases: [...rows, OLD, REJECTED], players: [version("S1", on, previous), version("S2", on, previous)] });
const held = (extra = {}) => ({ rolling: false, ...extra });
const step = (reads, h = held()) => uw.journeyStep(reads, { tag: reads.tag ?? "v2.0.0" }, h).step;
const r = (releasesRead, rows = null, tag) => ({ releases: releasesRead, rows, tag });

// --- journeyStep: every row of the step table, and the derivations around it.
out.steps = {
  reading: step(r(null)),
  noRelease: step({ ...r(readOf()), tag: "v9.9.9" }),
  rejected: step({ ...r(readOf()), tag: "v4.0.0" }),
  choose: step(r(readOf())),
  // One Node already on the target is not the wall on it.
  chooseOnePlayerOn: step(r({ ...readOf(), players: [version("S1", "v2.0.0", null), version("S2", "v1.0.0", null)] })),
  pausedOnOpen: step(r(readOf({ on: "v2.0.0" }), [{ state: "back" }, { state: "waiting" }])),
  keeping: step(r(readOf({ on: "v2.0.0" }), [{ state: "back" }, { state: "waiting" }]), held({ rolling: true })),
  doneKept: step(r(readOf({ on: "v2.0.0" }), [{ state: "back" }, { state: "skipped" }]), held({ rolling: true })),
  // A wall the target lost (another page put another release on) goes back to Choose.
  selectionLost: step(r(readOf()), held({ rolling: true })),
};

const targetOf = (tag, read = readOf()) => uw.journeyTarget(read, tag);
out.target = targetOf("v2.0.0");

// --- Put vX on the wall: ONE confirmation naming the reboot cost, with the readiness line.
const downloading = targetOf("v2.0.0", readOf({ rows: [release("v2.0.0", "v1.0.0", NEW_APP,
  { readiness: "downloading", missing_bytes: 1500000000 })] }));
out.put = {
  open: uw.putConfirmation(targetOf("v2.0.0")),
  openDownloading: uw.putConfirmation(downloading),
  wait: [uw.downloadWait(targetOf("v2.0.0")), uw.downloadWait(downloading),
    uw.downloadWait({ release: { version: "v2.0.0", readiness: "failed", readiness_reason: "cache_disk_full" } }),
    uw.downloadWait({ release: { version: "v2.0.0", readiness: null } })],
  rejectedTarget: targetOf("v4.0.0"),
};

// --- keepPlan: known, not retired Nodes, by name.
const player = (id, extra = {}) => ({ id, device_id: `dev-${id}`, registered_at: 1, retired_at: null,
  last_seen: 990, last_report_at: 995, authority_epoch: 1, ...extra });
// Each Node feeds one Frame, p-a two: `words` is Central's status word of each (default Showing).
const FRAMES = [["kitchen", "Kitchen", "p-a", "HDMI-A-1"], ["hall", "Hall", "p-a", "HDMI-A-2"], ["f-b", "", "p-b", "HDMI-A-1"],
  ["f-c", "Stairs", "p-c", "HDMI-A-1"]];
const snapshotOf = (words = {}, extra = {}) => ({
  readAt: 1000,
  inventory: {
    read_at: 1000, silent_after_seconds: 30, socket_keepalive_seconds: 10,
    players: [player("p-c"), player("p-a"), player("p-b"), player("p-gone", { retired_at: 5 })],
    outputs: ["p-a", "p-b", "p-c", "p-gone"].flatMap((id) => ["HDMI-A-1", "HDMI-A-2"].map((port) =>
      ({ device_id: `dev-${id}`, output_id: port, observation: { connected: true } }))),
    frames: FRAMES.map(([id, name, on, port]) => ({ id, name, device_id: `dev-${on}`, output_id: port })),
  },
  // A readiness failure the photo app reported: Home's to say, nothing this page reads.
  readinessDiagnostics: [{ player_id: "p-a", frame_id: "kitchen", output_id: "HDMI-A-1", failure_code: "decode", received_at: 995 }],
  homeFailed: false,
  home: { walls: [{ frames: FRAMES.map(([id]) => ({ frame_id: id, status: { word: words[id] ?? "showing", setup: null } })) }] },
  ...extra,
});
const boot = new Map([["dev-p-a", { name: "Hall Node" }], ["dev-p-b", { name: "Kitchen Node" }], ["dev-p-c", { name: "Stairs Node" }]]);
out.plan = uw.keepPlan(snapshotOf(), { devices: boot }).map((entry) => [entry.deviceId, entry.name]);

// --- What the page knows of a Node: its Frames that are available, its layers as Central serves them.
out.available = {
  all: uw.availableFrames(snapshotOf(), "dev-p-a"),
  // Resting and Needs a look are available; Not showing, Getting ready and Can't tell are not.
  each: ["resting", "needs-a-look", "not-showing", "getting-ready", "cant-tell"].map((word) =>
    uw.availableFrames(snapshotOf({ kitchen: word }), "dev-p-a")),
  homeFailed: uw.availableFrames(snapshotOf({}, { homeFailed: true }), "dev-p-a"),
  homeUnread: uw.availableFrames(snapshotOf({}, { home: null }), "dev-p-a"),
  unread: uw.availableFrames(null, "dev-p-a"),
};
const [OLD_BOOT, NEW_BOOT] = ["boot-old", "boot-new"];
const layersOf = ({ version: stated = "v3.0.0", boot: on = NEW_BOOT, player: state = "running", reach = "online" } = {}) => ({
  node: { reach, version: stated, boot: on, kind: null, start: null, wrong: [], since: 990, last_heard: null },
  player: { state, why_stopped: null, notes: [], version: "3.0.0", since: 990 }, ports: [] });
const hostsOf = (layers, failed = false) => ({ failed, error: null, read: { read_at: 1000, devices: [{ device_id: "dev-p-a", layers }] } });
out.stated = { read: uw.statedLayers(hostsOf(layersOf()), "dev-p-a")?.node.version, other: uw.statedLayers(hostsOf(layersOf()), "dev-p-b"),
  away: uw.statedLayers(hostsOf(layersOf(), true), "dev-p-a"), none: uw.statedLayers(null, "dev-p-a") };

// --- keepRow: every row of the Keep table. Central says when this page's reboot is done (decision 0038).
const reboot = (id, state = "in_progress", extra = {}) => ({ request_id: id, reason: "console/2026-10-02", by: "console",
  version: null, state, failure: null, steps: [{ step: "asked", at: 990 }, { step: "accepted", at: state === "done" ? 991 : null },
    { step: "online_again", at: state === "done" ? 995 : null }], ...extra });
const DONE = reboot("cmd-1", "done");
const node = (newest = null) => ({ read: { device_generation: 3, read_at: 1000, reboot: newest, boot_claims: [] }, readAt: 1000, error: null });
const sent = (extra = {}) => ({ request: { body: { command_id: "cmd-1" } }, atMs: 0, boot: OLD_BOOT,
  available: ["kitchen", "hall"], reboot: null, ...extra });
// v3.0.0's base is carried by no other release, so it identifies v3.0.0; v2.0.0 shares base v1.0.0
// with v2.1.0 and the release every Node starts before.
const T = targetOf("v3.0.0");
const SHARED = targetOf("v2.0.0");
// A pre-release on the same base is not a release any Node runs...
const PRE = release("v3.1.0-rc.1", "v3.0.0", NEW_APP, { stable: false });
const PRE_READ = readOf({ rows: [...releases, PRE] });
// ...unless a Node started it before: a Node not rebooted since may still run it.
const PRE_PREVIOUS = readOf({ rows: [...releases, PRE], previous: PRE.version });
out.identifies = { identified: T.baseIdentifies, shared: SHARED.baseIdentifies,
  noBase: uw.baseIdentifiesTarget(readOf(), { release: { version: "v9.0.0", base_tag: null } }),
  prerelease: uw.baseIdentifiesTarget(PRE_READ, T), prereleasePrevious: uw.baseIdentifiesTarget(PRE_PREVIOUS, T) };
const keepValue = ({ stated = {}, ...input }) => uw.keepRow({ node: node(), layers: stated === null ? null : layersOf(stated),
  snapshot: snapshotOf(), deviceId: "dev-p-a", target: T, sent: null, waitedMs: 0, skipped: false, ...input });
const keep = (input) => {
  const { state, label, pause } = keepValue(input);
  return { state, label, pause };
};
const after = (input = {}) => keep({ sent: sent(), node: node(DONE), ...input });
const TEN = 600000;
const ON_OLD = { version: "v1.0.0", boot: OLD_BOOT };
const GONE = { version: null, boot: null, player: "cant_tell", reach: "offline" };
out.rows = {
  reading: keep({ node: { read: null, readAt: null, error: null } }),
  readFailed: keep({ node: { read: null, readAt: null, error: { code: "node_device_unavailable", status: 404 } } }),
  // Its layers are not read, or Central does not list it: it may be on the release already, so nothing is sent.
  readingLayers: keep({ stated: null }),
  skipped: keep({ skipped: true }),
  outside: keep({ outside: true }),
  waiting: keep({ stated: ON_OLD }),
  waitingUntold: keep({ stated: { version: null } }),
  waitingShared: keep({ target: SHARED, stated: { version: "v1.0.0" } }),
  waitingSharedOther: keep({ target: SHARED, stated: { version: "v0.9.0" } }),
  // Not rebooted by this page, and on it already.
  onItAlready: keep({}),
  onItStarting: keep({ stated: { player: "starting_up" } }),
  onItGettingReady: keep({ snapshot: snapshotOf({ kitchen: "getting-ready" }) }),
  onItHomeFailed: keep({ snapshot: snapshotOf({}, { homeFailed: true }) }),
  onItNotShowing: keep({ snapshot: snapshotOf({ kitchen: "not-showing" }) }),
  onItStalled: keep({ stated: { player: "starting_up" }, waitedMs: TEN }),
  // Nothing on it starts a Player again but a restart or a reboot, and the confirmation named it.
  onItStopped: keep({ stated: { player: "stopped" } }),
  rebootingUnlisted: keep({ sent: sent() }),
  rebootingListed: keep({ sent: sent(), node: node(reboot("cmd-1")) }),
  rebootingNotDelivered: keep({ sent: sent(), node: node(reboot("cmd-1", "failed", { failure: "not_delivered" })) }),
  rebootingNotPossible: keep({ sent: sent(), node: node(reboot("cmd-1", "failed", { failure: "reboot_not_possible" })) }),
  // Past Central's limit it reads so and is still awaited: the page's own wait decides the pause.
  rebootingLate: keep({ sent: sent(), node: node(reboot("cmd-1", "late")) }),
  rebootingAnothersDone: keep({ sent: sent(), node: node(reboot("cmd-other", "done")) }),
  rebootingStalled: keep({ sent: sent(), node: node(reboot("cmd-1")), waitedMs: TEN }),
  // Another page's reboot that Central lists as outstanding.
  rebootingOutstanding: keep({ stated: ON_OLD, node: node(reboot("cmd-other")) }),
  back: after(),
  // Someone rebooted it again since: what Central last said of this page's own reboot stands.
  backThenRebooted: after({ sent: sent({ reboot: DONE }), node: node(reboot("cmd-other")) }),
  // After this page's reboot its version is the release's base, also when another release has that base.
  backShared: after({ target: SHARED, stated: { version: "v1.0.0" } }),
  backNoFrames: after({ sent: sent({ available: [] }), snapshot: snapshotOf({}, { home: null }) }),
  // Not available before the reboot: not waited for, never named. At night before and after: back.
  backOneWasDark: after({ sent: sent({ available: ["hall"] }), snapshot: snapshotOf({ kitchen: "not-showing" }) }),
  backResting: after({ snapshot: snapshotOf({ kitchen: "resting", hall: "resting" }) }),
  // The release before 0038 stated no start: any start it states now is another one.
  backFromOlder: after({ sent: sent({ boot: null }) }),
  staleRead: after({ stated: { boot: OLD_BOOT } }),
  versionUntold: after({ stated: GONE }),
  versionUnread: after({ stated: null }),
  starting: after({ stated: { player: "starting_up" } }),
  playerUntold: after({ stated: { player: "cant_tell" } }),
  waitingForBoth: after({ snapshot: snapshotOf({ kitchen: "getting-ready", hall: "cant-tell" }) }),
  waitingForOne: after({ snapshot: snapshotOf({ kitchen: "getting-ready" }) }),
  waitingHomeFailed: after({ snapshot: snapshotOf({}, { homeFailed: true }) }),
  waitingAt599: after({ snapshot: snapshotOf({ kitchen: "getting-ready" }), waitedMs: TEN - 1 }),
  otherVersion: after({ stated: { version: "v1.0.0" } }),
  playerStopped: after({ stated: { player: "stopped" } }),
  playerSilent: after({ stated: { player: "not_responding" } }),
  stalledVersion: after({ stated: GONE, waitedMs: TEN }),
  stalledPlayer: after({ stated: { player: "starting_up" }, waitedMs: TEN }),
  stalledFrames: after({ snapshot: snapshotOf({ kitchen: "not-showing" }), waitedMs: TEN }),
};
const evidenceOf = (input) => keepValue(input).evidence ?? null;
out.evidence = {
  back: evidenceOf({ sent: sent(), node: node(DONE) }),
  onItAlready: evidenceOf({}),
  stalled: evidenceOf({ sent: sent(), node: node(DONE), stated: { player: "starting_up" }, waitedMs: TEN }),
  waiting: evidenceOf({ stated: ON_OLD }),
};

// --- A selected target whose snapshot is unread: no Done from no reads.
out.unreadPlan = uw.journeyStep({ releases: readOf({ on: "v2.0.0" }), rows: null }, { tag: "v2.0.0" },
  held({ rolling: true })).step;

// --- nextReboot: at most one in flight.
const rows = (...states) => states.map((state, index) => ({ deviceId: `dev-${index}`, state, label: state, pause: null }));
out.next = {
  first: uw.nextReboot(rows("waiting", "waiting", "waiting")),
  afterBack: uw.nextReboot(rows("back", "waiting", "waiting")),
  afterSkipped: uw.nextReboot(rows("skipped", "back", "waiting")),
  heldByRebooting: uw.nextReboot(rows("back", "rebooting", "waiting")),
  heldByComingBack: uw.nextReboot(rows("coming_back", "waiting", "waiting")),
  heldByNotBack: uw.nextReboot(rows("not_back", "waiting")),
  heldByCannot: uw.nextReboot(rows("cannot_reboot", "waiting")),
  heldByReading: uw.nextReboot(rows("reading", "waiting")),
  none: uw.nextReboot(rows("back", "skipped")),
};
out.pause = {
  stall: uw.keepPause([{ deviceId: "dev-0", state: "back", pause: null },
    { deviceId: "dev-1", state: "not_back", label: "x", pause: "stalled" }]),
  cannot: uw.keepPause([{ deviceId: "dev-0", state: "cannot_reboot", label: "Cannot reboot: no session", pause: null }]),
  none: uw.keepPause(rows("back", "waiting")),
};
// Decision 0053: the Node went back from the target, whatever its own reboot says; the update pauses on it.
const back = { players: [{ device_id: "dev-p-a", version: "v1.0.0", went_back: { version: "v3.0.0", at: 1, because: "player_down" } },
  { device_id: "dev-p-b", version: "v3.0.0", went_back: null }] };
out.wentBack = { row: after({ wentBack: uw.wentBackFrom(back, "dev-p-a", "v3.0.0") }),
  skipped: keep({ skipped: true, wentBack: uw.wentBackFrom(back, "dev-p-a", "v3.0.0") }).state,
  none: [uw.wentBackFrom(back, "dev-p-a", "v2.0.0"), uw.wentBackFrom(back, "dev-p-b", "v3.0.0"), uw.wentBackFrom(null, "dev-p-a", "v3.0.0")] };
out.count = uw.keepCount(rows("back", "waiting", "coming_back"));

// --- The frozen rollout: only the Nodes a confirmation named are ever rebooted.
const entry = (id) => ({ deviceId: `dev-${id}`, name: id, frames: [] });
const livePlan = [entry("p-a"), entry("p-b"), entry("p-c")];
const frozen = uw.freezeRollout([entry("p-b"), entry("p-c"), entry("p-x")], new Set(["dev-p-x"]));
const members = (skipped) => uw.rolloutMembers(livePlan, frozen, new Set(skipped))
  .map(({ entry: e, member }) => `${e.deviceId}:${member}`);
const memberRows = uw.rolloutMembers(livePlan, frozen, new Set()).map(({ entry: e, member }) => (member === "planned"
  ? { deviceId: e.deviceId, state: "back", label: "On v3.0.0", pause: null }
  : uw.keepRow({ node: node(), layers: layersOf(ON_OLD), snapshot: snapshotOf(), deviceId: e.deviceId, target: T, sent: null,
    waitedMs: 0, skipped: member === "skipped", outside: member === "outside" })));
out.rollout = {
  frozen: frozen.map((e) => e.deviceId),
  isFrozen: Object.isFrozen(frozen) && Object.isFrozen(frozen[0]),
  unfrozen: uw.rolloutMembers(livePlan, null, new Set(["dev-p-b"])).map(({ entry: e, member }) => `${e.deviceId}:${member}`),
  // p-a enrolled after the confirmation: outside. Skipped later: skipped.
  members: members([]),
  skippedLater: members(["dev-p-c"]),
  outsideSkipped: members(["dev-p-a"]),
  states: memberRows.map((value) => value.state),
  outsideLabel: memberRows[2].label,
  next: uw.nextReboot(memberRows),
  count: uw.keepCount(memberRows),
  step: uw.journeyStep({ releases: readOf({ on: "v2.0.0" }), rows: memberRows },
    { tag: "v2.0.0" }, held({ rolling: true })).step,
};
console.log(JSON.stringify(out));
"""


_BUNDLED = {}


def _run():
    """The script's answer, on updateWall.js bundled once by the console's esbuild."""
    if "out" not in _BUNDLED:
        _require_node()
        _require_esbuild()
        folder = Path(tempfile.mkdtemp(prefix="update-wall-"))
        entry = folder / "entry.js"
        entry.write_text(f'export * as uw from "{SRC / "updateWall.js"}";\n')
        bundle = folder / "entry.mjs"
        subprocess.run([str(ESBUILD), str(entry), "--bundle", "--format=esm", "--platform=node", f"--outfile={bundle}",
                        "--log-level=error"], check=True, timeout=60)
        result = subprocess.run(["node", "--input-type=module", "-e", SCRIPT, "--", bundle.as_uri(), OLD_APP, NEW_APP],
                                capture_output=True, text=True, timeout=30, check=True)
        _BUNDLED["out"] = json.loads(result.stdout)
    return _BUNDLED["out"]


def test_every_row_of_the_step_table_derives_from_the_reads():
    """Mutation probe: bring back a Try step (a tried Player reads `staging`) -> the table differs."""
    steps = _run()["steps"]
    assert steps == {
        "reading": "reading", "noRelease": "no_release", "rejected": "rejected", "choose": "choose",
        "chooseOnePlayerOn": "choose", "pausedOnOpen": "paused", "keeping": "keeping", "doneKept": "done",
        "selectionLost": "choose",
    }
    target = _run()["target"]
    assert target == {**target, "deployable": True, "app": NEW_APP, "baseIdentifies": False}
    assert set(target) == {"release", "deployable", "app", "baseIdentifies"}


SCOPE = ("Every Node Central knows starts this release from its next start on. A Node that enrols later starts "
         "the newest ready release until it is given one.")


def test_put_on_the_wall_is_one_confirmation_naming_the_reboot_cost():
    put = _run()["put"]
    assert put["open"]["title"] == "Put release v2.0.0 on the wall?"
    assert put["open"]["lines"][:2] == ["Base v1.0.0 · app 222222…", SCOPE]
    assert put["open"]["lines"][-1] == "These are the Nodes this console knows; this page reboots them in this order:"
    assert put["open"]["after"] == [
        "Then this page reboots these Nodes one at a time, each after the previous one is back. Each Frame a "
        "Node feeds is blank while it reboots. Keep this tab open: hiding or closing it pauses the update.",
        "Ready: Central has every file of v2.0.0."]
    assert put["open"]["confirmLabel"] == "Put it on the wall and reboot"
    assert put["openDownloading"]["after"][1:] == [
        "Downloading: Central still has 1.5 GB of v2.0.0 to download; a Node that starts it before then waits "
        "for the download.", "The first reboot waits until Central has downloaded it."]
    assert put["wait"] == [None, "Waiting for Central to download v2.0.0: 1.5 GB left",
                           "Waiting: Central could not download v2.0.0 (cache disk full)", None]
    assert put["rejectedTarget"]["deployable"] is False


def test_the_keep_plan_lists_the_nodes_by_name_and_skips_retired():
    assert _run()["plan"] == [["dev-p-a", "Hall Node"], ["dev-p-b", "Kitchen Node"], ["dev-p-c", "Stairs Node"]]


def test_the_frames_that_are_available_are_centrals_words_and_none_without_homes_read():
    assert _run()["available"] == {
        "all": ["kitchen", "hall"], "each": [["kitchen", "hall"], ["kitchen", "hall"], ["hall"], ["hall"], ["hall"]],
        "homeFailed": [], "homeUnread": [], "unread": []}
    assert _run()["stated"] == {"read": "v3.0.0", "other": None, "away": None, "none": None}


BACK = "On v3.0.0 · Player running"


def test_every_row_of_the_keep_table_says_what_the_node_stated():
    """Mutation probes: the next reboot ignores the Player's word, `available` or `boot`; a Frame that was
    not available before is waited for; the version is compared with the release's tag, not its base's."""
    rows = _run()["rows"]
    assert {name: (row["state"], row["label"]) for name, row in rows.items()} == {
        "reading": ("reading", "Reading this Node…"), "readingLayers": ("reading", "Reading this Node…"),
        "readFailed": ("cannot_reboot", "Cannot reboot: no current node record for this box"),
        "skipped": ("skipped", "Skipped"),
        "outside": ("not_in_rollout", "Not in this update: no confirmation named it, so this page never reboots it"),
        "waiting": ("waiting", "Waiting · on v1.0.0"),
        "waitingUntold": ("waiting", "Waiting · its version cannot be told; this page reboots it to make sure"),
        "waitingShared": ("waiting", "Waiting · on v1.0.0, which another release has too; this page reboots it to make sure"),
        "waitingSharedOther": ("waiting", "Waiting · on v0.9.0"),
        "onItAlready": ("back", BACK),
        "onItStarting": ("coming_back", "On v3.0.0 · its Player is starting up"),
        "onItGettingReady": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen"),
        "onItHomeFailed": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen, Frame Hall"),
        "onItNotShowing": ("back", BACK),
        "onItStalled": ("not_back", "Not back after 10 minutes: its Player is starting up"),
        "onItStopped": ("waiting", "Waiting · on v3.0.0, and its Player has stopped; this page reboots it"),
        "rebootingUnlisted": ("rebooting", "Rebooting: Central has not listed it yet"),
        "rebootingListed": ("rebooting", "Rebooting: Asked"),
        "rebootingNotDelivered": ("rebooting", "The Node did not answer"),
        "rebootingNotPossible": ("rebooting", "The Node could not reboot"),
        "rebootingLate": ("rebooting", "Rebooting: Has not come back"),
        "rebootingAnothersDone": ("rebooting", "Rebooting: Central has not listed it yet"),
        "rebootingStalled": ("not_back", "Not back after 10 minutes: it has not started again"),
        "rebootingOutstanding": ("rebooting", rows["rebootingOutstanding"]["label"]),
        "back": ("back", BACK + " · its Frames are back"), "backThenRebooted": ("back", BACK + " · its Frames are back"),
        "backShared": ("back", "On v2.0.0 · Player running · its Frames are back"),
        "backNoFrames": ("back", BACK), "backOneWasDark": ("back", BACK + " · its Frames are back"),
        "backResting": ("back", BACK + " · its Frames are back"), "backFromOlder": ("back", BACK + " · its Frames are back"),
        "staleRead": ("coming_back", "Started again · its version is not stated yet"),
        "versionUntold": ("coming_back", "Started again · its version is not stated yet"),
        "versionUnread": ("coming_back", "Started again · its version is not stated yet"),
        "starting": ("coming_back", "On v3.0.0 · its Player is starting up"),
        "playerUntold": ("coming_back", "On v3.0.0 · its Player cannot be told yet"),
        "waitingForBoth": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen, Frame Hall"),
        "waitingForOne": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen"),
        "waitingHomeFailed": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen, Frame Hall"),
        "waitingAt599": ("coming_back", "On v3.0.0 · waiting for Frame Kitchen"),
        "otherVersion": ("not_back", "It started v1.0.0, not v3.0.0"),
        "playerStopped": ("not_back", "On v3.0.0, and its Player has stopped"),
        "playerSilent": ("not_back", "On v3.0.0, and its Player is not responding"),
        "stalledVersion": ("not_back", "Not back after 10 minutes: its version is not stated yet"),
        "stalledPlayer": ("not_back", "Not back after 10 minutes: its Player is starting up"),
        "stalledFrames": ("not_back", "Not back after 10 minutes: waiting for Frame Kitchen"),
    }
    # What pauses: a Node that is not back, and this page's own reboot that failed. Nothing else does.
    paused = {name: row["pause"] for name, row in rows.items() if row["pause"] is not None}
    assert paused == {name: row["label"] for name, row in rows.items()
                      if row["state"] == "not_back" or name in ("rebootingNotDelivered", "rebootingNotPossible")}


def test_a_row_on_the_release_says_what_the_node_stated():
    evidence = _run()["evidence"]
    assert {name: None if each is None else (each["kind"], each["value"]) for name, each in evidence.items()} == {
        "back": ("set", "It states version v3.0.0, on another start than before this page's reboot, and its Player running. "
                        "Each Frame that was available before is available again."),
        "onItAlready": ("set", "It states version v3.0.0, and its Player running. This page did not reboot it, and none of its "
                               "Frames is getting ready."),
        "stalled": ("set", "It states version v3.0.0, on another start than before this page's reboot."),
        "waiting": None}


def test_the_stated_version_counts_only_when_it_identifies_the_target():
    """Mutation probe: drop the shared-base check -> `shared` reads True, fails."""
    assert _run()["identifies"] == {"identified": True, "shared": False, "noBase": False, "prerelease": True,
                                    "prereleasePrevious": False}


def test_a_selected_target_with_an_unread_plan_reads_reading_never_done():
    assert _run()["unreadPlan"] == "reading"


def test_next_reboot_holds_while_any_earlier_row_is_unsettled():
    out = _run()
    assert out["next"] == {
        "first": "dev-0", "afterBack": "dev-1", "afterSkipped": "dev-2", "heldByRebooting": None,
        "heldByComingBack": None, "heldByNotBack": None, "heldByCannot": None, "heldByReading": None,
        "none": None,
    }
    assert out["pause"] == {"stall": {"deviceId": "dev-1", "reason": "stalled"},
                            "cannot": {"deviceId": "dev-0", "reason": "Cannot reboot: no session"},
                            "none": None}
    assert out["count"] == "1 of 3 Nodes on this release"


# Any Central route, or any way of reaching one: the journey writes only through the verbs'
# send functions, which stay the only callers of their routes (their own source-scan tests).
_ROUTE = re.compile(r"/v[12]/|apiWrite|fetch\(|/reboots|/boot-policy|/deployments"
                    r"|/install|installOnPlayer|setWallVersion")


def test_the_journey_modules_name_no_route():
    for name in ("updateWall.js", "UpdateWallPage.jsx"):
        source = (SRC / name).read_text()
        assert _ROUTE.search(source) is None, f"{name} names a route: {_ROUTE.search(source).group()}"
    # Positive control: the pattern does find the verbs' own routes in their homes.
    assert _ROUTE.search((SRC / "fleetCommands.js").read_text()) is not None
    page = (SRC / "UpdateWallPage.jsx").read_text()
    for send in ("sendWallVersion(", "sendReboot("):
        assert send in page, send
    # The app steps are gone (S4c-2a-iii): no Stage, no qualification, no Try.
    for gone in ("sendStage", "QualifiedFallback", "StageApp", "Try on one Frame", "Back out"):
        assert gone not in page, gone


def test_only_the_frozen_rollout_is_rebooted_a_later_node_is_not_in_it():
    rollout = _run()["rollout"]
    assert rollout["frozen"] == ["dev-p-b", "dev-p-c"] and rollout["isFrozen"] is True
    assert rollout["unfrozen"] == ["dev-p-a:planned", "dev-p-b:skipped", "dev-p-c:planned"]
    assert rollout["members"] == ["dev-p-b:planned", "dev-p-c:planned", "dev-p-a:outside"]
    assert rollout["skippedLater"] == ["dev-p-b:planned", "dev-p-c:skipped", "dev-p-a:outside"]
    assert rollout["outsideSkipped"] == ["dev-p-b:planned", "dev-p-c:planned", "dev-p-a:skipped"]
    assert rollout["states"] == ["back", "back", "not_in_rollout"]
    assert rollout["outsideLabel"] == "Not in this update: no confirmation named it, so this page never reboots it"
    assert rollout["next"] is None
    assert rollout["count"] == "2 of 2 Nodes on this release"
    assert rollout["step"] == "done"


def _said(module):
    """The text of `module` a person can read: its quoted strings, its templates (their holes apart) and
    the text of its markup."""
    code = re.sub(r"/\*.*?\*/", "", module.read_text(), flags=re.S)
    code = re.sub(r"(?m)(^|\s)//.*$", "", code)
    code = re.sub(r'(?m)^(?:import|export)\b[^;]*?\bfrom "[^"]*";', "", code)
    texts = [*re.findall(r'"([^"\n]*)"', code), *(re.sub(r"\$\{[^}]*\}", "", each) for each in re.findall(r"`([^`]*)`", code)),
             *re.findall(r">([^<>{}]+)<", code)]
    return [text for text in texts if " " in text.strip() or text[:1].isupper()]


OLD_NAMES = re.compile(r"\bPis?\b|[Pp]hoto app|[Rr]ejoin|[Rr]eadiness|\b[Bb]oots?\b|\bbooted\b|\bPlayers?\b")
# "Player" here is the program on the Node, as its layer says it.
PROGRAM = re.compile(r"\b(?:[Ii]ts Player|Player running|preparing the Player)\b")
# Modules these pages reach for their rules, whose sentences are other pages' (Home's, the Frame's, a Node's)
# and whose equipment writes these pages never send.
OTHERS_WORDS = {"domain/frame-status.ts", "facts.js", "health.js", "players.js", "equipmentApi.js"}


def test_no_sentence_of_update_the_wall_or_releases_uses_the_old_names():
    """Not only at rest: every string of every module the two pages reach (refusals, failures, dialogs).
    Mutation probe: "Player that boots" again in `readinessLine` -> fails."""
    root = SRC.resolve()
    said = {module.resolve().relative_to(root).as_posix(): _said(module) for module in _imported(["UpdateWallPage.jsx", "ReleasesPage.jsx"])}
    assert {"updateWall.js", "releases.js", "domain/releases/model.ts", "domain/reboot.ts", "fleetCommands.js"} <= set(said)
    assert sum(len(texts) for name, texts in said.items() if name not in OTHERS_WORDS) > 80
    assert [(name, text) for name, texts in said.items() if name not in OTHERS_WORDS for text in texts
            if OLD_NAMES.search(PROGRAM.sub("", text))] == []


def test_a_node_that_went_back_pauses_the_update_and_says_why():
    label = ("Back on v1.0.0: v3.0.0 did not come up: its Player was not running. Skip it, or install a version on it "
             "from Releases")
    assert _run()["wentBack"] == {"row": {"state": "not_back", "label": label, "pause": label}, "skipped": "skipped",
                               "none": [None, None, None]}
