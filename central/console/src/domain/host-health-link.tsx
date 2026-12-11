import type { Severity } from "../design/tokens";
import { OwnerLinks } from "../patterns/link-to-owner";
import { playersByDevice } from "../players.js";
import { formatRoute } from "../routes.js";
import { type HostsRead, servedNode } from "./hosts-read";
import { nodeChip } from "./node-health";

export interface HostHealthLinkProps {
  snapshot: object | null;
  bootFacts?: object | null;
  frameId: string;
  hosts: HostsRead | null;
}

/** A Frame's Pi's own health: Central's word for it, and the Pi's Hardware page. */
export interface FrameHost {
  text: string;
  severity: Severity;
  href: string;
}

/**
 * The bound Pi's own health as Central states it (domain/node-health.ts `nodeChip`): "Pi 3f2a9c · too
 * hot", "Pi 3f2a9c · healthy", and its Hardware page, which explains it. Null for an unbound Frame, and
 * while the shell's fleet host read is skipped (sign-in not confirmed) or has not loaded. A read that
 * failed, or does not list the Pi, says so: "Pi 3f2a9c · host health not read".
 */
export function frameHost({ snapshot, bootFacts = null, frameId, hosts }: HostHealthLinkProps): FrameHost | null {
  if (hosts === null || (hosts.read === null && !hosts.failed)) return null;
  const pi = playersByDevice(snapshot, bootFacts as never).find((row) =>
    row.frames.some((entry) => entry.frameId === frameId));
  if (pi === undefined) return null;
  const node = hosts.failed ? null : servedNode(hosts.read, pi.deviceId);
  const { text, severity } = node === null ? { text: "host health not read", severity: "unknown" as const } : nodeChip(node);
  return { text: `${pi.name} · ${text.charAt(0).toLowerCase()}${text.slice(1)}`, severity,
    href: formatRoute({ section: "hardware", id: pi.deviceId }) };
}

/**
 * A Frame's host link (console DDD §61-§62, design rule H1): ONE read-only link naming
 * {@link frameHost}'s words, leading to the Pi's Hardware page. Wall side only (R4): the Frame
 * page's Overview shows it under Details. Nothing renders when there is nothing to say.
 */
export function HostHealthLink(props: HostHealthLinkProps) {
  const host = frameHost(props);
  if (host === null) return null;
  return <OwnerLinks links={[host]} />;
}
