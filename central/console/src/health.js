import { fact, factText, LAYER_NAMES, receiptText } from "./facts.js";
import { frameForOutput, isBound, liveRunsFor } from "./join.js";

// The one definition lives with the bound-output join; consumers read it through here.
export { isBound };

/**
 * Equipment standing and a Player's liveness (console pass 2; standing words per
 * docs/operator-console-ddd.md §3): a Player's standing, each Output's state, the bindable set,
 * the one Output wording, and Central's record of its contact with a Player. A FRAME's status is
 * not worked out here or anywhere in the console: Central composes it and serves it on Home's
 * read, and domain/frame-status.ts words it (decision 0036).
 *
 * LIVENESS is Central's record of its contact with a Player on that Player's
 * current authority epoch (`last_report_at`: the read time while its session
 * socket is open, else the socket's close). Enrollment is not contact
 * (`last_seen` is enrollment time). Every age is taken from the
 * inventory's `read_at` — Central's clock, frozen when the snapshot was read — so
 * no browser clock is involved and nothing ticks between reads. The silence
 * threshold is served by Central (`silent_after_seconds`, contracts/liveness.py),
 * never hard-coded here; so is the session socket's keepalive
 * (`socket_keepalive_seconds`), from which the enrollment grace below is derived.
 *
 * Honesty rules: a label states a fact and its age, nothing more; nothing here says "LIVE",
 * "online" or "connected". Comparisons are written `!(age <= limit)` so a missing threshold or
 * read time fails CLOSED (reads as overdue), never open.
 */

/**
 * @typedef {{state: "heard"|"silent"|"awaiting-report", age: number,
 *            overdue: boolean, settling: boolean, label: string}} Liveness
 *   `settling` marks a Player enrolled within the grace (one socket keepalive).
 */

/**
 * "N s" / "N min" / "N h" / "N d" for a non-negative age in seconds: the one age
 * formatting every surface uses (the Showrunner's Runs and Programs included).
 */
export function formatAge(seconds) {
  const whole = Math.floor(seconds);
  if (whole < 60) {
    return `${whole} s`;
  }
  if (whole < 3600) {
    return `${Math.floor(whole / 60)} min`;
  }
  if (whole < 86400) {
    return `${Math.floor(whole / 3600)} h`;
  }
  return `${Math.floor(whole / 86400)} d`;
}

/** "4.1" of "4.1 of 8 GB": decimal gigabytes, one place (the media cache, a release download). */
export function gigabytes(bytes) {
  return `${Number((Number(bytes ?? 0) / 1e9).toFixed(1))}`;
}

/**
 * What something needs and the smaller room there is, in one unit that tells them apart: GB, or MB
 * when the need is under 1 GB or both read the same in GB. In MB the need is rounded up and the room
 * down, so a shortfall never reads as two equal sizes.
 *
 * @param {number} needed bytes
 * @param {number} room bytes, less than `needed`
 * @returns {[string, string]} "221 MB" and "159 MB"
 */
export function shortfall(needed, room) {
  const [needs, has] = [gigabytes(needed), gigabytes(room)];
  return needed >= 1e9 && needs !== has ? [`${needs} GB`, `${has} GB`]
    : [`${Math.ceil(needed / 1e6)} MB`, `${Math.floor(room / 1e6)} MB`];
}

/**
 * The Player app's liveness, aged against the snapshot's `read_at`. Its label is the one
 * `reported` fact of the Player app layer (`livenessFact`), so the Wall, the Frame page,
 * Home, Binding and the Pi page name the same layer in the same words.
 *
 *  - "awaiting-report": enrolled, but no report accepted on its current epoch;
 *    `age` is the time since enrollment and `overdue` is set past the threshold.
 *  - "silent": the last accepted report is older than the threshold.
 *  - "heard": the last accepted report is within the threshold.
 *
 * @param {object|null} snapshot
 * @param {string} playerId
 * @returns {Liveness|null} null when the Player is not in the inventory
 */
