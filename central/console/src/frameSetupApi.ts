import { apiWrite } from "./apiWrite.js";
import type { HoldChange, SetupAnswer, SetupHere, SetupOpen, SetupView, StepsChange } from "./generated/contract";

/*
 * Setting a Frame up by eye: its routes (central/frame_setup_routes.py; decisions 0048, 0066). Every one answers
 * the whole setup, folded into `{ok: true, view}` or `{ok: false, error}`; `unreachable` when Central did
 * not answer.
 */

export type SetupRead = { ok: true; view: SetupView } | { ok: false; error: string };

async function call(frameId: string, method: string, part = "", body?: unknown): Promise<SetupRead> {
  try {
    const path = `/v1/operator/frames/${encodeURIComponent(frameId)}/setup${part}`;
    const result = await apiWrite(path, body === undefined ? { method } : { method, body });
    return result.ok ? { ok: true, view: result.data as SetupView } : { ok: false, error: result.error ?? `http_${result.status}` };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}

export const readSetup = (frameId: string): Promise<SetupRead> => call(frameId, "GET");
/** Open a tool, in place of the one under way. */
export const openSetup = (frameId: string, body: SetupOpen): Promise<SetupRead> => call(frameId, "POST", "/open", body);
export const answerSetup = (frameId: string, body: SetupAnswer): Promise<SetupRead> => call(frameId, "POST", "/answer", body);
/** The open page, each second: keeps the tool open and says what changed. */
export const stayInSetup = (frameId: string, body: SetupHere): Promise<SetupRead> => call(frameId, "POST", "/here", body);
export const stopSetup = (frameId: string, body: SetupHere): Promise<SetupRead> => call(frameId, "POST", "/stop", body);
/** "Just for now"; both 0 ends it. */
export const holdPicture = (frameId: string, body: HoldChange): Promise<SetupRead> => call(frameId, "PUT", "/hold", body);

/** One of the two changes of the steps every Frame uses, then this Frame's setup as they make it. */
async function change(frameId: string, part: string, body: StepsChange): Promise<SetupRead> {
  try {
    const result = await apiWrite(`/v1/operator/setup-steps/${part}`, { method: "POST", body });
    return result.ok ? await readSetup(frameId) : { ok: false, error: result.error ?? `http_${result.status}` };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}
/** "Use the new steps", by the number that was shown. */
export const takeNewSteps = (frameId: string, body: StepsChange): Promise<SetupRead> => change(frameId, "use", body);
/** "Go back" to the steps before the ones in use. */
export const goBackSteps = (frameId: string, body: StepsChange): Promise<SetupRead> => change(frameId, "go-back", body);
