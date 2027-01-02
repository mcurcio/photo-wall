import { apiWrite } from "./apiWrite.js";
import type { HoldChange, LightChangesChange, SettingSaid, SetupAnswer, SetupHere, SetupOpen, SetupStop, SetupView } from "./generated/contract";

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
export const stopSetup = (frameId: string, body: SetupStop): Promise<SetupRead> => call(frameId, "POST", "/stop", body);
/** What is said of one of the TV's settings, kept at once: the list itself is handed in by its button. */
export const saySetting = (frameId: string, body: SettingSaid): Promise<SetupRead> => call(frameId, "PUT", "/said", body);
/** What a light that changes does to a match at this Frame, from now on. */
export const chooseLightChanges = (frameId: string, body: LightChangesChange): Promise<SetupRead> =>
  call(frameId, "PUT", "/light-changes", body);
/** "Just for now"; both 0 ends it. */
export const holdPicture = (frameId: string, body: HoldChange): Promise<SetupRead> => call(frameId, "PUT", "/hold", body);