export function playerLiveness(snapshot, playerId) {
  const inventory = snapshot?.inventory;
  const player = (inventory?.players ?? []).find((candidate) => candidate.id === playerId);
  if (!player) {
    return null;
  }
  const limit = inventory.silent_after_seconds;
  if (player.last_report_at == null) {
    const age = ageAt(inventory.read_at, player.last_seen);
    return {
      state: "awaiting-report",
      age,
      overdue: !(age <= limit),
      settling: age <= inventory.socket_keepalive_seconds,
      label: Number.isNaN(age)
        ? "Enrolled, no report yet"
        : `Enrolled ${formatAge(age)} ago, no report yet`,
    };
  }
  const age = ageAt(inventory.read_at, player.last_report_at);
  const reported = livenessFact(player, inventory.read_at);
  if (!(age <= limit)) {
    const receipt = receiptText(reported);
    return {
      state: "silent",
      age,
      overdue: true,
      settling: false,
      label: receipt === null ? playerAppSilent() : `${playerAppSilent()} · ${receipt}`,
    };
  }
  return {
    state: "heard",
    age,
    overdue: false,
    settling: false,
    label: factText(reported),
  };
}

/**
 * The tile's word for a silent Player app (the box may still be up: R4, glossary §3). A
 * function, not a constant: facts.js and this module import each other, so LAYER_NAMES is
 * read at call time.
 */
function playerAppSilent() {
  return `${LAYER_NAMES.player_runtime} silent`;
}

/**
 * The Player app's last accepted readiness report as its layer's `reported` fact ("Player app
 * last reported 4 s ago"): the one builder the Wall's liveness and the Pi page's
 * app row both read. Received and read on Central's one clock (`last_report_at`, `read_at`).
 *
 * @param {object} player an inventory Player
 * @param {number|null|undefined} readAt `inventory.read_at`
 * @returns {import("./facts.js").Fact}
 */
export function livenessFact(player, readAt) {
  return fact({ kind: "reported", source: LAYER_NAMES.player_runtime, receipt: "latest",
    receivedAt: player?.last_report_at, readAt, field: "last_report_at" });
}

/**
 * Seconds from `timestamp` to `readAt`; NaN when either is missing, so every
 * comparison against it fails closed and no label prints an age.
 */
export function ageAt(readAt, timestamp) {
  return readAt == null || timestamp == null ? NaN : readAt - timestamp;
}

/**
 * The Panel record at the Player app's last enrollment when no Panel is listed as connected
 * (console DDD §19): the one wording players.js `panelAtEnrollment` uses. `connected=false` is Central's own record, so it may be stale.
 */
export const NO_PANEL_AT_ENROLLMENT =
  "No Panel listed as connected at the Player app's last enrollment (may be stale)";

/** The short form of {@link NO_PANEL_AT_ENROLLMENT}: a plan tile and an Output's state. */
export const NO_PANEL_LISTED = "No Panel listed at the last enrollment";

/** An Output's Panel as the Pi's Display Host reports it, once it does (`reported_at` on the row):
 * now, not at an enrollment (decision 0038). */
export const PANEL_NOW = "Panel connected now";
export const NO_PANEL_NOW = "No Panel connected now";

/**
 * What an Output-interrupted wording ends with when a live Run targets the Frame (R6: the
 * Run is not cancelled). With no live Run it is omitted: the console never claims a Run.
 */
export const RUN_CONTINUES = "the Run continues";

/**
 * What each layer actually reported when Central records an Output loss from it
 * (central/coordination.py `OutputLossLedger`; the owner of each fact kind is fixed in
 * contracts/node_protocol.py `owners`): the App Effect Broker reports an app process
 * exit, which Central applies to every Output linked to that process; Display Host
 * reports one Output's app surface invalidated or withdrawn. Any other served layer gets
 * the neutral wording, never a report it did not make. Each entry follows the layer's name
 * from LAYER_NAMES, read at call time (facts.js and this module import each other).
 */
const LOSS_REPORTS = Object.freeze({
  app_effect_broker: "reported the app process exited",
  display_host: "reported the app surface invalidated or withdrawn",
});

/**
 * The Output interruption of a Frame, from Central's interruption read
 * (`snapshot.outputInterruptions`, the snapshot's `output_interruptions`; design §15-§16):
 * the one function the Pi page's HDMI port rows read.
 *
 * Central serves only unresolved losses that fence the Frame's CURRENT Binding, so a row
 * is matched by Frame id alone and never re-matched to a Binding here. The fact is
 * `derived` (Central's inference from its linked Output-loss record), its basis what the
 * cause layer actually reported (LOSS_REPORTS), its age Central's read time minus
 * Central's record time (R10). With no row this returns null: Central records only the
 * losses it could link, so absence is never worded as "not interrupted".
 *
 * @param {object|null} snapshot
 * @param {string} frameId
 * @returns {{fact: import("./facts.js").Fact, suffix: string|null, label: string, at: number|null}|null}
 *   `suffix` is RUN_CONTINUES when a live Run targets the Frame, else null; `label` is the
 *   full wording: the fact, then " · " and the suffix when there is one; `at` is Central's time
 *   of the loss (`interrupted_at`), null when not served
 */
