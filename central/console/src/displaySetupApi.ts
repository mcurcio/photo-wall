import { apiWrite } from "./apiWrite.js";
import type { ByEyeRequest, DisplaySetupView, KeepRequest, RunRequest, RunStarted } from "./generated/contract";

/*
 * Display setup's routes (central/display_setup_routes.py; decision 0041 §7), each folded into
 * `{ok: true, data}` or `{ok: false, error}` the way pictureApi.js folds the picture routes.
 */

export type Answer<T> = { ok: true; data: T } | { ok: false; error: string };

async function call<T>(path: string, method: string, body?: unknown): Promise<Answer<T>> {
  try {
    const result = await apiWrite(path, body === undefined ? { method } : { method, body });
    return result.ok ? { ok: true, data: result.data as T } : { ok: false, error: result.error ?? `http_${result.status}` };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}

const frame = (frameId: string): string => `/v1/operator/frames/${encodeURIComponent(frameId)}/display-setup`;
const run = (runId: string): string => `/v1/operator/display-setup/runs/${encodeURIComponent(runId)}`;

/** The Frame's setup: its status, what each part was found by, the newest run, the meter now. */
export function readDisplaySetup(frameId: string): Promise<Answer<DisplaySetupView>> {
  return call(frame(frameId), "GET");
}

/** Start a run in the Frame's live picture session, with the grey card's cells on the meter's picture. */
export function startRun(frameId: string, body: RunRequest): Promise<Answer<RunStarted>> {
  return call(`${frame(frameId)}/runs`, "POST", body);
}

export function stopRun(runId: string): Promise<Answer<null>> {
  return call(`${run(runId)}/stop`, "POST");
}

/** After the picture's Done: keep what the run found. */
export function keepRun(runId: string, body: KeepRequest): Promise<Answer<null>> {
  return call(`${run(runId)}/keep`, "POST", body);
}

/** After the picture's Revert: the run's result is not kept. */
export function revertRun(runId: string): Promise<Answer<null>> {
  return call(`${run(runId)}/revert`, "POST");
}

/** After the by-eye pass's Done: the parts the person set by eye. */
export function recordByEye(frameId: string, body: ByEyeRequest): Promise<Answer<null>> {
  return call(`${frame(frameId)}/by-eye`, "POST", body);
}
