import { fact, LAYER_NAMES } from "./facts.js";
import {
  ageAt, formatAge, NO_PANEL_AT_ENROLLMENT, NO_PANEL_NOW, outputStates, PANEL_NOW, piHandle, playerSerial, playersInOrder, playerStanding,
} from "./health.js";
import { frameForOutput } from "./join.js";
import { formatRoute } from "./routes.js";

// The handle's one definition lives with the Output wording that uses it (health.js).
export { piHandle };

/**
 * The Players list's read model (console DDD §9, Q1 = A: one home per box): one row per
 * physical box, keyed by its fleet DEVICE identity, because a box exists from its first
 * netboot. Built from the snapshot and the shell's boot facts only (bootFacts.js); it does
 * no node read.
 *
 * A Player in the snapshot is a row under its `device_id` (one Player per device: Central
 * re-associates a returning serial). A netboot device with no Player is a "Not enrolled"
 * row: a box Central saw at boot that never enrolled (U4). Retired Players stay, at their
 * standing; the netboot read lists active devices only, so a retired box never appears
 * twice.
 *
 * @typedef {"not-enrolled"|"unbound"|"bound"|"retired"} Standing
 * @typedef {{deviceId: string, player: object|null, standing: Standing,
 *            standingLabel: string, name: string, handle: string, serial: string|null,
 *            frames: Array<{frameId: string, outputId: string}>}} PlayerRow
 */

/**
 * What stands in for a retired box's node and host values (console DDD §10): a plain
 * statement, not a `fact()` (the `unknown` kind would read "Unknown: …"). Central reads no
 * node or host report of a retired box (G12 omits it), so nothing is judged.
 */
/** The boot-records read failed: serials and boxes seen only at boot may be out of date. */
export const BOOT_FACTS_UNAVAILABLE = "Boot records unavailable";

export const RETIRED_NOT_READ = "Not read: this Node is retired";

/**
 * The enrolled Player on a Node, for what is the Player's own (its liveness, its epoch, its
 * readiness, its id): never a retired one; null when the Node has none.
 *
 * @param {object|null} snapshot
 * @param {string|null|undefined} deviceId
 * @returns {{id: string, authority_epoch: number, last_seen: number}|null} the Registry Player row
 */
export function playerOfNode(snapshot, deviceId) {
  return (snapshot?.inventory?.players ?? [])
    .find((player) => player.device_id === deviceId && player.retired_at == null) ?? null;
}

/** Whether the snapshot lists a Player, retired or not, on this Node. */
function listed(snapshot, deviceId) {
  return (snapshot?.inventory?.players ?? []).some((player) => player.device_id === deviceId);
}

/**
 * A box's name, the one every page, dialog and progress title reads:
 * "Pi <its handle>" (the last six of its serial), or "Pi <device id>" when Central holds no
 * serial for it; either way it ends with {@link piHandle}.
 *
 * @param {string} deviceId
 * @param {string|null} serial
 * @returns {string}
 */
export function playerName(deviceId, serial) {
  return `Pi ${serial ? piHandle(deviceId, serial) : deviceId}`;
}

/**
 * A Node's name by its device id (`playerName`, its serial from the boot records when given), or
 * the id as it is when the snapshot lists no Player on it.
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @param {{devices?: Map<string, object>}|null} [bootFacts]
 * @returns {string}
 */
export function playerNameById(snapshot, deviceId, bootFacts = null) {
  return listed(snapshot, deviceId) ? playerName(deviceId, playerSerial(bootFacts, deviceId)) : deviceId;
}

/**
 * The Pi page's address (`#/hardware/<device-id>`), or null when the snapshot lists no Player on
 * the Node. A link only: it reads nothing.
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @returns {string|null}
 */
export function piHref(snapshot, deviceId) {
  return listed(snapshot, deviceId) ? formatRoute({ section: "hardware", id: deviceId }) : null;
}

/**
 * The Node's name as Hardware and Releases say it, "Node 3f2a9c": the name Central serves
 * (contracts/node_link.py `node_name`), for a Node its host read does not hold. Home, the Frame page
 * and the Wall say {@link playerName}; both end with the same characters.
 *
 * @param {string} deviceId
 * @param {string|null} serial
 * @returns {string}
 */
export function nodeName(deviceId, serial) {
  return `Node ${serial ? piHandle(deviceId, serial) : deviceId}`;
}

/** The Frames bound to a Node's Outputs, by output id. */
function boundFrames(snapshot, deviceId) {
  return (snapshot?.inventory?.outputs ?? [])
    .filter((output) => output.device_id === deviceId)
    .map((output) => ({ output, frame: frameForOutput(snapshot, deviceId, output.output_id) }))
    .filter(({ frame }) => frame !== null)
    .map(({ output, frame }) => ({ frameId: frame.id, outputId: output.output_id }))
    .sort((a, b) => (a.outputId < b.outputId ? -1 : a.outputId > b.outputId ? 1 : 0));
}

/**
 * Every box, one row each: enrolled Players in registration order, then boxes seen only at
 * boot, by device id.
 *
 * @param {object|null} snapshot
 * @param {{devices?: Map<string, object>}|null} bootFacts
 * @returns {PlayerRow[]}
 */
