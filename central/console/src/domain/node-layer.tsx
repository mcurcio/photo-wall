import type * as React from "react";

import { words } from "../facts.js";
import type { NeedsYou, NodeLayersView, NodeRebootView, ReleaseView } from "../generated/contract";
import { FactGroup, FactRow, Note } from "../patterns/fact-row";
import { LayerStatus } from "../patterns/layer-status";
import { StepProgress } from "../patterns/step-progress";
import { formatRoute } from "../routes.js";
import { dateTime, instantWords } from "../timeWords.js";
import { Button } from "../ui/button";
import { Disclosure } from "../ui/disclosure";
import { Link } from "../ui/link";
import { Stack } from "../ui/stack";
import { CENTRAL_AWAY, type LayerWords, CANT_TELL_CHIP, partAnchor } from "./layer-words";
import type { ServedNode } from "./hosts-read";
import { readings } from "./node-readings";
import { nodeSays, onAnOlderRelease } from "./node-words";
import { type NodeUpdate } from "./releases/model";
import { RebootProblem } from "./reboot-problem";
import { rebootAskedAt, rebootSteps, rebootWords } from "./reboot";

/**
 * The Node itself on its page (decision 0038): whether Central reaches it, how it is, what kind it is
 * and which release it runs, in the words it states (domain/node-words.ts), with Reboot beside them;
 * its newest reboot, a person's or an Install's, from Central's one judgement of it; and its readings
 * under Details, as values. Nothing is worked out here.
 */

export const REBOOT_NODE = "Reboot the Node";
const OWN_PAGE = "See the page this Node serves itself";

/** Central served the host read without it: no serial, so nothing it states can be told to be its. */
const NOT_SERVED: LayerWords = { chips: [CANT_TELL_CHIP],
  says: [{ text: "Central never saw it start from the network, so it has nothing from it." }] };

/** What Central records of it, whether or not it is reached. */
export interface NodeRecords {
  serial: string | null;
  deviceId: string;
  /** As Central serves it: its readings and the parts that stopped. */
  node: ServedNode | null;
  /** The newest boot offer, from its own read. */
  offer: BootClaim | null;
}

/** A boot offer as the device read serves it (`boot_claims`). */
export interface BootClaim { kernel_boot_id: string; offer_refusal?: string | null; first_received_at?: number | null }

export interface NodeLayerProps {
  /** Its layers as Central serves them now; null: not served (`away` says why, or it has no serial). */
  layers: NodeLayersView | null;
  needs: readonly NeedsYou[];
  now: number | null;
  /** Central does not answer: Can't tell, no fix, and the last values under Details alone. */
  away?: boolean;
  records: NodeRecords;
  /** Its version as Releases has it (`nodeUpdate`); null: not read. */
  update?: NodeUpdate | null;
  /** Its newest reboot (`newestReboot`); null: none kept, or not read. */
  reboot?: NodeRebootView | null;
  /** This page shows that reboot's steps already (it was asked here): they are not drawn twice. */
  rebootShown?: boolean;
  /** The last Releases read failed: `update` is what it said before, so nothing is offered from it. */
  releasesUnread?: boolean;
  /** Something asked of this Node has not ended, whoever asked it: the button waits. */
  busy?: boolean;
  onReboot: () => void;
  /** Install the release its page offers. */
  onInstall?: (offer: ReleaseView) => void;
  /** A request in progress. */
  children?: React.ReactNode;
}

export function NodeLayer({
  layers, needs, now, away = false, records, update = null, releasesUnread = false, reboot = null, rebootShown = false, busy = false, onReboot, onInstall, children,
}: NodeLayerProps): React.JSX.Element {
  const said = away ? CENTRAL_AWAY : layers === null ? NOT_SERVED
    : nodeSays(layers, { needs, now, centralHref: formatRoute({ section: "hardware" }) });
  const node = layers?.node ?? null;
  const current = !away && node !== null;
  // Offered while Central hears it: an Install restarts it.
  const offer = current && node.reach === "online" && !releasesUnread ? update?.offer ?? null : null;
  const page = node !== null && onAnOlderRelease(node) ? null : ownPage(records.node);
  return (
    <LayerStatus title="Node" anchor={partAnchor("node")} chips={said.chips} receipt={said.receipt} says={said.says}
      // A reboot names the start of the Node it ends, so one that states none is not offered it.
      action={current && (node.boot !== null || offer !== null) ? (
        <>
          {offer !== null && (
            <Button variant="primary" disabled={busy} onClick={() => onInstall?.(offer)}>{`Install ${offer.version}…`}</Button>
          )}
          {node.boot !== null && <Button disabled={busy} onClick={onReboot}>{REBOOT_NODE}</Button>}
        </>
      ) : undefined}
      details={<NodeDetails layers={layers} records={records} reboot={reboot} now={now} />}>
      {current && node.reach === "online" && (
        <p>
          {[node.kind, node.version === null ? null : `Version ${node.version}`].filter((each) => each !== null)
            .map((each) => `${each} · `).join("")}
          <Link href={formatRoute({ section: "releases" })} onward>
            {onAnOlderRelease(node) ? "Install a newer version on Releases" : "Install another version on Releases"}
          </Link>
        </p>
      )}
      {current && update !== null && <VersionNews update={update} offer={offer} />}
      {current && releasesUnread && <Note>Whether a newer release is ready was not read. See Releases.</Note>}
      {page !== null && <p><Link href={page} onward>{OWN_PAGE}</Link></p>}
      {current && reboot !== null && !rebootShown && rebootOpen(reboot, node.version) && <NodeReboot reboot={reboot} untold={onAnOlderRelease(node)} />}
      {children}
    </LayerStatus>
  );
}

