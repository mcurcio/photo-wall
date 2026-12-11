import { useCallback, useMemo } from "react";

import { apiWrite } from "./apiWrite.js";
import { readError } from "./nodeRead.js";
import { usePolledRead } from "./polledRead.js";

/**
 * The fleet host read (console DDD §63 G12): ONE read of `GET /v1/operator/node/hosts`, every
 * 15 s while the tab is visible, mounted once in the Shell and skipped until sign-in is
 * confirmed (Shell.jsx). It serves each active Node's layers in their own words, what a person is
 * needed for on it, its name, and the numbers and facts it last stated, with Central's own state and
 * Central's read time (central/fleet/node_observations.py). It judges nothing, and neither does its
 * shape's module, domain/hosts-read.ts, which finds one Node in it (`servedNode`: a pure lookup kept
 * out of this module, which reaches the write primitive, so no host view imports a write module: G1).
 *
 * Like the other node reads it goes through `apiWrite(path, {method: "GET"})`, so a failure
 * never touches the session. A failed read KEEPS the last read and names its error beside it;
 * what it holds is then not current, and no view says it is.
 *
 * @typedef {{read: object|null, failed: boolean,
 *            error: import("./nodeRead.js").NodeReadError|null}} FleetHostsRead
 * @typedef {FleetHostsRead & {refresh: () => Promise<void>}} FleetHosts
 */

const CADENCE_MS = 15000;
const NOT_READ = Object.freeze({ read: null, failed: false, error: null });

/**
 * @param {{skip?: boolean}} [options] `skip` reads nothing (sign-in not confirmed)
 * @returns {FleetHosts}
 */
export function useFleetHosts({ skip = false } = {}) {
  const load = useCallback(async (current) => {
    const result = await apiWrite("/v1/operator/node/hosts", { method: "GET" }).catch(() => null);
    if (result?.ok) return Object.freeze({ read: result.data, failed: false, error: null });
    return Object.freeze({ read: current.read, failed: true, error: readError(result) });
  }, []);
  const { value, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, skip, initial: NOT_READ });
  return useMemo(() => ({ ...value, refresh }), [value, refresh]);
}
