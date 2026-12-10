import type * as React from "react";

import { formatAge } from "../health.js";
import type { PlayerVersionView, ReleasesView } from "../generated/contract";
import { layerEvidence, type NodeDevice } from "../nodeRead.js";
import { FactRow, Note } from "../patterns/fact-row";
import { formatRoute } from "../routes.js";
import { Disclosure } from "../ui/disclosure";
import { Link } from "../ui/link";
import { FactLine } from "./fact-line";
import { HostSoftware } from "./host-health";
import type { HostsRead } from "./hosts-read";

/**
 * A Pi's software on its page: the version it boots next (its row of the
 * Releases read, which the route hands in), when the photo app was last heard, the host's software
 * facts and the photo app's evidence under Details, and the way to Releases, Install's one home
 * (Open question 1's default).
 */

/** This Pi's row of the Releases read, by Registry Player id; null when not listed or not read. */
export function piVersion(read: ReleasesView | null, playerId: string): PlayerVersionView | null {
  return read?.players.find((player) => player.player_id === playerId) ?? null;
}

/** The Releases read as the page holds it: its view (null until one arrives) and whether the last
 *  read failed. */
export interface ReleasesRead { read: ReleasesView | null; failed: boolean }

/** "Version: boots 1.4.2 from its next boot (chosen for this Pi)" | "(the newest ready release)",
 *  "Version: no release is ready for it to boot", "Version: not read yet", "Version: not read
 *  (<why>)". The last good read stands while a later one fails. */
export function versionLine(view: PlayerVersionView | null, releases: ReleasesRead): string {
  if (releases.read === null) {
    return releases.failed ? "Version: not read (Central did not answer; it is asked again shortly)" : "Version: not read yet";
  }
  if (view === null) return "Version: not read (Releases does not list this Pi)";
  if (view.version === null) return "Version: no release is ready for it to boot";
  return `Version: boots ${view.version} from its next boot (${view.chosen ? "chosen for this Pi" : "the newest ready release"})`;
}

export interface PiSoftwareProps {
  version: PlayerVersionView | null;
  /** The Releases read, for when it is not there. */
  releases: ReleasesRead;
  node: NodeDevice;
  snapshot: object | null;
  playerId: string;
  hosts: HostsRead | null;
  deviceId: string;
}

/**
 * The Software section's body: `versionLine`, "Photo app: last heard <age>" (nodeRead.js
 * `layerEvidence`'s "app" row), Details (HostSoftware; the photo app's facts and epoch), then the
 * link "Install another version on Releases ›" → `#/releases`.
 */
export function PiSoftware({ version, releases, node, snapshot, playerId, hosts, deviceId }: PiSoftwareProps): React.JSX.Element {
  const app = layerEvidence({ nodeDevice: node, snapshot, playerId }).find((row) => row.key === "app");
  const heard = app?.facts[0]?.fact;
  return (
    <>
      <p>{versionLine(version, releases)}</p>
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
        <Link href={formatRoute({ section: "releases" })} onward>Install another version on Releases</Link>
      </p>
    </>
  );
}
