import { appHandle, fact, words } from "./facts.js";
import { rebootOffer, rebootTarget } from "./fleetCommands.js";
import { frameStatusIn, piReports } from "./domain/frame-status.ts";
import { servedNode } from "./domain/hosts-read.ts";
import { newestReboot, rebootFailure, rebootNamed, rebootWords } from "./domain/reboot.ts";
import { outputStates } from "./health.js";
import { nodeName, playersByDevice } from "./players.js";
import { bootsNext, deployable, downloadSize, readinessLine, wallOn, wentBackWords } from "./domain/releases/model";
import { WALL_SCOPE } from "./releases.js";

/**
 * Update the wall (console DDD Part E §25a, beads NU1 and B8): the guided journey "put this
 * release on the wall, safely, and be able to back out", as pure functions from Central's reads
 * and the operator's choices to the step shown, the one Put-on-the-wall confirmation, the Keep
 * plan and each Node's row. Central ingests and downloads every release by itself, so there
 * is no "get it" step: a release row already says whether it may be put on and its readiness.
 * Central keeps a version per Node (Q2 A, 2026-10-16): Put on the wall gives every Node the
 * release as its version (one PUT, no reboot), then this page reboots them one at a time; Undo
 * puts the version they all started before back.
 *
 * NO CENTRAL STATE, NO VERB. The journey is a client of the verbs' homes: every write goes
 * through its verb's one send function (`sendWallVersion`, `sendReboot`), each judging its own
 * rule on its hook's newest read. This module and the page name no route (a source-scan test
 * holds it). Its one rule of its own is `nextReboot`: one reboot in flight, the previous Node
 * back or skipped.
 *
 * PROGRESS IS DERIVED. The URL holds only the operator's choices (target release, skipped
 * Nodes); the step is re-derived from the reads on every render, so a reload or a second tab
 * shows the same step. Page memory holds only what Central cannot serve: whether rolling is
 * running, what each Node was when its reboot was sent (`SentReboot`), and the FROZEN ROLLOUT: the
 * Nodes a confirmation named, in order (`freezeRollout`). Rolling reboots only those; a Node that
 * appears later is not in this update and never rebooted, and no rolling starts without a
 * confirmation that named its Nodes (a reload forgets the frozen list, so Resume names them again).
 *
 * A NODE IS BACK BY WHAT IT STATES (decision 0038), never by a judgement of this page: its layers as
 * Central serves them say its version, on another start than when the reboot was sent (counters,
 * never clocks: a read from before the reboot cannot count), and its Player running; and each of its
 * Frames that Central read as available then is available again. A Node states its base's tag, so
 * that is what the target's is compared with (`Target.release.base_tag`). One this page did not reboot
 * is recognised by its version only when that identifies the target (`baseIdentifiesTarget`); else
 * it is rebooted to make sure. Every wait is the page's own monotonic time.
 *
 * @typedef {"reading"|"no_release"|"rejected"|"choose"|"keeping"|"paused"|"done"} StepName
 * @typedef {{release: import("./generated/contract").ReleaseView, deployable: boolean,
 *            app: string|null, baseIdentifies: boolean}} Target
 *   `deployable`: false when Central refused the release's upload (`release.problem` says why);
 *   `baseIdentifies`: `baseIdentifiesTarget` on the read the target came from
 * @typedef {{step: StepName, target?: Target}} Step
 * @typedef {{deviceId: string, name: string,
 *            frames: Array<{frameId: string, outputId: string}>}} PlanEntry
 * @typedef {{request: import("./fleetCommands.js").FrozenRebootRequest, atMs: number,
 *            boot: string|null, available: ReadonlyArray<string>,
 *            reboot: import("./generated/contract").NodeRebootView|null}} SentReboot
 *   a reboot this page sent in this rollout and the page's monotonic time it was sent at; `boot`: the
 *   start the Node stated then; `available`: its Frames that were available then (`availableFrames`);
 *   `reboot`: the reboot itself as Central last served it, kept because Central serves a Node's
 *   newest only
 * @typedef {"reading"|"waiting"|"rebooting"|"coming_back"|"back"|"not_back"
 *           |"cannot_reboot"|"skipped"|"not_in_rollout"} RowName
 * @typedef {{entry: PlanEntry, member: "planned"|"skipped"|"outside"}} RolloutMember
 *   `planned`: the rollout reboots it; `skipped`: the operator skipped it; `outside`: no
 *   confirmation named it (it appeared after the rollout was frozen)
 * @typedef {{deviceId: string, state: RowName, label: string, pause: string|null,
 *            evidence?: import("./facts.js").Fact}} RowState
 *   `evidence`: what the Node stated behind a back, coming back or not back row
 *   `pause`: why rolling must stop on this row
 */

