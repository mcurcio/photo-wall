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

/** The numbers the Node last stated, and when Central recorded them (contracts/node_observation.py). */
export interface StatedMetrics {
  received_at: number;
  metrics: readonly { name: string; value: number; unit: string }[];
}

/** What else it last stated of itself, and when Central recorded it (contracts/node_host_facts.py). */
export interface StatedFacts {
  first_received_at: number;
  address?: string | null;
  interface?: string | null;
  link_state?: string | null;
  kernel_release?: string | null;
  reset_cause?: string | null;
  boot?: { failed_units?: readonly string[] | null; failed_units_more?: number | null } | null;
}

/** One Node as Central serves it: its name by the one naming rule and the one a person gave it (null: none), its layers, what a person is needed
 * for on it, and the numbers and facts it last stated (domain/node-readings.ts; null: none). */
export interface ServedNode {
  device_id: string;
  name: string;
  given_name: string | null;
  layers: NodeLayersView;
  needs_you: readonly NeedsYou[];
  host: StatedMetrics | null;
  facts: StatedFacts | null;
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

/** The Node `deviceId` in a hosts read, or null: not read, or Central does not list it (retired or revoked). */
export function servedNode(read: object | null, deviceId: string): ServedNode | null {
  return (read as HostsDocument | null)?.devices.find((node) => node.device_id === deviceId) ?? null;
}
