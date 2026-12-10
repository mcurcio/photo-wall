import { apiWrite } from "./apiWrite.js";
import { answerUnknown, CHANGED_MESSAGE, UNKNOWN_MESSAGE } from "./sendOutcome.js";
import { REBOOT_WORDS } from "./domain/reboot.ts";
import { words } from "./facts.js";
import { auditRef, frozen } from "./frozenRequest.js";
import { hostEpoch, nodeUnknown } from "./nodeRead.js";

/**
 * The fleet's command on one box (console DDD §10-§11, bead B2): Reboot the Pi, as pure functions
 * from the node read (nodeRead.js) to the request the console sends, and `askReboot`, the one way
 * Home and the Pi page ask it (domain/pi-actions.tsx `AskReboot`). A request's state in words is
 * domain/reboot.ts's.
 *
 * REBOOT (decision 0034 S4c). Central queues the reboot as one job that asks the Pi's Host
 * Management over the Pi's link (central/fleet/pi_reboot.py); no node session is named.
 * `rebootTarget` needs only an active device read. `rebootRequest` freezes the WHOLE request
 * body at the first press (command id, reason); a retry re-sends that frozen body unchanged,
 * so Central answers it as a duplicate.
 *
 * ONE SEND RULE (§10, §16). A new command id may be sent only when no reboot of this Pi is
 * OUTSTANDING — Central serves `outstanding` per request: asked, not yet run, and still on its
 * queue, the same queue whose one-per-Pi copy its `node_reboot_outstanding` refusal reads. The
 * request the page itself holds (`heldReboot`) counts as outstanding until a read lists it or
 * Central's read time reaches its frozen `retryUntil` (`rebootOffer`). `sendReboot` is the ONLY
 * console function that POSTs to the reboots route (a source-scan test enforces it), and it
 * judges the rule on `node.latest()`, the hook's newest read at the moment of sending, never on
 * a read the caller hands it.
 *
 * A later boot is never linked to a request by a clock: a later boot does not show what caused
 * it. Only a later start of the host line than the one a request was frozen with says the Pi
 * started again (domain/reboot.ts `rebootBackAt`).
 *
 * @typedef {{available: true, deviceGeneration: number, hostEpoch: string|null}
 *         | {available: false, reason: string}} RebootTarget
 *   `hostEpoch`: the start of the box's host line now, when served (nodeRead.js `hostEpoch`; a
 *   later start tells the Pi started again, domain/reboot.ts `rebootBackAt`)
 * @typedef {{command_id: string, reason: string}} RebootBody
 * @typedef {{body: RebootBody, hostEpoch: string|null, retryUntil: number}} FrozenRebootRequest
 * @typedef {{outcome: "done"|"already"|"changed"|"refused"|"unknown", message: string,
 *            retryable: boolean}} RebootResult
 * @typedef {{offer: "new"} | {offer: "retry", reason: string}
 *         | {offer: "blocked", reason: string}} RebootOffer
 *   `retry`: only the held request may be re-sent (its frozen body); `reason` says why no
 *   new request may be built.
 */

/** A request this page sent that no read lists yet may be re-sent for this long (Central's clock). */
export const REBOOT_RETRY_SECONDS = 30;

// The reason sent: `console/<Central's date>[/<note>]`, one word (pi_reboot.py `_REASON`).
const TOKEN = /^[A-Za-z0-9][A-Za-z0-9_.:/-]*$/;
const MAX_REASON = 256;

const isTime = (value) => typeof value === "number" && Number.isFinite(value);
const isGeneration = (value) => Number.isInteger(value) && value >= 1;

/**
 * Whether this box may be asked to reboot, from the node read shown, or why not. Central
 * serves the device read only for an active device; it asks the Pi over its link.
 *
 * @param {import("./nodeRead.js").NodeDevice|null} nodeDevice
 * @returns {RebootTarget}
 */
export function rebootTarget(nodeDevice) {
  const why = nodeUnknown(nodeDevice);
  if (why !== null) return { available: false, reason: why };
  if (nodeDevice.error !== null && nodeDevice.error !== undefined) {
    return { available: false,
      reason: `the last node read failed (${nodeDevice.error.code}); press Refresh` };
  }
  const read = nodeDevice.read;
  if (!isGeneration(read.device_generation)) return { available: false, reason: "the device generation is not served" };
  return { available: true, deviceGeneration: read.device_generation, hostEpoch: hostEpoch(read) };
}

/**
 * The request this page keeps after sending it, or null. A request Central recorded
 * (done, already) or whose outcome is unknown and may be retried is held; one Central
 * refused is not.
 *
 * @param {FrozenRebootRequest} request
 * @param {RebootResult} result
 * @returns {FrozenRebootRequest|null}
 */
export function heldReboot(request, result) {
  return result.outcome === "done" || result.outcome === "already" || result.retryable ? request : null;
}

/** Central serves `outstanding` per request (§16); anything but `false` is treated as outstanding. */
const isOutstanding = (command) => command?.outstanding !== false;