/** Rebooting or coming back for this long (the page's own monotonic time) reads Not back. */
export const KEEP_WAIT_MS = 10 * 60 * 1000;

// Rows that hold no reboot and need none: the rollout moves past them.
const SETTLED = new Set(["back", "skipped", "not_in_rollout"]);

/**
 * Whether the target's base identifies the target (§25a Keep table): it has a base, and no other
 * release a Node may run carries the same base. Only then does the version a Node states say which
 * release it runs. Central lists pre-releases too, so only rows a Node may
 * run count: a deployable stable release, and whatever a Node starts next or started before. Pure,
 * on the release read, so a reload derives the same.
 *
 * @param {import("./generated/contract").ReleasesView|null} read the release read
 * @param {{release: {version: string, base_tag: string|null}}} target
 * @returns {boolean}
 */
export function baseIdentifiesTarget(read, target) {
  const base = target.release.base_tag;
  if (base == null || read == null) return false;
  const chosen = new Set(read.players.flatMap((player) => [bootsNext(player, read), player.previous])
    .filter((version) => version != null));
  const rows = read.releases.filter((row) => deployable(row) && (row.stable || chosen.has(row.version)));
  return !rows.some((row) => row.base_tag === base && row.version !== target.release.version);
}

/**
 * The release the journey puts on the wall, from the release read; null when Central lists no
 * such version.
 *
 * @param {import("./generated/contract").ReleasesView|null} read the release read
 * @param {string} version
 * @returns {Target|null}
 */
export function journeyTarget(read, version) {
  const release = (read?.releases ?? []).find((row) => row.version === version);
  if (release === undefined) return null;
  return Object.freeze({ release, deployable: deployable(release), app: release.app_environment_sha256 ?? null,
    baseIdentifies: deployable(release) && baseIdentifiesTarget(read, { release }) });
}

/** What a version change alone (Undo) says: no reboot. */
export const SELECT_ALONE = "No Node is rebooted; each gets it at its next start.";
/** The reboot plan's cost, said before anything is sent. */
export const PUT_REBOOTS = "Then this page reboots these Nodes one at a time, each after the previous one "
  + "is back. Each Frame a Node feeds is blank while it reboots. Keep this tab open: hiding or closing it "
  + "pauses the update.";

/**
 * Whether the first reboot must wait for Central's download (§6.5): Central serves the target
 * as not Ready. Unserved readiness does not wait (Central's own
 * read-through still serves a boot), and the confirmation says it was not served.
 *
 * @param {Target} target
 * @returns {string|null} the waiting words, or null
 */
export function downloadWait(target) {
  const { readiness, version: tag, missing_bytes: missing, readiness_reason: reason } = target.release;
  if (readiness == null || readiness === "ready") return null;
  if (readiness === "failed") return `Waiting: Central could not download ${tag} (${words(reason)})`;
  return readiness === "downloading" ? `Waiting for Central to download ${tag}: ${downloadSize(missing)} left`
    : `Waiting for Central to download ${tag}`;
}

/**
 * The ONE confirmation of "Put vX on the wall" (§6.5, R7): what the release carries, that every
 * Node starts it from its next start on (WALL_SCOPE), the Nodes the page will reboot (the page
 * renders the frozen plan between `lines` and `after`), the reboot cost, and the readiness line.
 *
 * @param {Target} target
 * @returns {{title: string, lines: string[], after: string[], confirmLabel: string}}
 */
export function putConfirmation(target) {
  const { version, base_tag: base } = target.release;
  const wait = downloadWait(target);
  return {
    title: `Put release ${version} on the wall?`,
    lines: [`Base ${base} · ${target.app === null ? "no app" : `app ${appHandle(target.app)}`}`, WALL_SCOPE,
      "These are the Nodes this console knows; this page reboots them in this order:"],
    after: [PUT_REBOOTS, readinessLine(target.release),
      ...(wait === null ? [] : ["The first reboot waits until Central has downloaded it."])],
    confirmLabel: "Put it on the wall and reboot",
  };
}

/**
 * The journey's step (§25a step table), from the newest reads and the operator's choice.
 *
 * @param {{releases: object|null, rows: RowState[]|null}} reads
 *   `rows`: the Keep rows while the target is selected (null until the snapshot the plan comes
 *   from is read; an empty array is a read plan of none)
 * @param {{tag: string}} choices `tag`: the release's version
 * @param {{rolling: boolean}} held
 * @returns {Step}
 */
