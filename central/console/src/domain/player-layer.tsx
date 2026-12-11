import type * as React from "react";

import { factText } from "../facts.js";
import type { NeedsYou, NodeLayersView, PlayerDrawnView } from "../generated/contract";
import { ageAt, formatAge } from "../health.js";
import { FactRow } from "../patterns/fact-row";
import { LayerStatus } from "../patterns/layer-status";
import { enrolledFact } from "../players.js";
import { Button } from "../ui/button";
import { Stack } from "../ui/stack";
import { type HostsRead, servedNode } from "./hosts-read";
import { CANT_TELL_CHIP, CENTRAL_AWAY, type LayerWords, partAnchor, SEE_NODE } from "./layer-words";
import { playerSays, RESTART_PLAYER, restartOffered } from "./player-words";
import { DrawnLine } from "./room-lights/drawn-line";

/**
 * A Node's Player on its Node's page (decision 0038): its state in its own words
 * (domain/player-words.ts), Restart Player beside it, and whether it draws with the house's lights.
 * Central serves it on the fleet host read (`layers`); nothing is worked out here.
 */

/** The Node's layers as the fleet host read serves them; null while it holds none of this Node. */
export function layersOf(hosts: HostsRead, deviceId: string): NodeLayersView | null {
  return servedNode(hosts.read, deviceId)?.layers ?? null;
}

/** The Player as Central's Registry holds it: its enrollment and when it was last heard. */
export interface EnrolledPlayer {
  id: string;
  authority_epoch: number;
  last_seen: number | null;
  last_report_at?: number | null;
}

export interface PlayerLayerProps {
  layers: NodeLayersView | null;
  /** The Node's own section on this page (`#/hardware/<id>/node`). */
  nodeHref: string;
  needs: readonly NeedsYou[];
  now: number | null;
  /** Central does not answer: Can't tell, and no fix. */
  away?: boolean;
  /** Something asked of this Node has not ended: the button waits. */
  busy?: boolean;
  onRestart: () => void;
  /** Central's judgement of what it draws its Frames with; undefined: no report yet. */
  drawn?: PlayerDrawnView;
  /** Null: no Player has enrolled on this Node. */
  enrolled: EnrolledPlayer | null;
  /** The snapshot's own time, which the enrollment's ages count to. */
  readAt?: number | null;
  /** A request in progress. */
  children?: React.ReactNode;
}

const NOT_SERVED: LayerWords = { chips: [CANT_TELL_CHIP], says: [SEE_NODE] };

export function PlayerLayer({
  layers, nodeHref, needs, now, away = false, busy = false, onRestart, drawn, enrolled, readAt = null, children,
}: PlayerLayerProps): React.JSX.Element {
  const said = away ? CENTRAL_AWAY : layers === null ? NOT_SERVED : playerSays(layers, { needs, now, nodeHref });
  // Only a Player that draws with something older is worth a line; the rest is evidence.
  const toLookAt = !away && drawn !== undefined && (drawn.state === "behind" || drawn.state === "not-following");
  const heard = enrolled === null ? Number.NaN : ageAt(readAt, enrolled.last_report_at);
  const version = layers?.player.version ?? null;
  return (
    <LayerStatus title="Player" anchor={partAnchor("player")} chips={said.chips} receipt={said.receipt} says={said.says}
      action={!away && layers !== null && restartOffered(layers)
        ? <Button disabled={busy} onClick={onRestart}>{RESTART_PLAYER}</Button> : undefined}
      details={
        <Stack>
          {version !== null && <FactRow label="Software" tone="reported">{version}</FactRow>}
          <FactRow label="Enrollment" tone="set">{enrollment(enrolled, readAt)}</FactRow>
          {enrolled !== null && <FactRow label="Last heard" tone={Number.isNaN(heard) ? "unknown" : "reported"}>
            {Number.isNaN(heard) ? "not since it enrolled" : `${formatAge(Math.max(0, heard))} ago`}
          </FactRow>}
          {enrolled !== null && <FactRow label="Player id" tone="set">{enrolled.id}</FactRow>}
          {!toLookAt && <DrawnLine drawn={drawn} />}
        </Stack>
      }>
      {toLookAt && <DrawnLine drawn={drawn} />}
      {children}
    </LayerStatus>
  );
}

const enrollment = (player: EnrolledPlayer | null, readAt: number | null): string =>
  (player === null ? "No Player has enrolled on this Node." : factText(enrolledFact(player, readAt)));
