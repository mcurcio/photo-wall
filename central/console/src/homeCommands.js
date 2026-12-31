import { callApi } from "./apiWrite.js";
import { CONSTANTS } from "./generated/contract.ts";
import { hold, readUnreached, resumeSchedule } from "./powerScheduleApi.js";

/**
 * Home's writes (decision 0036): each is its owner's own route, reached through the owner's own
 * module, and handed to the Home page as one port by its route (neutralRoutes.jsx), so the page
 * and its domain components name no write themselves. All off, All on and Resume schedule are the
 * week page's (powerScheduleApi.js). The everyday actions (0036, As built: slice 3) are the wall
 * actions' routes (central/wall_action_routes.py), each carrying the console's request id so a double
 * tap is one action, and Back to normal is the Runtime's finish (natural completion: each Frame shows
 * what its schedule has now). Nothing is asked of a Node here: its own page does (owner, 2026-12-11, N3 = A).
 *
 * Each answers `{ok: true, …}` or `{ok: false, error}`: Central's refusal code (WallActionRefusal,
 * `forbidden`, `lock_busy`), `http_<status>`, or `unreachable` for a request that did not come back.
 */

const fill = (path, name, value) => path.replace(`{${name}}`, encodeURIComponent(value));

/**
 * Skip this photo, or go back to the previous one, on a Frame.
 *
 * @param {string} frameId
 * @param {string} requestId
 * @param {"skip"|"previous"} [kind]
 * @returns {Promise<{ok: true, skip: import("./generated/contract").SkipAccepted}|{ok: false, error: string}>}
 */
export function skip(frameId, requestId, kind = "skip") {
  return callApi("skip", fill(CONSTANTS.SKIPS_PATH, "frame_id", frameId),
    { method: "POST", body: { request_id: requestId, kind } });
}

/** Previous photo on a Frame (a Skip of kind `previous`). */
export function previous(frameId, requestId) {
  return skip(frameId, requestId, "previous");
}

/**
 * Pause Frames for `seconds`: each holds the photo it shows, then carries on by itself.
 *
 * @returns {Promise<{ok: true, pause: import("./generated/contract").PauseView}|{ok: false, error: string}>}
 */
export function pause(frameIds, requestId, seconds) {
  return callApi("pause", CONSTANTS.PAUSES_PATH,
    { method: "POST", body: { request_id: requestId, frame_ids: frameIds, seconds } });
}

/** Carry on: the pause ends now. */
export function carryOn(pauseId) {
  return callApi("pause", fill(CONSTANTS.PAUSE_PATH, "pause_id", pauseId), { method: "DELETE" });
}

/**
 * Put a photo on the Never show list.
 *
 * @returns {Promise<{ok: true, added: import("./generated/contract").NeverShowAdded}|{ok: false, error: string}>}
 */
export function neverShow(assetId, requestId) {
  return callApi("added", CONSTANTS.NEVER_SHOW_PATH, { method: "POST", body: { request_id: requestId, asset_id: assetId } });
}

/** Take an entry off the Never show list: Undo after Never show, and Show again on the list. */
export function showAgain(entryId) {
  return callApi("done", fill(CONSTANTS.NEVER_SHOW_ENTRY_PATH, "entry_id", entryId), { method: "DELETE" });
}

/** Undo after Never show is Show again of the entry just made. */
export const undoNeverShow = showAgain;

/**
 * The Never show list, newest first.
 *
 * @returns {Promise<{ok: true, list: import("./generated/contract").NeverShowListView}|{ok: false, error: string}>}
 */
export function readNeverShow() {
  return callApi("list", CONSTANTS.NEVER_SHOW_PATH, { method: "GET" });
}

/**
 * How long a pause and a Show now last (settings #84 and #86).
 *
 * @returns {Promise<{ok: true, defaults: import("./generated/contract").EverydayDefaults}|{ok: false, error: string}>}
 */
export function readEverydayDefaults() {
  return callApi("defaults", CONSTANTS.EVERYDAY_DEFAULTS_PATH, { method: "GET" });
}

/** Back to normal: the Show now Run finishes by natural completion, so the schedule shows what it has now. */
export function backToNormal(runId) {
  return callApi("runtime", CONSTANTS.RUN_CONTROL_PATH.replace("{run_id}", encodeURIComponent(runId))
    .replace("{operation}", "finish"), { method: "POST" });
}

export const homeCommands = Object.freeze({
  hold,
  resumeSchedule,
  readUnreached,
  skip,
  previous,
  pause,
  carryOn,
  neverShow,
  undoNeverShow,
  showAgain,
  backToNormal,
  readNeverShow,
  readEverydayDefaults,
});
