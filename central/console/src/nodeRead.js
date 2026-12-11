import { useCallback } from "react";

import { apiWrite } from "./apiWrite.js";
import { usePolledRead } from "./polledRead.js";

/**
 * A Node's own read (console DDD §9-§11; `useNodeDevice`): one box's node records, read only while its page is
 * open — `GET …/node/devices/<id>` (when its host line last stated a value, its boot claims and its
 * newest reboot, domain/reboot.ts `newestReboot`) — every `cadenceMs` through the shared
 * polled read (polledRead.js), never for a retired box (`skip`). Like the fleet host read it goes
 * through `apiWrite(path, {method: "GET"})`, so a failure never touches the session. A failed read
 * KEEPS the last values and reports its error beside them.
 *
 * @typedef {{code: string, status: number|null}} NodeReadError
 * @typedef {{read: object|null, readAt: number|null, error: NodeReadError|null}} NodeDevice
 *   `readAt` is the device read's `read_at` (Central's clock).
 */

export const NO_NODE_RECORD = "no current node record for this box";

const DEFAULT_CADENCE_MS = 5000;
const NOT_READ = Object.freeze({ read: null, readAt: null, error: null });

/**
 * The error a failed node read reports: its code, or the status, or "unanswered" (the
 * release read reports its failures the same way, releases.js).
 *
 * @param {{error: string|null, status: number}|null} result `apiWrite`'s answer, or null
 * @returns {NodeReadError}
 */
export function readError(result) {
  if (result === null) return { code: "unanswered", status: null };
  return { code: result.error ?? String(result.status), status: result.status };
}

/**
 * Read one box's node records while its page is open.
 *
 * @param {string} deviceId
 * @param {{cadenceMs?: number, skip?: boolean}} [options] `skip` (a retired box, an unknown
 *   one) reads nothing
 * @returns {NodeDevice & {refresh: () => Promise<void>, latest: () => NodeDevice}} `refresh`
 *   reads now (after a write); `latest` returns the newest read at call time, so a send
 *   judges what arrived even before React re-renders (fleetCommands.js `sendReboot`)
 */
export function useNodeDevice(deviceId, { cadenceMs = DEFAULT_CADENCE_MS, skip = false } = {}) {
  const base = `/v1/operator/node/devices/${encodeURIComponent(deviceId)}`;
  const load = useCallback(async (current) => {
    const read = await apiWrite(base, { method: "GET" }).catch(() => null);
    return read?.ok ? { read: read.data, readAt: read.data?.read_at ?? null, error: null }
      : { read: current.read, readAt: current.readAt, error: readError(read) };
  }, [base]);
  const { value, refresh, latest } = usePolledRead(load, { cadenceMs, skip, initial: NOT_READ });
  return { ...value, refresh, latest };
}

/** Why nothing of the Node's own read can be said, or null when the read can speak for them. */
export function nodeUnknown(nodeDevice) {
  if (nodeDevice?.read == null) {
    const code = nodeDevice?.error?.code;
    if (code === "node_device_unavailable") return NO_NODE_RECORD;
    return code ? `the node read failed (${code})` : "not read yet";
  }
  return null;
}
