import { clock, fact, words } from "../facts.js";
import { hostStart, layerEvidence, type NodeDevice, nodeUnknown } from "../nodeRead.js";
import { FactRow, Note } from "../patterns/fact-row";
import { enrolledFact, type PlayerRow, RETIRED_NOT_READ } from "../players.js";
import { Disclosure } from "../ui/disclosure";
import { piConnection } from "./bus-link";
import { FactLine } from "./fact-line";
import type { HostsRead } from "./hosts-read";

export interface PiLinkProps {
  deviceId: string;
  /** The shell's fleet host read: where Central serves the link. */
  hosts: HostsRead | null;
  node: NodeDevice;
  snapshot: object | null;
  playerId: string | null;
  retired: boolean;
  /** The Pi's row: its identifiers and enrollment under Details. */
  row: PlayerRow;
}

/**
 * The Connection section's body (one-pi-page S3): `piConnection`'s sentence, "Read from Central at
 * 21:04", then Details: the evidence, the host session (layerEvidence "host" row), PiBoot,
 * PiIdentifiers. Retired: "Not read: this Pi is retired".
 */
export function PiConnection({ deviceId, hosts, node, snapshot, playerId, retired, row }: PiLinkProps) {
  if (retired) {
    return (
      <>
        <Note>{RETIRED_NOT_READ}</Note>
        <Disclosure summary="Details">
          <PiIdentifiers row={row} snapshot={snapshot} />
        </Disclosure>
      </>
    );
  }
  const { sentence, evidence } = piConnection(hosts, deviceId);
  const host = layerEvidence({ nodeDevice: node, snapshot, playerId }).find((entry) => entry.key === "host");
  return (
    <>
      <p>{sentence}</p>
      <Note>
        {node.readAt != null ? `Read from Central at ${clock(node.readAt)}`
          : node.error === null ? "Not read from Central yet" : `Not read from Central: ${nodeUnknown(node)}`}
        {node.error !== null && node.read !== null && ", the last read failed"}
      </Note>
      <Disclosure summary="Details">
        <FactLine label="Node API link" fact={evidence} />
        {host !== undefined && (
          <div role="group" aria-label={host.layer}>
            {host.facts.map((entry, index) => (
              <FactLine key={`${entry.label}-${index}`} label={entry.label} fact={entry.fact} />
            ))}
            {host.details.map((detail) => <FactRow key={detail} tone="set">{detail}</FactRow>)}
          </div>
        )}
        <PiBoot node={node} />
        <PiIdentifiers row={row} snapshot={snapshot} />
      </Disclosure>
    </>
  );
}

interface BootClaim { kernel_boot_id: string; offer_refusal?: string | null; first_received_at?: number | null }

/** The start of the box's host line now and the latest node boot offer (moved from PlayerPage's
 *  Boot section, same facts). */
export function PiBoot({ node }: { node: NodeDevice }) {
  const current = hostStart(node);
  const read = node.read as { boot_claims?: BootClaim[]; read_at?: number } | null;
  const [latest] = read?.boot_claims ?? [];
  const offer = latest === undefined || read === null ? null : fact({
    kind: "set",
    value: latest.offer_refusal == null
      ? `Issued for boot ${latest.kernel_boot_id}, not proof the Pi booted`
      : `Refused for boot ${latest.kernel_boot_id}: ${words(latest.offer_refusal)}`,
    receivedAt: latest.first_received_at, readAt: read.read_at,
  });
  return (
    <div role="group" aria-label="Boot">
      <FactLine label="Host line" fact={"fact" in current ? current.fact : current.none} />
      {offer === null
        ? <Note>No node boot offer recorded for this box.</Note>
        : <FactLine label="Node boot offer" fact={offer} />}
    </div>
  );
}

/** Serial (a claim), device id, Registry Player id and authority epoch, and Enrollment
 *  (players.js `enrolledFact`). */
export function PiIdentifiers({ row, snapshot }: { row: PlayerRow; snapshot: object | null }) {
  const player = row.player as { id: string; authority_epoch?: number } | null;
  const readAt = (snapshot as { inventory?: { read_at?: number } } | null)?.inventory?.read_at ?? null;
  return (
    <div role="group" aria-label="Identifiers">
      {row.serial !== null && (
        <FactLine label="Serial" fact={fact({ kind: "claimed", value: `Serial ${row.serial}`, source: "the box" })} />
      )}
      <FactRow tone="set">{`Device ${row.deviceId}`}</FactRow>
      {player !== null && (
        <FactRow tone="set">{`Registry Player ${player.id} · authority epoch ${player.authority_epoch}`}</FactRow>
      )}
      {player !== null && <FactLine label="Enrollment" fact={enrolledFact(player, readAt)} />}
    </div>
  );
}