/**
 * What the Reboot control offers now (§10): a new request, only a retry of the request
 * this page holds, or nothing (with why).
 *
 * Every listed request is judged by Central's served `outstanding` — not only the newest. The
 * held request counts as outstanding until a read lists it (then Central's `outstanding`
 * decides) or Central's read time reaches its frozen `retryUntil`; while it counts, only it may
 * be re-sent.
 *
 * Passing a frozen request as `held` asks whether THAT request may be sent now: "retry" means
 * yes. `sendReboot` and the dialog ask exactly this (`rebootRefusal`).
 *
 * @param {RebootTarget} target
 * @param {Array<object>|null} commands the read's `reboot_commands` (every one)
 * @param {number|null} readAt the device read's `read_at`
 * @param {FrozenRebootRequest|null} held the request this page sent (`heldReboot`)
 * @returns {RebootOffer}
 */
export function rebootOffer(target, commands, readAt, held) {
  if (!target.available) return { offer: "blocked", reason: target.reason };
  const listed = commands ?? [];
  const other = listed.find((command) => command.command_id !== held?.body.command_id && isOutstanding(command));
  if (other !== undefined) {
    return { offer: "blocked", reason: "a reboot request is queued; only the page that sent it can retry it" };
  }
  if (held != null) {
    const record = listed.find((command) => command.command_id === held.body.command_id);
    if (record !== undefined ? isOutstanding(record) : isTime(readAt) && readAt < held.retryUntil) {
      return { offer: "retry",
        reason: "the reboot request this page sent may still be queued; only that request can be retried" };
    }
  }
  return { offer: "new" };
}

/**
 * Freeze the whole reboot request at its first press: the body sent (and re-sent unchanged on
 * retry) and the host line's start it was sent on. Refuses unless `rebootOffer` is "new".
 *
 * @param {RebootTarget} target
 * @param {Array<object>|null} commands the read's `reboot_commands`
 * @param {number|null} readAt the device read's `read_at` (Central's clock; dates the reason)
 * @param {{commandId: string, reason?: string, held?: FrozenRebootRequest|null}} options
 * @returns {FrozenRebootRequest|{refused: string}}   `hostEpoch` from nodeRead.js `hostEpoch`
 */
export function rebootRequest(target, commands, readAt, { commandId, reason = "", held = null }) {
  const offer = rebootOffer(target, commands, readAt, held);
  if (offer.offer !== "new") return { refused: offer.reason };
  if (!isTime(readAt)) return { refused: "Central's read time is not served" };
  const note = reason.trim();
  const reference = auditRef(readAt, note);
  if (note !== "" && (!TOKEN.test(note) || reference.length > MAX_REASON)) {
    return { refused: "a reason is one word: letters, digits and _ . : / - only" };
  }
  return frozen({
    body: { command_id: commandId, reason: reference },
    hostEpoch: target.hostEpoch,
    // Central's clock: the read time it was frozen at plus the retry window; `rebootOffer`
    // stops counting a request no read lists at this time.
    retryUntil: readAt + REBOOT_RETRY_SECONDS,
  });
}

/** What a press says when its frozen request may no longer be sent (§10). */
export const REBOOT_STALE = "This request is out of date; close and reopen";
/**
 * The one wording for "another reboot request for this Player is outstanding" (§16): the
 * client-side refusal and Central's 409 `node_reboot_outstanding` are the same outcome.
 */
export const REBOOT_OUTSTANDING =
  "Another reboot request for this Player is outstanding; close this dialog and review it";

/**
 * Why a frozen request may not be sent now (first time or retry), or null: `rebootOffer`
 * with the request as `held`, on the given read. Another outstanding request refuses it; so
 * does a request that a read has settled, or that no read lists once Central's read time
 * reaches its `retryUntil` (reopening rebuilds it from a fresh read).
 *
 * @param {FrozenRebootRequest} request
 * @param {import("./nodeRead.js").NodeDevice|null} nodeDevice
 * @returns {string|null}
 */
export function rebootRefusal(request, nodeDevice) {
  const target = rebootTarget(nodeDevice);
  const offer = rebootOffer(target, nodeDevice?.read?.reboot_commands, nodeDevice?.readAt ?? null, request);
  if (offer.offer === "retry") return null;
  if (!target.available) return `${REBOOT_STALE} (${target.reason})`;
  return offer.offer === "blocked" ? REBOOT_OUTSTANDING : REBOOT_STALE;
}

/** Devices with a reboot POST in flight from this page (module state: one page, one send path). */
const rebootsInFlight = new Set();
const REBOOT_IN_FLIGHT_MESSAGE = "A reboot for this Player is already being sent.";

/**
 * THE one send path for a reboot (§10): judge the frozen request on `node.latest()` — the
 * hook's newest read at the moment of sending — and POST its body (first time or retry, the
 * same bytes) only when `rebootRefusal` allows it; otherwise refuse without a POST. Central's
 * answer is read in the equipment outcome vocabulary: an unanswered or gateway-failed request
 * is unknown and may be retried with the same body.
 *
 * @param {string} deviceId
 * @param {FrozenRebootRequest} request
 * @param {{latest: () => import("./nodeRead.js").NodeDevice}} node the `useNodeDevice` hook
 * @returns {Promise<RebootResult>}
 */
