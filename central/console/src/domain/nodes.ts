/**
 * The Nodes as Hardware and a Node's page name them: one row per Node Central has (players.js
 * `playersByDevice`, its records: standing, serial, Frames), joined to what Central serves of it now
 * (the fleet host read: its name, its layers, what a person is needed for). It joins; it judges nothing.
 */
import type { NeedsYou, NodeLayersView } from "../generated/contract";
import { nodeName, type PlayerRow, playersByDevice } from "../players.js";
import { type FedFrame, fedFrame } from "./fed-frame";
import type { HostsNow } from "./hosts-read";

export interface NodeRow {
  deviceId: string;
  /** "Node 3f2a9c" */
  name: string;
  record: PlayerRow;
  retired: boolean;
  /** Each Frame it feeds, by the port it is on. */
  feeds: ReadonlyMap<string, FedFrame>;
  /** Null: Central does not serve it (retired, or not read). */
  layers: NodeLayersView | null;
  needs: readonly NeedsYou[];
}

type NamedFrames = { inventory?: { frames?: readonly { id: string; name?: string | null }[] } } | null;

export function nodeRows(snapshot: object | null, bootFacts: object | null, { last }: HostsNow): NodeRow[] {
  const names = new Map(((snapshot as NamedFrames)?.inventory?.frames ?? []).map((frame) => [frame.id, frame.name ?? null]));
  const served = new Map((last?.devices ?? []).map((node) => [node.device_id, node]));
  return playersByDevice(snapshot, bootFacts as never).map((record) => {
    const node = served.get(record.deviceId);
    return {
      deviceId: record.deviceId, name: node?.name ?? nodeName(record.deviceId, record.serial), record, retired: record.standing === "retired",
      feeds: new Map(record.frames.map(({ frameId, outputId }) =>
        [outputId, fedFrame(frameId, names.get(frameId) || `Frame ${frameId}`)])),
      layers: node?.layers ?? null, needs: node?.needs_you ?? [],
    };
  });
}