export function playersByDevice(snapshot, bootFacts) {
  const rows = [];
  const seen = new Set();
  for (const player of playersInOrder(snapshot)) {
    if (seen.has(player.device_id)) continue;
    seen.add(player.device_id);
    const standing = playerStanding(snapshot, player.device_id);
    const serial = playerSerial(bootFacts, player.device_id);
    rows.push(Object.freeze({
      deviceId: player.device_id,
      player,
      standing: standing.state,
      standingLabel: standing.label,
      name: playerName(player.device_id, serial),
      handle: piHandle(player.device_id, serial),
      serial,
      frames: boundFrames(snapshot, player.device_id),
    }));
  }
  const unenrolled = [...(bootFacts?.devices?.values() ?? [])]
    .filter((row) => typeof row?.device_id === "string" && !seen.has(row.device_id))
    .sort((a, b) => (a.device_id < b.device_id ? -1 : a.device_id > b.device_id ? 1 : 0));
  for (const row of unenrolled) {
    rows.push(Object.freeze({
      deviceId: row.device_id,
      player: null,
      standing: "not-enrolled",
      standingLabel: "Seen at boot, not enrolled",
      name: playerName(row.device_id, row.serial || null),
      handle: piHandle(row.device_id, row.serial || null),
      serial: row.serial || null,
      frames: boundFrames(snapshot, row.device_id),
    }));
  }
  return rows;
}

/**
 * The Panel on one Output, in ONE wording for fleet and Wall (console DDD §19): as the Pi's Display
 * Host reports it now, once it has (`reportedAt`; a `reported` fact with its first receipt, decision
 * 0038); else as Central recorded it at the Player app's last enrollment. Enrollment first marks every Output
 * `connected=false`, then writes the Outputs the Player app listed (`registry.py`), so
 * `connected=false` is Central's own record (`set`), not a report; only `connected=true`
 * comes from the Player app (`reported`, first receipt). Both may be stale.
 *
 * @param {object|null} observation the Output's served `observation`
 * @param {number|null} readAt the snapshot's `inventory.read_at`
 * @param {number|null} enrolledAt the Player's `last_seen` (Central's enrollment record)
 * @param {number|null} [reportedAt] the Output's `reported_at`: when Central recorded the Display
 *   Host's report `observation` is; null while it is the enrollment's
 * @returns {import("./facts.js").Fact}
 */
export function panelAtEnrollment(observation, readAt, enrolledAt, reportedAt = null) {
  if (reportedAt != null && observation != null) {
    return fact({ kind: "reported", source: LAYER_NAMES.display_host, receipt: "first",
      value: observation.connected === true ? PANEL_NOW : NO_PANEL_NOW,
      receivedAt: reportedAt, readAt, field: "reported_at" });
  }
  if (observation?.connected === true) {
    return fact({ kind: "reported", source: LAYER_NAMES.player_runtime, receipt: "first",
      value: "Panel connected at the Player app's last enrollment (may be stale)",
      receivedAt: enrolledAt, readAt, field: "last_seen" });
  }
  if (observation?.connected === false) {
    return fact({ kind: "set", value: NO_PANEL_AT_ENROLLMENT,
      receivedAt: enrolledAt, readAt });
  }
  return fact({ kind: "unknown", why: "Central holds no Panel record from the Player app's last enrollment" });
}

/**
 * Whether the console offers Identify on one HDMI port (console DDD §19), the one rule every
 * home uses (domain/hdmi-port.tsx: the Frame page's chooser and a Pi's HDMI ports). Central
 * identifies any connected, unbound Output of an active Node (`registry.py`
 * `identify_output`), whatever the Player's standing, so a Bound Player's free second Output
 * is offered. A port that feeds a Frame is not offered at all: its Frame
 * already says which display it is. Whether the Player app offered the capability at enrollment
 * is not served; a refusal names it (equipmentApi.js `identifyOutput`).
 *
 * @param {object|null} snapshot
 * @param {string} deviceId
 * @param {string} outputId
 * @returns {{offer: true}|{offer: false, reason: string}|{absent: true}} absent for a port that
 *   feeds a Frame, a retired Node, or an Output the snapshot does not list
 */
export function identifyOffer(snapshot, deviceId, outputId) {
  const output = outputStates(snapshot, deviceId).find((entry) => entry.outputId === outputId);
  switch (output?.state) {
    case "free":
      return { offer: true };
    case "no-display":
      // Display Host sees a display as it is connected; without its report only a start of the app does.
      return { offer: false, reason: output.reported ? "Connect a display"
        : "Connect a display and restart the photo app" };
    default:
      return { absent: true };
  }
}

/**
 * When the Player app last enrolled, as Central recorded it (console DDD §19, R3): a `set`
 * fact, because `last_seen` is Central's enrollment record, not a report. The age is Central's
 * read time minus Central's record time.
 *
 * @param {object|null} player the Registry Player row
 * @param {number|null} readAt the snapshot's `inventory.read_at`
 * @returns {import("./facts.js").Fact}
 */
export function enrolledFact(player, readAt) {
  if (player == null) {
    return fact({ kind: "unknown", why: "the Player has not enrolled" });
  }
  const age = ageAt(readAt, player.last_seen);
  if (Number.isNaN(age)) {
    return fact({ kind: "unknown", why: "Central's enrollment record time is not served" });
  }
  return fact({ kind: "set",
    value: `Enrolled ${formatAge(Math.max(0, age))} ago (authority epoch ${player.authority_epoch})` });
}