/** What is new about its version, by Central's own record, so told of a Node nobody hears too: an Install under way, one it went back from, the release it starts next
 * and a newer one to install. */
function VersionNews({ update: { install, wentBack, next }, offer }: { update: NodeUpdate; offer: ReleaseView | null }) {
  return (
    <>
      {wentBack !== null && <p>{wentBack}</p>}
      {install !== null ? <Note live>{`${install}.`}</Note> : next !== null && <p>{`Starts ${next} at its next reboot.`}</p>}
      {offer !== null && <p>{`${offer.version} is available.`}</p>}
    </>
  );
}

/** The page the Node serves about itself, at the address it last stated (decision 0055); null: none stated.
 * Offered whatever Central makes of the Node: it answers while Central does not. */
const ownPage = (node: ServedNode | null): string | null =>
  (node?.facts?.address ? `http://${node.facts.address}/` : null);

/** Whether a reboot still has something to say: it has not ended well, and an Install's version has
 * not arrived by another start meanwhile. */
function rebootOpen(reboot: NodeRebootView, version: string | null): boolean {
  return reboot.state !== "done" && (reboot.version === null || reboot.version !== version);
}

const asked = (reboot: NodeRebootView): string => {
  const at = rebootAskedAt(reboot);
  return at === null ? "" : ` ${dateTime(at)}`;
};

/** The newest reboot's steps, whoever asked it: another page, another person or an Install. */
function NodeReboot({ reboot, untold }: { reboot: NodeRebootView; untold: boolean }) {
  const ended = reboot.state === "failed" || reboot.state === "late";
  const title = reboot.version === null ? `Reboot asked${asked(reboot)}` : `Reboot for ${reboot.version}, asked${asked(reboot)}`;
  return (
    <Stack label={title}>
      <Note>{title}</Note>
      <StepProgress label={title} steps={rebootSteps(reboot)} told={ended} />
      {ended && <RebootProblem reboot={reboot} untold={untold} />}
    </Stack>
  );
}

/** The Node's identity and evidence: the one place a unit name or a raw fault token is shown. */
function NodeDetails({ layers, records, reboot, now }: {
  layers: NodeLayersView | null; records: NodeRecords; reboot: NodeRebootView | null; now: number | null;
}) {
  const node = layers?.node ?? null;
  const { statedAt, values, every } = readings(records.node);
  const stopped = stoppedParts(records.node);
  const offer = records.offer;
  return (
    <Stack>
      <NodeIdentity serial={records.serial} deviceId={records.deviceId} />
      {node?.boot != null && <FactRow label="This start" tone="reported">{node.boot}</FactRow>}
      {node?.start?.failed != null && <FactRow label="Why its start stopped" tone="reported">{node.start.failed.reason}</FactRow>}
      {stopped !== null && <FactRow label="Parts that stopped" tone="reported">{stopped}</FactRow>}
      {reboot !== null && <RebootFacts reboot={reboot} untold={node !== null && onAnOlderRelease(node)} />}
      {offer !== null && (
        <FactRow label="Last boot offer" tone="set">
          {[offer.offer_refusal == null ? `given for start ${offer.kernel_boot_id}`
            : `refused for start ${offer.kernel_boot_id}: ${words(offer.offer_refusal)}`,
          offer.first_received_at == null ? null : instantWords(offer.first_received_at, now)]
            .filter((each) => each !== null).join(" · ")}
        </FactRow>
      )}
      <FactGroup title="Readings">
        {statedAt === null && values.length === 0 ? <Note>None stated.</Note> : (
          <>
            {statedAt !== null && <Note>{`Stated ${instantWords(statedAt, now)}`}</Note>}
            {values.map(({ label, text }) => <FactRow key={label} label={label} tone="reported">{text}</FactRow>)}
            {every.length > 0 && (
              <Disclosure summary="Every reported value">
                <ul aria-label="Every reported value">{every.map((line, index) => <li key={`${index}-${line}`}>{line}</li>)}</ul>
              </Disclosure>
            )}
          </>
        )}
      </FactGroup>
    </Stack>
  );
}

/** What identifies a Node, the same under a retired one's Details. */
export function NodeIdentity({ serial, deviceId }: { serial: string | null; deviceId: string }) {
  return (
    <>
      {serial !== null && <FactRow label="Serial" tone="claimed">{serial}</FactRow>}
      <FactRow label="Device id" tone="set">{deviceId}</FactRow>
    </>
  );
}

/** The units the Node lists as stopped, by name; null: none, or not stated. */
function stoppedParts(node: ServedNode | null): string | null {
  const boot = node?.facts?.boot;
  const units = boot?.failed_units ?? [];
  const more = boot?.failed_units_more ?? 0;
  if (units.length === 0 && more === 0) return null;
  return [...units, ...(more > 0 ? [`${more} more`] : [])].join(" · ");
}

/** The newest reboot as Central recorded it. */
function RebootFacts({ reboot, untold }: { reboot: NodeRebootView; untold: boolean }) {
  return (
    <>
      <FactRow label="Newest reboot" tone="set">{`${rebootWords(reboot, untold)}, asked${asked(reboot)} by ${reboot.by}`}</FactRow>
      <FactRow label="Reason" tone="set">{reboot.reason}</FactRow>
      <FactRow label="Request" tone="set">{reboot.request_id}</FactRow>
    </>
  );
}
