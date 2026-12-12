import { apiWrite } from "./apiWrite.js";
import { answerUnknown, UNKNOWN_MESSAGE } from "./sendOutcome.js";
import { NODE_REBOOT_REFUSALS, newestReboot, rebootOutstanding } from "./domain/reboot.ts";
import { words } from "./facts.js";
import { auditRef, frozen } from "./frozenRequest.js";
import { nodeUnknown } from "./nodeRead.js";

/**
 * The fleet's command on one box (console DDD §10-§11, bead B2): Reboot the Node, as pure functions
 * from the node read (nodeRead.js) to the request the console sends, and `askReboot`, the one way
 * Home and the Node's page ask it (domain/pi-actions.tsx `AskReboot`). A reboot in words is
 * domain/reboot.ts's, how it stands Central's.
 *
 * REBOOT (decision 0038). Central queues the reboot as one job that asks the Node over its link
 * to end the start it states (central/fleet/pi_reboot.py); the console names neither.
 * `rebootTarget` needs only an active device read. `rebootRequest` freezes the WHOLE request
 * body at the first press (command id, reason); a retry re-sends that frozen body unchanged,
 * so Central answers it as a duplicate.
 *
 * ONE SEND RULE (§10, §16). A new command id may be sent only when no reboot of this Node is
 * OUTSTANDING: the Node's newest reboot, as Central serves it, is in progress and not yet
 * answered (domain/reboot.ts `rebootOutstanding`). Central's own refusal (`node_reboot_outstanding`)
 * has the last word. The request the page itself holds (`heldReboot`) counts as outstanding until a read shows it or
 * Central's read time reaches its frozen `retryUntil` (`rebootOffer`). `sendReboot` is the ONLY
 * console function that POSTs to the reboots route (a source-scan test enforces it), and it
 * judges the rule on `node.latest()`, the hook's newest read at the moment of sending, never on
 * a read the caller hands it.
 *
 * A later boot is never linked to a request here: when a reboot is done, Central says
 * (`NodeRebootView.state`).
 *
 * @typedef {{available: true, deviceGeneration: number}
 *         | {available: false, reason: string}} RebootTarget
 * @typedef {{command_id: string, reason: string}} RebootBody
 * @typedef {{body: RebootBody, retryUntil: number}} FrozenRebootRequest
 * @typedef {{outcome: "done"|"already"|"changed"|"refused"|"unknown", message: string,
 *            retryable: boolean}} RebootResult
 * @typedef {{offer: "new"} | {offer: "retry", reason: string}
 *         | {offer: "blocked", reason: string}} RebootOffer
 *   `retry`: only the held request may be re-sent (its frozen body); `reason` says why no
 *   new request may be built.
 */

/** A request this page sent that no read shows yet may be re-sent for this long (Central's clock). */
export const REBOOT_RETRY_SECONDS = 30;

// The reason sent: `console/<Central's date>[/<note>]`, one word (pi_reboot.py `_REASON`).
const TOKEN = /^[A-Za-z0-9][A-Za-z0-9_.:/-]*$/;
const MAX_REASON = 256;

const isTime = (value) => typeof value === "number" && Number.isFinite(value);
const isGeneration = (value) => Number.isInteger(value) && value >= 1;

/**
 * Whether this box may be asked to reboot, from the node read shown, or why not. Central
 * serves the device read only for an active device; it asks the Node over its link.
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
  return { available: true, deviceGeneration: read.device_generation };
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

/**
 * What the Reboot control offers now (§10): a new request, only a retry of the request
 * this page holds, or nothing (with why).
 *
 * Central serves the Node's newest reboot. The held request counts as outstanding until a read
 * shows it (then `rebootOutstanding` decides) or Central's read time reaches its frozen
 * `retryUntil`; while it counts, only it may be re-sent.
 *
 * Passing a frozen request as `held` asks whether THAT request may be sent now: "retry" means
 * yes. `sendReboot` and the dialog ask exactly this (`rebootRefusal`).
 *
 * @param {RebootTarget} target
 * @param {import("./generated/contract").NodeRebootView|null} newest the read's newest reboot (`newestReboot`)
 * @param {number|null} readAt the device read's `read_at`
 * @param {FrozenRebootRequest|null} held the request this page sent (`heldReboot`)
 * @returns {RebootOffer}
 */
