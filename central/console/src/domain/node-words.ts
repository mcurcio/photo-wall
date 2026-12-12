/**
 * The console's one home for the Node's own layer in words (decision 0038; design language §6): whether
 * Central reaches it, what it says is wrong with it and how far its start got, each an exhaustive
 * `Record` over the generated contract, so a fault or a step Central adds and this module does not say
 * fails the typecheck. Nothing here works a state out: the page shows what the Node stated. Pure.
 */
import type {
  NeedsYou, NodeFault, NodeLayersView, NodeLayerView, NodeNeed, StartStep, StartStepName,
} from "../generated/contract.ts";
import { shortfall } from "../health.js";
import type { LayerChip, LayerSay } from "../patterns/layer-status.tsx";
import { instantWords } from "../timeWords.js";
import { CANT_TELL, CANT_TELL_CHIP, type LayerWords, SEE_NODE } from "./layer-words.ts";
import { badSeverity } from "./need-severity.ts";

export type NodeReach = NodeLayerView["reach"];

export const NODE_REACH_WORDS: Record<NodeReach, string> = {
  online: "Online",
  offline: "Offline",
  cant_tell: CANT_TELL,
};

export const NODE_HEALTHY = "Healthy";
const NODE_STARTING = "Starting";

const NODE_FAULTS: Record<NodeFault, string> = {
  too_hot: "Too hot",
  low_power: "Low power",
  storage_low: "Storage low",
  clock_not_set: "Clock not set",
  start_failed: "Could not start fully",
  part_stopped: "Part of its software stopped",
};

/** Every word a person may be needed for on the Node itself. */
export const NODE_WORDS: Record<NodeNeed["word"], string> = { offline: NODE_REACH_WORDS.offline, ...NODE_FAULTS };

/** What each fault means and what to do about it; a start that failed has its own (`startFailed`). */
const FAULT_SAYS: Record<Exclude<NodeFault, "start_failed">, string> = {
  too_hot: "Too hot: it slows itself down. Give it more air, or a cooler place.",
  low_power: "Low power: its power supply does not give enough. Use the one made for it, and check the cable.",
  storage_low: "Storage low: it is nearly out of room to work in. A reboot empties it.",
  clock_not_set: "Clock not set: it has no time from the network. Check that the network lets it reach a time server.",
  part_stopped: "Something it needs has stopped, and a reboot starts it again. Details names it.",
};

/** What the Node does in each step of its start; null once it is done. */
export const START_STEPS: Record<StartStepName, string | null> = {
  handoff: "taking over from the network start",
  storage: "preparing its storage",
  prepare_player: "preparing the Player",
  done: null,
};

/** Why its first step failed, by the fault token the Node gives (appliance/boot/node_bootstrap.py
 * `materialize_handoff`, what it refuses once the Node can speak; appliance/kernel/node_start.py
 * UNIT_FAILED). One this does not word (an `os:` error) is said to be under Details. */
export const START_FAULTS: Readonly<Record<string, string>> = {
  node_measured_base_abi_mismatch: "the base system it started is not the one its release is made for",
  node_measured_graphics_abi_mismatch: "its display software is not the one its release is made for",
  node_base_marker_invalid: "its base system does not say what it is",
  node_base_marker_ownership: "what its base system says of itself cannot be trusted",
  unit_failed: "the step stopped without saying why",
};

const sentence = (words: string) => `${words.charAt(0).toUpperCase()}${words.slice(1)}.`;

/** Why the start stopped, with its numbers when it gives them. */
function startFailed({ step, failed }: StartStep): string {
  const lead = `${NODE_FAULTS.start_failed}: `;
  const at = `it stopped while ${START_STEPS[step] ?? "starting"}.`;
  if (failed === null) return `${lead}${at}`;
  const { needed_bytes: needed, room_bytes: room, reason } = failed;
  if (needed !== null && room !== null) {
    const [needs, has] = shortfall(needed, room);
    return `${lead}${at} It needs ${needs} and has ${has}.`;
  }
  return Object.hasOwn(START_FAULTS, reason) ? `${lead}${START_FAULTS[reason]}.` : `${lead}${at} Details has the reason.`;
}

