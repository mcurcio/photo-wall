import type * as React from "react";

import { formatAge } from "../health.js";
import type { PlayerVersionView, ReleasesView } from "../generated/contract";
import { layerEvidence, type NodeDevice } from "../nodeRead.js";
import { FactRow, Note } from "../patterns/fact-row";
import { LinkToOwner } from "../patterns/link-to-owner";
import { formatRoute } from "../routes.js";
import { Disclosure } from "../ui/disclosure";
import { FactLine } from "./fact-line";
import { HostSoftware } from "./host-health";
import type { HostsRead } from "./hosts-read";

/**
 * A Pi's software on its page (one-pi-page S3, §1.1): the version it boots next (its row of the
 * Releases read, which the route hands in), when the photo app was last heard, the host's software
 * facts and the photo app's evidence under Details, and the way to Releases, Install's one home
 * (Open question 1's default).
 */

/** This Pi's row of the Releases read, by Registry Player id; null when not listed or not read. */
export function piVersion(read: ReleasesView | null, playerId: string): PlayerVersionView | null {
  return read?.players.find((player) => player.player_id === playerId) ?? null;
}

/** "Version: boots 1.4.2 from its next boot (chosen for this Pi)" | "(the newest ready release)",
 *  "Version: no release is ready for it to boot", "Version: not read (<why>)". */
export function versionLine(view: PlayerVersionView | null, unread: string | null): string {
  if (unread !== null) return `Version: not read (${unread})`;
  if (view === null) return "Version: not read (Releases does not list this Pi)";
  if (view.version === null) return "Version: no release is ready for it to boot";
  return `Version: boots ${view.version} from its next boot (${view.chosen ? "chosen for this Pi" : "the newest ready release"})`;
}

export interface PiSoftwareProps {
  version: PlayerVersionView | null;
  /** Why the Releases read is not there, or null. */
  unread: string | null;
  node: NodeDevice;
  snapshot: object | null;
  playerId: string;
  hosts: HostsRead | null;
  deviceId: string;
}

/**
 * The Software section's body: `versionLine`, "Photo app: last heard <age>" (nodeRead.js
 * `layerEvidence`'s "app" row), Details (HostSoftware; the photo app's facts and epoch), then the
 * LinkToOwner "Install another version on Releases" → `#/releases`.
 */
export function PiSoftware({ version, unread, node, snapshot, playerId, hosts, deviceId }: PiSoftwareProps): React.JSX.Element {
  const app = layerEvidence({ nodeDevice: node, snapshot, playerId }).find((row) => row.key === "app");
  const heard = app?.facts[0]?.fact;
  return (
    <>
      <p>{versionLine(version, unread)}</p>
      <p>
        {heard?.kind === "reported" && typeof heard.age === "number"
          ? `Photo app: last heard ${formatAge(heard.age)} ago`
          : "Photo app: not heard since it started"}
      </p>
      <Disclosure summary="Details">
        {hosts === null ? <Note>The host's software facts are not read.</Note>
          : <HostSoftware hosts={hosts} deviceId={deviceId} />}
        {app !== undefined && (
          <div role="group" aria-label={app.layer}>
            {app.facts.map((entry, index) => (
              <FactLine key={`${entry.label}-${index}`} label={entry.label} fact={entry.fact} />
            ))}
            {app.details.map((detail) => <FactRow key={detail} tone="set">{detail}</FactRow>)}
          </div>
        )}
      </Disclosure>
      <p>
        <LinkToOwner text="Install another version on Releases" href={formatRoute({ section: "releases" })} />
      </p>
    </>
  );
}