export function rebootOffer(target, newest, readAt, held) {
  if (!target.available) return { offer: "blocked", reason: target.reason };
  const isHeld = newest !== null && newest.request_id === held?.body.command_id;
  if (newest !== null && !isHeld && rebootOutstanding(newest)) {
    return { offer: "blocked", reason: "a reboot request is queued; only the page that sent it can retry it" };
  }
  if (held != null) {
    if (isHeld ? rebootOutstanding(newest) : isTime(readAt) && readAt < held.retryUntil) {
      return { offer: "retry",
        reason: "the reboot request this page sent may still be queued; only that request can be retried" };
    }
  }
  return { offer: "new" };
}

/**
 * Freeze the whole reboot request at its first press: the body sent (and re-sent unchanged on
 * retry). Refuses unless `rebootOffer` is "new".
 *
 * @param {RebootTarget} target
 * @param {import("./generated/contract").NodeRebootView|null} newest the read's newest reboot (`newestReboot`)
 * @param {number|null} readAt the device read's `read_at` (Central's clock; dates the reason)
 * @param {{commandId: string, reason?: string, held?: FrozenRebootRequest|null}} options
 * @returns {FrozenRebootRequest|{refused: string}}
 */
export function rebootRequest(target, newest, readAt, { commandId, reason = "", held = null }) {
  const offer = rebootOffer(target, newest, readAt, held);
  if (offer.offer !== "new") return { refused: offer.reason };
  if (!isTime(readAt)) return { refused: "Central's read time is not served" };
  const note = reason.trim();
  const reference = auditRef(readAt, note);
  if (note !== "" && (!TOKEN.test(note) || reference.length > MAX_REASON)) {
    return { refused: "a reason is one word: letters, digits and _ . : / - only" };
  }
  return frozen({
    body: { command_id: commandId, reason: reference },
    // Central's clock: the read time it was frozen at plus the retry window; `rebootOffer`
    // stops counting a request no read shows at this time.
    retryUntil: readAt + REBOOT_RETRY_SECONDS,
  });
}

/** What a press says when its frozen request may no longer be sent (§10). */
export const REBOOT_STALE = "This request is out of date; close and reopen";
/**
 * The one wording for "another reboot of this Node is already on its way" (§16): the
 * client-side refusal and Central's 409 `node_reboot_outstanding` are the same outcome.
 */
export const REBOOT_OUTSTANDING = NODE_REBOOT_REFUSALS.node_reboot_outstanding;

/**
 * Why a frozen request may not be sent now (first time or retry), or null: `rebootOffer`
 * with the request as `held`, on the given read. Another outstanding request refuses it; so
 * does a request that a read has settled, or that no read shows once Central's read time
 * reaches its `retryUntil` (reopening rebuilds it from a fresh read).
 *
 * @param {FrozenRebootRequest} request
 * @param {import("./nodeRead.js").NodeDevice|null} nodeDevice
 * @returns {string|null}
 */
export function rebootRefusal(request, nodeDevice) {
  const target = rebootTarget(nodeDevice);
  const offer = rebootOffer(target, newestReboot(nodeDevice?.read), nodeDevice?.readAt ?? null, request);
  if (offer.offer === "retry") return null;
  if (!target.available) return `${REBOOT_STALE} (${target.reason})`;
  return offer.offer === "blocked" ? REBOOT_OUTSTANDING : REBOOT_STALE;
}

/** Devices with a reboot POST in flight from this page (module state: one page, one send path). */
const rebootsInFlight = new Set();
const REBOOT_IN_FLIGHT_MESSAGE = "A reboot of this Node is already being sent.";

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

