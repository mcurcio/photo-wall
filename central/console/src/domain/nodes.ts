/**
 * The Nodes as Hardware and a Node's page name them: one row per Node Central has (players.js
 * `playersByDevice`, its records: standing, serial, Frames), joined to what Central serves of it now
 * (the fleet host read: its name, its layers, what a person is needed for). It joins; it judges nothing.
 */
import type { NeedsYou, NodeLayersView } from "../generated/contract";
import { type PlayerRow, playersByDevice } from "../players.js";
import { type FedFrame, fedFrame, frameNames, UNKNOWN_FRAME } from "./fed-frame";
import type { HostsNow, ServedNode } from "./hosts-read";

export interface NodeRow {
  deviceId: string;
  /** What Central calls it: "Hall Node" (central/fleet/node_names.py). */
  name: string;
  /** The name a person gave it; null: none, or Central has not served it. */
  givenName: string | null;
  record: PlayerRow;
  retired: boolean;
  /** Each Frame it feeds, by the port it is on. */
  feeds: ReadonlyMap<string, FedFrame>;
  /** Null: Central does not serve it (retired, or not read). */
  layers: NodeLayersView | null;
  needs: readonly NeedsYou[];
}

/** From the read its name came from (players.js `nodeName`), so the two never disagree. */
const givenName = ({ player }: PlayerRow, node: ServedNode | undefined): string | null =>
  (player === null ? node?.given_name : (player as { node_given_name?: string | null }).node_given_name) ?? null;

export function nodeRows(snapshot: object | null, bootFacts: object | null, { last }: HostsNow): NodeRow[] {
  const names = frameNames(snapshot);
  const served = new Map((last?.devices ?? []).map((node) => [node.device_id, node]));
  return playersByDevice(snapshot, bootFacts as never).map((record) => {
    const node = served.get(record.deviceId);
    return {
      deviceId: record.deviceId, name: record.name, givenName: givenName(record, node), record, retired: record.standing === "retired",
      feeds: new Map(record.frames.map(({ frameId, outputId }) =>
        [outputId, fedFrame(frameId, names.get(frameId) ?? UNKNOWN_FRAME)])),
      layers: node?.layers ?? null, needs: node?.needs_you ?? [],
    };
  });
}
