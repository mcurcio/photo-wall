import type * as React from "react";

import type { DisplayLayerView, NeedsYou, NodeLayerView, PortLayerView } from "../generated/contract";
import { portName } from "../health.js";
import { FactRow, Note } from "../patterns/fact-row";
import { LayerStatus } from "../patterns/layer-status";
import { formatRoute } from "../routes.js";
import { dateTime, instantWords } from "../timeWords.js";
import { Stack } from "../ui/stack";
import { displayName, displaySays, POWER_CHANGE_WORDS, setTime } from "./display-words";
import type { FedFrame } from "./fed-frame";
import { CENTRAL_AWAY, partAnchor } from "./layer-words";
import { FRAMES_OWN_TIME, portSays } from "./port-words";
import type { ReadinessFailure } from "./readiness-words";

/**
 * One HDMI port on its Node's page (decision 0038, step 5) and, inside it, the Display plugged into it:
 * two layers, each in its own words (domain/port-words.ts, display-words.ts). The Frame it feeds is a
 * link, never its state. Its binding is changed on the Frame's page alone.
 */

export interface PortLayerProps {
  port: PortLayerView;
  node: NodeLayerView;
  /** The Frame placed on it; null: none. */
  feeds: FedFrame | null;
  needs: readonly NeedsYou[];
  now: number | null;
  away?: boolean;
  /** When the Player last lost the port (Central's clock); null: no such loss. */
  lost?: number | null;
  /** This page's Player (its route's part), where it is restarted. */
  playerHref: string;
  /** The newest photo the Player could not get ready for the Frame here; null: none, or the Node is not reached. */
  notReady?: ReadinessFailure | null;
}

export function PortLayer({ port, node, feeds, needs, now, away = false, lost = null, playerHref, notReady = null }: PortLayerProps): React.JSX.Element {
  const said = away ? CENTRAL_AWAY : portSays(port, {
    needs, feeds, node, wallHref: formatRoute({ section: "wall" }), centralHref: formatRoute({ section: "hardware" }), playerHref, now,
  });
  const title = portName(port.output_id);
  // The Node's time stands in the line above: whose a Frame's own time is, for whoever compares them.
  const timed = !away && port.no_picture?.since != null;
  const details = port.since === null && lost === null && notReady === null && !timed ? undefined : (
    <Stack>
      {port.since !== null && <FactRow label="Stated" tone="reported">{instantWords(port.since, now)}</FactRow>}
      {lost !== null && <FactRow tone="reported">{`The Player last lost this port at ${instantWords(lost, now)}`}</FactRow>}
      {notReady !== null && (
        <FactRow label={notReady.age === null ? "Last photo not ready" : `Last photo not ready, ${notReady.age} ago`}
          tone="reported">{notReady.text}</FactRow>
      )}
      {timed && <Note>{FRAMES_OWN_TIME}</Note>}
    </Stack>
  );
  return (
    <LayerStatus title={title} anchor={partAnchor(port.output_id)} chips={said.chips} receipt={said.receipt} says={said.says} details={details}
      inside={(feeds !== null || port.state === "connected")
        ? <DisplayLayer port={port} feeds={feeds} needs={needs} away={away} /> : undefined} />
  );
}

export interface DisplayLayerProps {
  port: PortLayerView;
  feeds: FedFrame | null;
  needs: readonly NeedsYou[];
  away?: boolean;
}

/** The Display on a port, drawn inside it: its own last answer, and when that was. */
export function DisplayLayer({ port, feeds, needs, away = false }: DisplayLayerProps): React.JSX.Element {
  const { display } = port;
  const said = away ? CENTRAL_AWAY : displaySays(port, { feeds, needs });
  return (
    <LayerStatus title="Display" name={displayName(display)} chips={said.chips} receipt={said.receipt} says={said.says}
      details={hasDetails(display) ? <DisplayDetails display={display} /> : undefined} />
  );
}

const hasDetails = ({ identity, last_answered: answered, last_power_change: change }: DisplayLayerView): boolean =>
  identity !== null || answered !== null || change !== null;

function DisplayDetails({ display: { identity, last_answered: answered, last_power_change: change } }: { display: DisplayLayerView }) {
  return (
    <Stack>
      {identity !== null && (
        <>
          <FactRow label="Maker" tone="reported">{identity.maker}</FactRow>
          <FactRow label="Product" tone="reported">{String(identity.product)}</FactRow>
          {identity.serial !== null && <FactRow label="Serial" tone="reported">{String(identity.serial)}</FactRow>}
        </>
      )}
      {answered !== null && <FactRow label="Last answered" tone="reported">{`${dateTime(setTime(answered))} by the Node's clock`}</FactRow>}
      {change !== null && <FactRow label="Last power change" tone="reported">{POWER_CHANGE_WORDS[change]}</FactRow>}
    </Stack>
  );
}