/** The refusals that mean what the page showed has changed since. */
const CHANGED_CODES = new Set(["node_reboot_outstanding", "node_device_unavailable", "node_not_heard"]);

/**
 * Central's answer to a reboot request, as an outcome (exported for the model tests).
 *
 * @param {{ok: boolean, status: number, error: string|null, data: any}} result
 * @returns {RebootResult}
 */
export function rebootResult(result) {
  if (result.ok) {
    return result.data?.duplicate === true
      ? { outcome: "already", message: "Already recorded.", retryable: false }
      : { outcome: "done", message: "Reboot recorded.", retryable: false };
  }
  const code = result.error;
  // Central's own refusals carry its node_ codes; anything else at 5xx did not come from the
  // reboot owner (a gateway, a lost response) and its outcome is unknown.
  if (answerUnknown(result, (served) => typeof served === "string" && served.startsWith("node_"))) {
    return { outcome: "unknown", message: UNKNOWN_MESSAGE, retryable: true };
  }
  const refusal = Object.hasOwn(NODE_REBOOT_REFUSALS, code ?? "") ? `${NODE_REBOOT_REFUSALS[code]}.`
    : `Refused: ${words(code ?? result.status)}.`;
  return { outcome: CHANGED_CODES.has(code) ? "changed" : "refused", message: refusal, retryable: false };
}

/** Why a press was not asked before the Node's node read arrived. */
const STILL_READING = "Still reading this Node's state from Central. Try again in a moment.";

/**
 * The reboot request whose outcome is unknown, by device id (module memory beside
 * `rebootsInFlight`: one console, one send path). While a read may still show it queued
 * (`rebootRefusal` lets it be re-sent), every press for that Node, from any ask, re-sends that same
 * body, so Central answers "already" rather than taking a second reboot. Any other outcome, or a
 * read that settles it or outlives its retry window, forgets it.
 */
const heldReboots = new Map();

/**
 * Ask a Node to reboot (domain/pi-actions.tsx `AskReboot`): build the request from `node.latest()`
 * with `requestId` as its command id and send it through `sendReboot`. While an earlier press for
 * the same Node has an unknown outcome and may still be queued (`heldReboots`), that press's frozen
 * body is sent instead, whatever ask presses: a cancelled dialog and a new press never make a
 * second request. Taken: `{taken: true, commandId}` of the request sent (its command id
 * is the earlier press's when that one was re-sent); else `{refused: <words>}`.
 *
 * @param {{deviceId: string, requestId: string, node: {latest: () => import("./nodeRead.js").NodeDevice}}} request
 * @returns {Promise<{refused: string}|{taken: true, commandId: string}>}
 */
export async function askReboot({ deviceId, requestId, node }) {
  const latest = node.latest();
  if (latest.read == null) return { refused: STILL_READING };
  let request = heldReboots.get(deviceId) ?? null;
  if (request !== null && rebootRefusal(request, latest) !== null) {
    // Settled by a read, or past its window with no read showing it: a fresh request may be built.
    heldReboots.delete(deviceId);
    request = null;
  }
  if (request === null) {
    const target = rebootTarget(latest);
    const newest = newestReboot(latest.read);
    const built = rebootRequest(target, newest, latest.readAt, { commandId: requestId });
    if ("refused" in built) {
      // Another request outstanding reads as Central's 409 does: the same outcome, one wording.
      const blocked = target.available && rebootOffer(target, newest, latest.readAt, null).offer === "blocked";
      return { refused: blocked ? `${REBOOT_OUTSTANDING}.` : `Not asked: ${built.refused}.` };
    }
    request = built;
  }
  const result = await sendReboot(deviceId, request, node);
  if (result.outcome === "unknown" && heldReboot(request, result) !== null) heldReboots.set(deviceId, request);
  else heldReboots.delete(deviceId);
  return result.outcome === "done" || result.outcome === "already"
    ? { taken: true, commandId: request.body.command_id }
    : { refused: result.message };
}
