import type { CentralLayerView, NeedsYou, NeedsYouCount, NodeLayersView } from "../generated/contract";

/**
 * The shell's fleet host read as the host views use it (fleetHosts.js `FleetHostsRead`), typed
 * here so no host view imports the polling module, which reaches the write primitive (G1,
 * tests/test_console_routes_r4.py).
 */
export interface HostsRead {
  read: object | null;
  failed: boolean;
  error: { code: string; status: number | null } | null;
  /** Read again now. */
  refresh?: () => Promise<void>;
}

/** One Node as Central serves it: its name by the one naming rule, its layers, and what a person is
 * needed for on it. Its metrics and facts are hostHealth.js's to read. */
export interface ServedNode {
  device_id: string;
  name: string;
  layers: NodeLayersView;
  needs_you: readonly NeedsYou[];
}

/** What the read says now of Central and of every Node (central/fleet/node_observations.py). */
export interface HostsDocument {
  read_at: number;
  central: CentralLayerView;
  needs_you: NeedsYouCount;
  devices: readonly ServedNode[];
}

/**
 * Where the read stands: `loading` before its first answer (or before sign-in), `away` when the newest
 * one did not answer (`last`: the one before it, if any), else `read`. While it is away nothing it last
 * said is shown as current.
 */
export type HostsNow =
  | { state: "loading"; last: null }
  | { state: "away"; last: HostsDocument | null }
  | { state: "read"; last: HostsDocument };

export function hostsNow(hosts: HostsRead | null): HostsNow {
  const last = (hosts?.read ?? null) as HostsDocument | null;
  if (hosts?.failed) return { state: "away", last };
  return last === null ? { state: "loading", last } : { state: "read", last };
}
