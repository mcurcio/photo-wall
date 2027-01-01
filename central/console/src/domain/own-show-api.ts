import { apiWrite } from "../apiWrite.js";
import { CONSTANTS, type OwnShowChoice, type OwnShowView } from "../generated/contract";

/*
 * A Node's everyday photos (central/own_show_routes.py; decision 0063), each answer folded into
 * `{ok: true, view}` or `{ok: false, error}`. It never throws.
 */

export type OwnShowAnswer = { ok: true; view: OwnShowView } | { ok: false; error: string };

async function call(deviceId: string, method: string, body?: OwnShowChoice): Promise<OwnShowAnswer> {
  const path = CONSTANTS.OWN_SHOW_PATH.replace("{device_id}", encodeURIComponent(deviceId));
  try {
    const result = await apiWrite(path, body === undefined ? { method } : { method, body });
    return result.ok ? { ok: true, view: result.data as OwnShowView } : { ok: false, error: result.error ?? `http_${result.status}` };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}

export const readOwnShow = (deviceId: string): Promise<OwnShowAnswer> => call(deviceId, "GET");

/** What the Node picks its photos from, from now on; null: nothing. */
export function saveOwnShow(deviceId: string, choice: OwnShowChoice | null): Promise<OwnShowAnswer> {
  return choice === null ? call(deviceId, "DELETE") : call(deviceId, "PUT", choice);
}
