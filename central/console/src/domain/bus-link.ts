import { busLinkFact, busLinkState, type Fact, fact } from "../facts.js";
import { hostRow } from "../hostHealth.js";
import type { HostsRead } from "./hosts-read";

type BusLink = Parameters<typeof busLinkFact>[0];

/** The Pi's bus link from the fleet host read, or why there is none (the read is off, unread or failed). */
function readBusLink(hosts: HostsRead | null, deviceId: string): { link: BusLink; readAt: number | undefined } | { why: string } {
  if (hosts === null) return { why: "the fleet host read is not on" };
  const read = hosts.read as { read_at?: number } | null;
  if (read === null) {
    return { why: hosts.failed
      ? `the fleet host read failed: ${hosts.error?.code ?? "unanswered"}`
      : "the fleet host read is not read yet" };
  }
  const row = hostRow(read, deviceId) as { bus_link?: BusLink } | null;
  return { link: row?.bus_link, readAt: read.read_at };
}

/**
 * A Pi's Node API link as the Hardware pages show it, from the one place Central serves it:
 * the fleet host read (the list and the Pi page both hold it; every fact is served once). The
 * read not having happened says so, and is not "the server does not send it".
 */
export function hostsBusLink(hosts: HostsRead | null, deviceId: string): Fact {
  const served = readBusLink(hosts, deviceId);
  if ("why" in served) return fact({ kind: "unknown", why: served.why });
  return busLinkFact(served.link, served.readAt);
}

/**
 * A Pi's connection to Central in words, with its evidence for Details (one-pi-page S3): "Connected
 * to Central for 3 min", "Not connected to Central for 3 min", "Can't tell whether it is connected
 * to Central". The judgement is facts.js `busLinkState`, the one `busLinkFact` renders as the evidence.
 */
export function piConnection(hosts: HostsRead | null, deviceId: string): { sentence: string; evidence: Fact } {
  const evidence = hostsBusLink(hosts, deviceId);
  const served = readBusLink(hosts, deviceId);
  const state = "why" in served ? null : busLinkState(served.link, served.readAt) as { linked: boolean; age: string } | { unknown: string };
  if (state === null || "unknown" in state) return { sentence: "Can't tell whether it is connected to Central", evidence };
  return {
    sentence: state.linked ? `Connected to Central for ${state.age}` : `Not connected to Central for ${state.age}`,
    evidence,
  };
}