export async function sendReboot(deviceId, request, node) {
  // The per-device in-flight guard lives here, in the one send path, so no caller can bring back a double send.
  // It is taken synchronously before the first await and always released: apiWrite's abort budget settles the POST.
  if (rebootsInFlight.has(deviceId)) {
    return { outcome: "changed", message: REBOOT_IN_FLIGHT_MESSAGE, retryable: false };
  }
  const refusal = rebootRefusal(request, node.latest());
  if (refusal !== null) return { outcome: "changed", message: `${refusal}.`, retryable: false };
  rebootsInFlight.add(deviceId);
  let result;
  try {
    result = await apiWrite(`/v1/operator/node/devices/${encodeURIComponent(deviceId)}/reboots`,
      { method: "POST", body: request.body });
  } catch {
    return { outcome: "unknown", message: UNKNOWN_MESSAGE, retryable: true };
  } finally {
    rebootsInFlight.delete(deviceId);
  }
  return rebootResult(result);
}

/**
 * Central's answer to a reboot request, as an outcome (exported for the model tests).
 *
 * @param {{ok: boolean, status: number, error: string|null, data: any}} result
 * @returns {RebootResult}
 */
export function rebootResult(result) {
  if (result.ok) {
    return result.data?.duplicate === true
      ? { outcome: "already", message: `Already recorded. ${REBOOT_WORDS.requested}.`, retryable: false }
      : { outcome: "done", message: `Reboot recorded. ${REBOOT_WORDS.requested}.`, retryable: false };
  }
  const code = result.error;
  // Central's own refusals carry its node_ codes; anything else at 5xx did not come from the
  // reboot owner (a gateway, a lost response) and its outcome is unknown.
  if (answerUnknown(result, (served) => typeof served === "string" && served.startsWith("node_"))) {
    return { outcome: "unknown", message: UNKNOWN_MESSAGE, retryable: true };
  }
  if (code === "node_reboot_outstanding") {
    return { outcome: "changed", retryable: false,
      message: `${REBOOT_OUTSTANDING}.` };
  }
  if (code === "node_device_unavailable") {
    return { outcome: "changed", message: CHANGED_MESSAGE, retryable: false };
  }
  return { outcome: "refused", message: `Refused: ${words(code ?? result.status)}.`, retryable: false };
}

/** Why a press was not asked before the Pi's node read arrived. */
const STILL_READING = "Still reading this Pi's state from Central. Try again in a moment.";

/**
 * The reboot request whose outcome is unknown, by device id (module memory beside
 * `rebootsInFlight`: one console, one send path). While a read may still show it queued
 * (`rebootRefusal` lets it be re-sent), every press for that Pi, from any ask, re-sends that same
 * body, so Central answers "already" rather than taking a second reboot. Any other outcome, or a
 * read that settles it or outlives its retry window, forgets it.
 */
const heldReboots = new Map();

/**
 * Ask a Pi to reboot (domain/pi-actions.tsx `AskReboot`): build the request from `node.latest()`
 * with `requestId` as its command id and send it through `sendReboot`. While an earlier press for
 * the same Pi has an unknown outcome and may still be queued (`heldReboots`), that press's frozen
 * body is sent instead, whatever ask presses: a cancelled dialog and a new press never make a
 * second request. Taken: `{taken: true, hostEpoch, commandId}` of the request sent (its command id
 * is the earlier press's when that one was re-sent); else `{refused: <words>}`.
 *
 * @param {{deviceId: string, requestId: string, node: {latest: () => import("./nodeRead.js").NodeDevice}}} request
 * @returns {Promise<{refused: string}|{taken: true, hostEpoch: string|null, commandId: string}>}
 */
export async function askReboot({ deviceId, requestId, node }) {
  const latest = node.latest();
  if (latest.read == null) return { refused: STILL_READING };
  let request = heldReboots.get(deviceId) ?? null;
  if (request !== null && rebootRefusal(request, latest) !== null) {
    // Settled by a read, or past its window with no read listing it: a fresh request may be built.
    heldReboots.delete(deviceId);
    request = null;
  }
  if (request === null) {
    const target = rebootTarget(latest);
    const commands = latest.read.reboot_commands ?? null;
    const built = rebootRequest(target, commands, latest.readAt, { commandId: requestId });
    if ("refused" in built) {
      // Another request outstanding reads as Central's 409 does: the same outcome, one wording.
      const blocked = target.available && rebootOffer(target, commands, latest.readAt, null).offer === "blocked";
      return { refused: blocked ? `${REBOOT_OUTSTANDING}.` : `Not asked: ${built.refused}.` };
    }
    request = built;
  }
  const result = await sendReboot(deviceId, request, node);
  if (result.outcome === "unknown" && heldReboot(request, result) !== null) heldReboots.set(deviceId, request);
  else heldReboots.delete(deviceId);
  return result.outcome === "done" || result.outcome === "already"
    ? { taken: true, hostEpoch: request.hostEpoch, commandId: request.body.command_id }
    : { refused: result.message };
}
