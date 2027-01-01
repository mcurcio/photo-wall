/**
 * A free HDMI port as the Frame's Hardware tab offers it: each choice says by itself which one it is,
 * "Hall Node · HDMI 1 · Samsung 55"", so two Displays of one model are told apart by their Node and
 * port. The Display and the Node's reach are Central's host read's; nothing is judged here. Pure.
 */
import { portName } from "../health.js";
import { nodeName } from "../players.js";
import { displayName } from "./display-words.ts";
import { nodeSaid } from "./fed-frame.ts";
import { hostsNow, type HostsRead, servedNode } from "./hosts-read.ts";
import { NODE_REACH_WORDS } from "./node-words.ts";

export const NO_DISPLAY_SEEN = "no display seen";

export interface PortChoice {
  /** "Hall Node · HDMI 1 · Samsung 55""; without the Display while nobody says what it is. */
  label: string;
  /** "HDMI 1 of Hall Node", in a sentence. */
  named: string;
  /** "Offline"; null: it is online, or Central does not say. */
  reach: string | null;
}

export function portChoice(
  snapshot: object | null, hosts: HostsRead | null, bootFacts: object | null, deviceId: string, outputId: string,
): PortChoice {
  const now = hostsNow(hosts);
  const layers = servedNode(now.last, deviceId)?.layers;
  const port = layers?.ports.find((each) => each.output_id === outputId);
  const name = nodeSaid(nodeName(snapshot, bootFacts as Parameters<typeof nodeName>[1], deviceId));
  const reach = now.state === "read" ? layers?.node.reach : undefined;
  // A Node nobody hears from says nothing of its port: not that no display was seen there.
  const display = port === undefined ? undefined : displayName(port.display) ?? (reach === "online" ? NO_DISPLAY_SEEN : undefined);
  return {
    label: [name, portName(outputId), ...(display === undefined ? [] : [display])].join(" · "),
    named: `${portName(outputId)} of ${name}`,
    reach: reach === undefined || reach === "online" ? null : NODE_REACH_WORDS[reach],
  };
}
