import type * as React from "react";

import { fact } from "../facts.js";
import { EntityHeader } from "../patterns/entity-header";
import type { Verdict } from "../patterns/health-badge";
import type { PlayerRow } from "../players.js";
import { formatRoute } from "../routes.js";
import { FactLine } from "./fact-line";

export interface PiHeaderProps {
  row: PlayerRow;
  headingRef?: React.Ref<HTMLHeadingElement>;
  /** The Pi's host verdict (`hostVerdict(judgeHost(hosts, deviceId).health)`), null with no host read. */
  verdict: Verdict | null;
  /** The header's actions (EntityHeader `actions`). */
  actions?: React.ReactNode;
  /** "Feeds:" links. */
  children?: React.ReactNode;
}

/**
 * The Pi header (one-pi-page §1.1): its name as the page's `h1`, its host verdict, its standing in
 * the owner's words (Central's record), the way back to the Hardware list, its "Feeds:" links and
 * its actions. Its serial (the box's claim) is under Connection › Details (`PiIdentifiers`).
 */
export function PiHeader({ row, headingRef, verdict, actions, children }: PiHeaderProps) {
  return (
    <EntityHeader title={row.name} level={1} headingRef={headingRef} status={verdict} actions={actions}
      back={{ text: "All Pis", href: formatRoute({ section: "hardware" }) }}>
      <FactLine label="Standing" fact={fact({ kind: "set", value: row.standingLabel })} />
      {children}
    </EntityHeader>
  );
}
