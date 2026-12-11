import { useId } from "react";
import type * as React from "react";

import type { DisplayLayerView, NeedsYou, NodeLayerView, PortLayerView } from "../generated/contract";
import { portName } from "../health.js";
import { FactRow } from "../patterns/fact-row";
import { LayerStatus } from "../patterns/layer-status";
import { formatRoute } from "../routes.js";
import { dateTime, instantWords } from "../timeWords.js";
import { Button } from "../ui/button";
import { Stack } from "../ui/stack";
import { displayName, displaySays, POWER_CHANGE_WORDS, setTime } from "./display-words";
import type { FedFrame } from "./fed-frame";
import { IDENTIFY, type Identified } from "./hdmi-port";
import { CENTRAL_AWAY } from "./layer-words";
import { portSays } from "./port-words";

/**
 * One HDMI port on its Node's page (decision 0038, step 5) and, inside it, the Display plugged into it:
 * two layers, each in its own words (domain/port-words.ts, display-words.ts). The Frame it feeds is a
 * link, never its state. Its binding is changed on the Frame's page alone; on a free port Identify
 * shows which Display it is.
 */

export interface PortIdentify {
  /** Why it cannot be asked now, under the waiting button; null: it can. */
  reason: string | null;
  busy: boolean;
  /** The last one asked here for this port, as it was answered. */
  said: Identified | null;
  onIdentify: () => void;
}

export interface PortLayerProps {
  port: PortLayerView;
  node: NodeLayerView;
  /** The Frame placed on it; null: none. */
  feeds: FedFrame | null;
  needs: readonly NeedsYou[];
  now: number | null;
  away?: boolean;
  /** Absent: not offered (a port that feeds a Frame, or no Player to ask). */
  identify?: PortIdentify;
  /** When the Player last lost the port (Central's clock); null: no such loss. */
  lost?: number | null;
}

export function PortLayer({ port, node, feeds, needs, now, away = false, identify, lost = null }: PortLayerProps): React.JSX.Element {
  const reasonId = useId();
  const said = away ? CENTRAL_AWAY : portSays(port, {
    needs, feeds, node, wallHref: formatRoute({ section: "wall" }), centralHref: formatRoute({ section: "hardware" }),
  });
  const title = portName(port.output_id);
  const details = port.since === null && lost === null ? undefined : (
    <Stack>
      {port.since !== null && <FactRow label="Stated" tone="reported">{instantWords(port.since, now)}</FactRow>}
      {lost !== null && <FactRow tone="reported">{`The Player last lost this port at ${instantWords(lost, now)}`}</FactRow>}
    </Stack>
  );
  return (
    <LayerStatus title={title} chips={said.chips} receipt={said.receipt} says={said.says} details={details}
      action={!away && identify !== undefined ? (
        <Button disabled={identify.busy || identify.reason !== null} aria-label={`${IDENTIFY} ${title}`}
          aria-describedby={identify.reason === null ? undefined : reasonId} onClick={identify.onIdentify}>
          {IDENTIFY}
        </Button>
      ) : undefined}
      inside={(feeds !== null || port.state === "connected")
        ? <DisplayLayer port={port} feeds={feeds} needs={needs} away={away} /> : undefined}>
      {!away && identify !== undefined && identify.reason !== null && <p id={reasonId}>{identify.reason}</p>}
      {identify !== undefined && identify.said !== null && <p role={identify.said.tone}>{identify.said.text}</p>}
    </LayerStatus>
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