export function interruptionFor(snapshot, frameId) {
  const row = (snapshot?.outputInterruptions ?? []).find((entry) => entry?.frame_id === frameId);
  if (row === undefined) {
    return null;
  }
  const layer = LAYER_NAMES[row.cause_layer] ?? "An unnamed layer";
  const report = `${layer} ${LOSS_REPORTS[row.cause_layer] ?? "sent the evidence Central linked to this Output"}`;
  const age = ageAt(snapshot?.readAt, row.interrupted_at);
  const recorded = Number.isNaN(age) ? "" : ` · recorded ${formatAge(Math.max(0, age))} ago`;
  const value = fact({ kind: "derived", value: "Output interrupted", basis: `${report}${recorded}` });
  const suffix = liveRunsFor(snapshot?.runtime, frameId).length > 0 ? RUN_CONTINUES : null;
  return { fact: value, suffix, label: suffix === null ? factText(value) : `${factText(value)} · ${suffix}`,
    at: typeof row.interrupted_at === "number" ? row.interrupted_at : null };
}

// --- Equipment standing (slice 2 §4).

/**
 * @typedef {"retired"|"unbound"|"bound"} PlayerState
 * @typedef {"retired"|"bound"|"no-display"|"free"} OutputState
 * @typedef {{state: PlayerState, label: string}} PlayerStanding
 * @typedef {{deviceId: string, outputId: string, state: OutputState,
 *            frameId: string|null, reported: boolean, label: string}} OutputStanding
 *   `reported`: its Panel is Display Host's report, not the enrollment's
 */

/**
 * Whether a Panel is connected on this Output (`observation.connected`: Display Host's report once
 * there is one, else what the Player app listed at its last enrollment). Fails closed: a missing row reads as no Panel.
 *
 * @param {object|null|undefined} output an OutputInventory row
 * @returns {boolean}
 */
export function displayDetected(output) {
  return output?.observation?.connected === true;
}

/** The Player that enrolled on a Node, retired or not: what its standing and its ports' are read
 * from. Everything else asks players.js `playerOfNode`, which leaves a retired one out. */
function enrolledOn(snapshot, deviceId) {
  return (snapshot?.inventory?.players ?? []).find((player) => player.device_id === deviceId) ?? null;
}

/** Players by registration, then id: the one Player order every list uses. */
export function playersInOrder(snapshot) {
  return [...(snapshot?.inventory?.players ?? [])].sort(
    (a, b) =>
      a.registered_at - b.registered_at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
  );
}

/**
 * Each Output of a Node, ordered by output id, with its state (first match):
 * retired (its Player is retired), bound (a Frame is bound to it), no-display
 * (unbound, and no Panel connected: now, by Display Host's report, or at the Player app's last
 * enrollment, where a stale row cannot be told from an empty connector), free.
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @returns {OutputStanding[]}
 */
export function outputStates(snapshot, deviceId) {
  const player = enrolledOn(snapshot, deviceId);
  const outputs = (snapshot?.inventory?.outputs ?? [])
    .filter((output) => output.device_id === deviceId)
    .sort((a, b) => (a.output_id < b.output_id ? -1 : a.output_id > b.output_id ? 1 : 0));
  return outputs.map((output) => {
    const standing = { deviceId, outputId: output.output_id, frameId: null, reported: output.reported_at != null };
    if (player?.retired_at != null) {
      return { ...standing, state: "retired", label: "Retired with its Player" };
    }
    const frame = frameForOutput(snapshot, deviceId, output.output_id);
    if (frame !== null) {
      return { ...standing, state: "bound", frameId: frame.id, label: `Bound to Frame ${frame.id}` };
    }
    if (!displayDetected(output)) {
      return {
        ...standing,
        state: "no-display",
        label: output.reported_at == null ? NO_PANEL_LISTED : NO_PANEL_NOW,
      };
    }
    return { ...standing, state: "free", label: "Free" };
  });
}

/**
 * The standing of the Player on a Node (first match): retired (`retired_at` set), unbound (no
 * Output bound — the store's pending queue), bound (at least one Output bound).
 * The label states the fact in the owner's words: "Retired 3 days ago",
 * "Feeds no Frame · enrolled 16 min ago", "Feeds 1 Frame · HDMI 2 free", "Feeds 2 Frames".
 * Liveness is read separately ({@link playerLiveness}). A box seen only at boot has no Player and
 * so no standing here; players.js calls it "Seen at boot, not enrolled".
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @returns {PlayerStanding|null} null when no Player on it is in the inventory
 */
