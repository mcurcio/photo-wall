import type * as React from "react";

import { type Fact, fact } from "../facts.js";
import type { NodeLayersView } from "../generated/contract";
import { hostRow } from "../hostHealth.js";
import { FactRow, Note } from "../patterns/fact-row";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { Disclosure } from "../ui/disclosure";
import { Inline, Stack } from "../ui/stack";
import { StatusChip } from "../ui/status-chip";
import { FactLine } from "./fact-line";
import type { HostsRead } from "./hosts-read";
import {
  NODE_REACH_WORDS, PLAYER_NOTES, PLAYER_SEVERITY, PLAYER_WORDS, playerUnknown, RESTART_PLAYER, restartOffered,
} from "./player-words";

/**
 * A Node's Player on the Pi page (decision 0038): its state in its own words, what is wrong with it,
 * its software version, and Restart Player. Central serves it on the fleet host read (`layers`);
 * nothing is worked out here.
 */

/** The Node's layers as the fleet host read serves them; null while it holds none of this Pi. */
export function layersOf(hosts: HostsRead, deviceId: string): NodeLayersView | null {
  const row = hostRow(hosts.read, deviceId) as { layers?: NodeLayersView } | null;
  return row?.layers ?? null;
}

const reachFact = ({ node }: NodeLayersView): Fact =>
  fact({ kind: "derived", value: NODE_REACH_WORDS[node.reach], basis: "Central's link to it and its first read since it started" });

export interface PiPlayerProps {
  /** `layersOf`; null: not read. */
  layers: NodeLayersView | null;
  /** Something asked of this Pi has not ended: Restart Player waits. */
  busy: boolean;
  onRestart(): void;
}

/**
 * The Player section's body: its state as a chip with when the Node said it, each note, why it
 * cannot tell, "Software: <version>", Restart Player (while `restartOffered`: with or without
 * Frames, running or stopped), and under Details the Node: whether Central reaches it, its release
 * and its boot.
 */
export function PiPlayer({ layers, busy, onRestart }: PiPlayerProps): React.JSX.Element {
  if (layers === null) return <Note>The Player's state is not read yet.</Note>;
  const { node, player } = layers;
  const unknown = playerUnknown(layers);
  return (
    <Stack>
      <Inline>
        <StatusChip severity={PLAYER_SEVERITY[player.state]}>{PLAYER_WORDS[player.state]}</StatusChip>
        {player.since !== null && <Note>{`Stated ${sinceTime(player.since)}`}</Note>}
      </Inline>
      {player.notes.map((note) => <FactRow key={note} label="Problem" tone="reported">{PLAYER_NOTES[note]}</FactRow>)}
      {unknown !== null && <Note>{unknown}</Note>}
      {player.version !== null && <FactRow label="Software" tone="reported">{player.version}</FactRow>}
      {restartOffered(layers) && (
        <Inline><Button disabled={busy} onClick={onRestart}>{RESTART_PLAYER}</Button></Inline>
      )}
      <Disclosure summary="Details">
        <FactLine label="Node" fact={reachFact(layers)} />
        <FactRow label="Node release" tone="reported">{node.version ?? "Not known"}</FactRow>
        <FactRow label="Node boot" tone="reported">{node.boot ?? "Not known"}</FactRow>
      </Disclosure>
    </Stack>
  );
}
