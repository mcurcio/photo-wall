import { apiWrite } from "../apiWrite.js";
import { CONSTANTS, type FrameQueueRead, type FrameQueues, type QueueEdit, type QueuePress, type ShowSource } from "../generated/contract";

/*
 * A Frame's queue (central/node_queue_routes.py; decision 0067): Central asks the Frame's Node each time and keeps
 * nothing. Each answer is folded into `{ok: true, ...}` or `{ok: false, error}`. It never throws.
 */

export type QueueAnswer<T> = { ok: true; data: T } | { ok: false; error: string };

async function call<T>(frameId: string, part: string, body?: object): Promise<QueueAnswer<T>> {
  const path = `${CONSTANTS.FRAME_QUEUE_PATH.replace("{frame_id}", encodeURIComponent(frameId))}${part}`;
  try {
    const result = await apiWrite(path, body === undefined ? { method: "GET" } : { method: "POST", body });
    return result.ok ? { ok: true, data: result.data as T } : { ok: false, error: result.error ?? `http_${result.status}` };
  } catch {
    return { ok: false, error: "unreachable" };
  }
}

export const readFrameQueues = (frameId: string) => call<FrameQueues>(frameId, "");
/** The queue as it stands after the edit. */
export const editQueue = (frameId: string, edit: QueueEdit) =>
  call<FrameQueueRead>(frameId, "/edits", edit);
export const skipInQueue = (frameId: string, press: QueuePress) => call<null>(frameId, "/skip", press);
export const showSource = (frameId: string, show: ShowSource) => call<null>(frameId, "/show-now", show);
export const backToNormal = (frameId: string, press: QueuePress) => call<null>(frameId, "/back-to-normal", press);
