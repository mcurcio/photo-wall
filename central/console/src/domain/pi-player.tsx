import type * as React from "react";

import type { NodeLayersView } from "../generated/contract";
import { hostRow } from "../hostHealth.js";
import { FactRow, Note } from "../patterns/fact-row";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { Inline, Stack } from "../ui/stack";
import { StatusChip } from "../ui/status-chip";
import type { HostsRead } from "./hosts-read";
import { PLAYER_NOTES, PLAYER_SEVERITY, playerUnknown, playerWords, RESTART_PLAYER, restartOffered } from "./player-words";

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

export interface PiPlayerProps {
  /** `layersOf`; null: not read. */
  layers: NodeLayersView | null;
  /** Something asked of this Pi has not ended: Restart Player waits. */
  busy: boolean;
  onRestart(): void;
}

/**
 * The Player section's body: its state as a chip (a stopped one with why) with when the Node said it,
 * each note, why it cannot tell, "Software: <version>" and Restart Player (while `restartOffered`:
 * with or without Frames, running or stopped). What the Node itself says is domain/pi-node.tsx's.
 */
export function PiPlayer({ layers, busy, onRestart }: PiPlayerProps): React.JSX.Element {
  if (layers === null) return <Note>The Player's state is not read yet.</Note>;
  const { player } = layers;
  const unknown = playerUnknown(layers);
  return (
    <Stack>
      <Inline>
        <StatusChip severity={PLAYER_SEVERITY[player.state]}>{playerWords(player)}</StatusChip>
        {player.since !== null && <Note>{`Stated ${sinceTime(player.since)}`}</Note>}
      </Inline>
      {player.notes.map((note) => <FactRow key={note} label="Problem" tone="reported">{PLAYER_NOTES[note]}</FactRow>)}
      {unknown !== null && <Note>{unknown}</Note>}
      {player.version !== null && <FactRow label="Software" tone="reported">{player.version}</FactRow>}
      {restartOffered(layers) && (
        <Inline><Button disabled={busy} onClick={onRestart}>{RESTART_PLAYER}</Button></Inline>
      )}
    </Stack>
  );
}