export function playerStanding(snapshot, deviceId) {
  const player = enrolledOn(snapshot, deviceId);
  if (player === null) {
    return null;
  }
  const readAt = snapshot.inventory.read_at;
  if (player.retired_at != null) {
    const age = ageAt(readAt, player.retired_at);
    return {
      state: "retired",
      label: Number.isNaN(age) ? "Retired" : `Retired ${formatAge(age)} ago`,
    };
  }
  const outputs = outputStates(snapshot, deviceId);
  if (!outputs.some((output) => output.state === "bound")) {
    const age = ageAt(readAt, player.registered_at);
    return {
      state: "unbound",
      label: Number.isNaN(age) ? "Feeds no Frame" : `Feeds no Frame · enrolled ${formatAge(age)} ago`,
    };
  }
  const fed = outputs.filter((output) => output.state === "bound").length;
  const free = outputs.filter((output) => output.state === "free");
  const feeds = `Feeds ${fed} ${fed === 1 ? "Frame" : "Frames"}`;
  return {
    state: "bound",
    label: free.length === 0 ? feeds
      : free.length === 1 ? `${feeds} · ${portName(free[0].outputId)} free`
        : `${feeds} · ${free.length} HDMI ports free`,
  };
}

/**
 * Every Output an operator may bind: `free` Outputs only, Players in
 * registration order, Outputs by id. Bound, no-display and retired Outputs are
 * never offered.
 *
 * @param {object|null} snapshot
 * @returns {OutputStanding[]}
 */
export function bindableOutputs(snapshot) {
  return playersInOrder(snapshot).flatMap((player) =>
    outputStates(snapshot, player.device_id).filter((output) => output.state === "free"),
  );
}

// A handle is this many trailing characters of the serial or device id.
const HANDLE_LENGTH = 6;

/**
 * A box's handle, what Retire asks the person to type: the last six characters of its serial
 * (the box's claim), or of its device id when Central holds no serial for it. Its name
 * (players.js `playerName`) always ends with it.
 *
 * @param {string} deviceId
 * @param {string|null} serial
 * @returns {string}
 */
export function piHandle(deviceId, serial) {
  return (serial || deviceId).slice(-HANDLE_LENGTH);
}

/**
 * {@link piHandle} of a Node, its serial the last one known (boot facts). Without a serial it is a
 * hash suffix and proves nothing physical. Callers capture it when a dialog opens.
 *
 * @param {{devices?: Map<string, object>}|null} bootFacts
 * @param {string} deviceId
 * @returns {string}
 */
export function playerHandle(bootFacts, deviceId) {
  return piHandle(deviceId, playerSerial(bootFacts, deviceId));
}

/**
 * The last known serial of a Node: null without a netboot record.
 *
 * @param {{devices?: Map<string, object>}|null} bootFacts
 * @param {string} deviceId
 * @returns {string|null}
 */
export function playerSerial(bootFacts, deviceId) {
  return bootFacts?.devices?.get(deviceId)?.serial || null;
}

/**
 * An HDMI port in the console's words (design language glossary, "HDMI port"): the DRM
 * connector `HDMI-A-1` reads "HDMI 1". Any other connector name is shown as it is.
 *
 * @param {string} outputId
 * @returns {string}
 */
export function portName(outputId) {
  const match = /^HDMI-[A-Z]-(\d+)$/.exec(outputId);
  return match === null ? outputId : `HDMI ${match[1]}`;
}

/**
 * The one Output wording (chooser, Pi page and dialogs): handle · output id ·
 * state label. `port: true` names the output as an HDMI port ({@link portName}), as the
 * Frame page does.
 *
 * @param {object|null} snapshot
 * @param {{devices?: Map<string, object>}|null} bootFacts
 * @param {string} deviceId
 * @param {string} outputId
 * @param {{port?: boolean}} [options]
 * @returns {string}
 */
export function outputLabel(snapshot, bootFacts, deviceId, outputId, { port = false } = {}) {
  const handle = playerHandle(bootFacts, deviceId);
  const name = port ? portName(outputId) : outputId;
  const standing = outputStates(snapshot, deviceId).find((output) => output.outputId === outputId);
  return standing === undefined
    ? `${handle} · ${name}`
    : `${handle} · ${name} · ${standing.label}`;
}