export function journeyStep(reads, choices, held) {
  const read = reads.releases;
  if (read == null) return { step: "reading" };
  const target = journeyTarget(read, choices.tag);
  if (target === null) return { step: "no_release" };
  if (!target.deployable) return { step: "rejected", target };
  if (!wallOn(read, target.release.version)) return { step: "choose", target };
  // No rows yet (the snapshot is unread): no completion is claimed from no reads.
  const rows = reads.rows;
  if (rows == null) return { step: "reading", target };
  if (rows.every((row) => SETTLED.has(row.state))) return { step: "done", target };
  return { step: held.rolling ? "keeping" : "paused", target };
}

/**
 * The Nodes a Put on the wall reboots, in order (§25a): the Nodes this console knows (not retired,
 * enrolled with a device), by name.
 *
 * @param {object|null} snapshot
 * @param {{devices?: Map<string, object>}|null} bootFacts
 * @returns {PlanEntry[]}
 */
export function keepPlan(snapshot, bootFacts) {
  return playersByDevice(snapshot, bootFacts)
    .filter((row) => row.player !== null && row.standing !== "retired")
    .map((row) => ({ deviceId: row.deviceId, name: nodeName(row.deviceId, row.serial), frames: row.frames }))
    .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

/**
 * The rollout a confirmation names (§25a): the plan's Nodes the operator did not skip, in
 * plan order. Frozen when the operator confirms; rolling reboots only these.
 *
 * @param {PlanEntry[]} plan
 * @param {Set<string>} skipped
 * @returns {ReadonlyArray<PlanEntry>}
 */
export function freezeRollout(plan, skipped) {
  return Object.freeze(plan.filter((entry) => !skipped.has(entry.deviceId)).map((entry) => Object.freeze({ ...entry })));
}

/**
 * Every Node the Keep rows show, in reboot order (§25a). Before any rollout is frozen, the
 * live plan (planned or skipped). Once frozen, the frozen Nodes first, in their frozen order
 * (skipped if the operator has skipped one since), then every other Node of the live plan:
 * skipped, or outside the rollout, so a Node that enrolled after the confirmation is never
 * rebooted.
 *
 * @param {PlanEntry[]} plan the live plan
 * @param {ReadonlyArray<PlanEntry>|null} frozen
 * @param {Set<string>} skipped
 * @returns {RolloutMember[]}
 */
export function rolloutMembers(plan, frozen, skipped) {
  const member = (entry, inside) => ({ entry, member: skipped.has(entry.deviceId) ? "skipped" : inside ? "planned" : "outside" });
  if (frozen === null) return plan.map((entry) => member(entry, true));
  const ids = new Set(frozen.map((entry) => entry.deviceId));
  return [...frozen.map((entry) => member(entry, true)),
    ...plan.filter((entry) => !ids.has(entry.deviceId)).map((entry) => member(entry, false))];
}

/** The Frames this Node feeds, from the snapshot. */
function fedFrames(snapshot, deviceId) {
  return outputStates(snapshot, deviceId).filter((output) => output.state === "bound").map((output) => output.frameId);
}

const homeRead = (snapshot) => snapshot?.home != null && snapshot.homeFailed !== true;

/**
 * This Node's Frames that are available now: Showing, Resting or Needs a look (frame-status.ts
 * `piReports`), and none while Home's read failed.
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @returns {string[]}
 */
export function availableFrames(snapshot, deviceId) {
  return homeRead(snapshot) ? fedFrames(snapshot, deviceId).filter((frameId) => piReports(frameStatusIn(snapshot, frameId))) : [];
}

/**
 * The Node's layers as Central now serves them; null while the hosts read is away or does not list it.
 *
 * @param {import("./domain/hosts-read.ts").HostsRead|null} hosts the shell's fleet host read
 * @param {string} deviceId
 * @returns {import("./generated/contract").NodeLayersView|null}
 */
export function statedLayers(hosts, deviceId) {
  return hosts === null || hosts.failed ? null : servedNode(hosts.read, deviceId)?.layers ?? null;
}

/** "Kitchen, Hall": Frames by their names. */
function frameNames(snapshot, frameIds) {
  const names = new Map((snapshot?.inventory?.frames ?? []).map((frame) => [frame.id, frame.name]));
  return frameIds.map((frameId) => names.get(frameId) || `Frame ${frameId}`).join(", ");
}

/** The Frames a Node on the release is still waited for: those available when its reboot was sent, or, for
 * one this page did not reboot, those getting ready (every one while Home's read cannot say). */
function awaitedFrames(snapshot, deviceId, sent) {
  if (sent !== null) {
    const available = new Set(availableFrames(snapshot, deviceId));
    return sent.available.filter((frameId) => !available.has(frameId));
  }
  return fedFrames(snapshot, deviceId).filter((frameId) =>
    !homeRead(snapshot) || frameStatusIn(snapshot, frameId)?.word === "getting-ready");
}

// The Player's words that end the wait for it at once: nothing brings it back by itself.
const PLAYER_DOWN = Object.freeze({ stopped: "its Player has stopped", not_responding: "its Player is not responding" });

const row = (deviceId, state, label, extra = {}) => Object.freeze({ deviceId, state, label, pause: null, ...extra });

/** A row that stops the rollout on its own words. */
const paused = (deviceId, state, label, extra = {}) => row(deviceId, state, label, { pause: label, ...extra });

/**
 * One Node's Keep row (§25a Keep table), from its newest node read (its reboot), its layers, the
 * snapshot (its Frames), the target and the reboot this page sent it in this rollout.
 *
 * @param {{node: import("./nodeRead.js").NodeDevice, layers: import("./generated/contract").NodeLayersView|null,
 *          snapshot: object|null, deviceId: string, target: Target, sent: SentReboot|null, waitedMs: number,
 *          skipped: boolean, outside?: boolean,
 *          wentBack?: {on: string, from: NonNullable<import("./generated/contract").PlayerVersionView["went_back"]>}|null}} input
 *   `wentBack`: `wentBackFrom` the target
 *   `layers`: `statedLayers` of the shell's fleet host read
 *   `outside`: the Node is not in the frozen rollout (`rolloutMembers`), so no reboot is
 *   ever judged for it
 *   `waitedMs`: the page's monotonic time since `sent`, or, without one, since rolling began
 *   (0 while not rolling), so a Node already on the release that never comes back stalls too
 * @returns {RowState}
 */
export function keepRow({ node, layers, snapshot, deviceId, target, sent, waitedMs, skipped, outside = false,
  wentBack = null }) {
  if (skipped) return row(deviceId, "skipped", "Skipped");
  if (outside) {
    return row(deviceId, "not_in_rollout", "Not in this update: no confirmation named it, so this page never reboots it");
  }
  if (wentBack !== null) {
    return paused(deviceId, "not_back", `Back on ${wentBack.on}: ${wentBackWords(wentBack.from)} Skip it, or install a version on it from Releases`);
  }
  if (node?.read == null) {
    if (node?.error == null) return row(deviceId, "reading", "Reading this Node…");
    return row(deviceId, "cannot_reboot", `Cannot reboot: ${rebootTarget(node).reason}`);
  }
  if (sent !== null) {
    // Over when Central says this page's own reboot is done (central/fleet/pi_reboot.py).
    const own = rebootNamed(node.read, sent.request.body.command_id) ?? sent.reboot;
    const failure = own === null ? null : rebootFailure(own);
    if (failure !== null) return paused(deviceId, "rebooting", failure);
    return own?.state === "done" ? afterStart({ layers, snapshot, deviceId, target, sent, waitedMs })
      : waitedMs >= KEEP_WAIT_MS ? notBack(deviceId, "it has not started again")
        : row(deviceId, "rebooting", `Rebooting: ${own === null ? "Central has not listed it yet" : rebootWords(own)}`);
  }
  if (layers === null) return row(deviceId, "reading", "Reading this Node…");
  const { version } = layers.node;
  const onIt = version !== null && version === target.release.base_tag;
  const down = PLAYER_DOWN[layers.player.state];
  // On the release already. A Player that is down there comes back by a reboot, as it does on any other version.
  if (onIt && target.baseIdentifies && down === undefined) {
    return afterStart({ layers, snapshot, deviceId, target, sent, waitedMs });
  }
  const reboot = rebootTarget(node);
  if (!reboot.available) return row(deviceId, "cannot_reboot", `Cannot reboot: ${reboot.reason}`);
  const offer = rebootOffer(reboot, newestReboot(node.read), node.readAt, null);
  if (offer.offer !== "new") return row(deviceId, "rebooting", `Rebooting: ${offer.reason}`);
  return row(deviceId, "waiting", `Waiting · ${version === null ? "its version cannot be told; this page reboots it to make sure"
    : !onIt ? `on ${version}`
      : target.baseIdentifies ? `on ${target.release.version}, and ${down}; this page reboots it`
        : `on ${version}, which another release has too; this page reboots it to make sure`}`);
}

/**
 * The version a Node is back on, when it went back from the target because that did not come up
 * (decision 0053); null when it did not.
 *
 * @param {import("./generated/contract").ReleasesView|null} read
 * @param {string} deviceId
 * @param {string} version the target's
 */
export function wentBackFrom(read, deviceId, version) {
  const player = read?.players.find((each) => each.device_id === deviceId);
  return player?.went_back?.version === version ? { on: player.version ?? "an earlier version", from: player.went_back } : null;
}

/** Ten minutes without coming back: what is missing. */
const notBack = (deviceId, missing, extra) => paused(deviceId, "not_back", `Not back after 10 minutes: ${missing}`, extra);

/** The row of a Node on its new start (`sent`), or of one already on the release: back when it states the
 * version, its Player runs and its awaited Frames are available; else what is missing. */
function afterStart({ layers, snapshot, deviceId, target, sent, waitedMs }) {
  const { version: release, base_tag: base } = target.release;
  const on = `On ${release}`;
  const stated = layers?.node.version ?? null;
  const player = layers?.player.state;
  const awaited = awaitedFrames(snapshot, deviceId, sent);
  // A read from before the reboot still names the start it was sent on: nothing it says counts.
  const started = sent === null || (layers !== null && layers.node.boot !== null && layers.node.boot !== sent.boot);
  if (!started || stated === null) {
    const missing = "its version is not stated yet";
    return waitedMs >= KEEP_WAIT_MS ? notBack(deviceId, missing) : row(deviceId, "coming_back", `Started again · ${missing}`);
  }
  if (stated !== base) return paused(deviceId, "not_back", `It started ${stated}, not ${release}`);
  if (Object.hasOwn(PLAYER_DOWN, player)) return paused(deviceId, "not_back", `${on}, and ${PLAYER_DOWN[player]}`);
  // What the Node stated, as Central recorded it: nothing this page worked out.
  const evidence = (more) => ({ evidence: fact({ kind: "set", value: `It states version ${stated}${
    sent === null ? "" : ", on another start than before this page's reboot"}${more}.` }) });
  const missing = player === "starting_up" ? "its Player is starting up"
    : player !== "running" ? "its Player cannot be told yet"
      : awaited.length > 0 ? `waiting for ${frameNames(snapshot, awaited)}` : null;
  if (missing === null) {
    return row(deviceId, "back", `${on} · Player running${sent !== null && sent.available.length > 0 ? " · its Frames are back" : ""}`,
      evidence(`, and its Player running. ${sent === null ? "This page did not reboot it, and none of its Frames is getting ready"
        : sent.available.length > 0 ? "Each Frame that was available before is available again" : "None of its Frames was available before"}`));
  }
  return waitedMs >= KEEP_WAIT_MS ? notBack(deviceId, missing, evidence(""))
    : row(deviceId, "coming_back", `${on} · ${missing}`, evidence(""));
}

/**
 * The next Node to reboot, or null: the first row not back, skipped or outside this update, only when
 * it is Waiting. A row rebooting, coming back or paused ahead of it holds the rollout, so at most one
 * reboot this page sends is ever in flight.
 *
 * @param {RowState[]} rows in plan order
 * @returns {string|null}
 */
export function nextReboot(rows) {
  for (const entry of rows) {
    if (SETTLED.has(entry.state)) continue;
    return entry.state === "waiting" ? entry.deviceId : null;
  }
  return null;
}

/**
 * Why rolling must pause on the newest rows, or null: the first unsettled row's own pause, or
 * its reason when it cannot be rebooted.
 *
 * @param {RowState[]} rows
 * @returns {{deviceId: string, reason: string}|null}
 */
export function keepPause(rows) {
  const first = rows.find((entry) => !SETTLED.has(entry.state));
  if (first === undefined) return null;
  if (first.pause !== null) return { deviceId: first.deviceId, reason: first.pause };
  if (first.state === "cannot_reboot") return { deviceId: first.deviceId, reason: first.label };
  return null;
}

/**
 * "n of m Nodes on this release" (§25a Paused): the rows that are back, of every row in the rollout
 * (a Node not in this update is not counted).
 */
export function keepCount(rows) {
  const counted = rows.filter((entry) => entry.state !== "not_in_rollout");
  return `${counted.filter((entry) => entry.state === "back").length} of ${counted.length} Nodes on this release`;
}

/** Whether a row is settled (back, skipped or not in this update): it holds no reboot. */
export function rowSettled(row) {
  return SETTLED.has(row.state);
}