/** What it does now in its start, while it is neither done nor stopped. */
const startingLine = (start: StartStep | null): string | null =>
  (start === null || start.failed !== null ? null : START_STEPS[start.step]);

/** Online, and it has said nothing of itself: it runs a release from before it could. */
export const onAnOlderRelease = (node: NodeLayerView): boolean => node.reach === "online" && node.boot === null;

/** Whether the Node's own section says why another layer on it cannot be told: it is not reached, it runs
 * an older release, its start has not got that far, or it lists a part that stopped. */
export function nodeExplains(node: NodeLayerView): boolean {
  return node.reach !== "online" || node.boot === null || (node.start !== null && node.start.step !== "done")
    || (node.wrong !== "cant_tell" && node.wrong.includes("part_stopped"));
}

/** Why a layer reads Can't tell: in the Node's section when that explains it, else what the Node's silence
 * on it comes to. `stated`: it has spoken of the layer since this Central heard it. */
export const unknownWhy = (node: NodeLayerView, stated: boolean, words: { never: string; now: string }): LayerSay =>
  (nodeExplains(node) ? SEE_NODE : { text: stated ? words.now : words.never });

export interface NodeContext {
  needs: readonly NeedsYou[];
  /** When Central read it (its clock); null: not known. */
  now: number | null;
  /** The Hardware list, where Central says how it is itself. */
  centralHref: string;
}

/** The Node's section: whether it is reached, how it is, and what to do. Nothing but its reach is said
 * of a Node Central does not reach. */
export function nodeSays({ node }: Pick<NodeLayersView, "node">, { needs, now, centralHref }: NodeContext): LayerWords {
  if (node.reach === "cant_tell") {
    return { chips: [CANT_TELL_CHIP], says: [{ text: "Central cannot tell whether it reaches this Node.",
      links: [{ text: "See Central", href: centralHref, onward: true }] }] };
  }
  if (node.reach === "offline") {
    const severity = badSeverity(needs, "node", "offline");
    return {
      chips: [{ severity, label: NODE_REACH_WORDS.offline }], receipt: lastHeard(node, now),
      says: severity === "unknown" ? []
        : [{ text: "Check that it has power and that its network is up. It comes back here by itself." }],
    };
  }
  const health = nodeHealth(node, needs);
  return { chips: [{ severity: "ok", label: NODE_REACH_WORDS.online }, ...health.chips], says: health.says };
}

/** "last heard 21:04", for a Node Central does not reach: when it recorded the newest statement of it. */
export function lastHeard(node: NodeLayerView, now: number | null): string | undefined {
  return node.last_heard === null ? undefined : `last heard ${instantWords(node.last_heard, now)}`;
}

function nodeHealth(node: NodeLayerView, needs: readonly NeedsYou[]): { chips: LayerChip[]; says: LayerSay[] } {
  if (onAnOlderRelease(node)) {
    const release = node.offered_release === null ? "an older release" : `${node.offered_release}, an older release`;
    return { chips: [CANT_TELL_CHIP],
      says: [{ text: `It runs ${release}, which says nothing about itself, so it cannot be rebooted or restarted from here.` }] };
  }
  if (node.wrong === "cant_tell") {
    return { chips: [CANT_TELL_CHIP], says: [{ text: "The part of the Node that says how it is has stopped." }] };
  }
  const starting = startingLine(node.start);
  const faults = node.wrong.map((fault) => ({
    chip: { severity: badSeverity(needs, "node", fault), label: NODE_FAULTS[fault] },
    say: { text: fault === "start_failed" ? (node.start === null ? `${NODE_FAULTS.start_failed}.` : startFailed(node.start))
      : FAULT_SAYS[fault] },
  }));
  const chips: LayerChip[] = starting !== null ? [{ severity: "notice", label: NODE_STARTING }]
    : faults.length === 0 ? [{ severity: "ok", label: NODE_HEALTHY }] : [];
  return {
    chips: [...chips, ...faults.map(({ chip }) => chip)],
    says: [...(starting === null ? [] : [{ text: sentence(starting) }]), ...faults.map(({ say }) => say)],
  };
}
