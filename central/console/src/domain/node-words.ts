/**
 * The console's one home for the Node's own layer in words (decision 0038; design language §6): whether
 * Central reaches it, what it says is wrong with it and how far its start got, each an exhaustive
 * `Record` over the generated contract, so a fault or a step Central adds and this module does not say
 * fails the typecheck. Nothing here works a state out: the page shows what the Node stated. Pure.
 */
import type { Severity } from "../design/tokens";
import type { NodeFault, NodeLayersView, NodeLayerView, StartStep, StartStepName } from "../generated/contract.ts";
import { shortfall } from "../health.js";

export type NodeReach = NodeLayerView["reach"];

export const NODE_REACH_WORDS: Record<NodeReach, string> = {
  online: "Online",
  offline: "Offline",
  cant_tell: "Can't tell",
};

export const NODE_REACH_SEVERITY: Record<NodeReach, Severity> = {
  online: "ok",
  offline: "alarm",
  cant_tell: "unknown",
};

export const NODE_HEALTHY = "Healthy";

export const NODE_FAULTS: Record<NodeFault, string> = {
  too_hot: "Too hot",
  low_power: "Low power",
  storage_low: "Storage low",
  clock_not_set: "Clock not set",
  start_failed: "Could not start fully",
  part_stopped: "Part of its software stopped",
};

export const NODE_FAULT_SEVERITY: Record<NodeFault, Severity> = {
  too_hot: "alarm",
  low_power: "notice",
  storage_low: "notice",
  clock_not_set: "notice",
  start_failed: "alarm",
  part_stopped: "alarm",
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
 * UNIT_FAILED). A token this does not word (an `os:` error) is shown as given. */
export const START_FAULTS: Readonly<Record<string, string>> = {
  node_measured_base_abi_mismatch: "the base system it started is not the one its release is made for",
  node_measured_graphics_abi_mismatch: "its display software is not the one its release is made for",
  node_base_marker_invalid: "its base system does not say what it is",
  node_base_marker_ownership: "what its base system says of itself cannot be trusted",
  unit_failed: "the step stopped without saying why",
};

/** The start while it is not done: what it is doing, or why it stopped, with its numbers when it
 * gives them; null for one that is done or not known. */
export function startLine(start: StartStep | null): string | null {
  if (start === null) return null;
  const { failed } = start;
  if (failed !== null) {
    const { needed_bytes: needed, room_bytes: room, reason } = failed;
    const [needs, has] = needed !== null && room !== null ? shortfall(needed, room) : [null, null];
    const why = needs !== null ? `needs ${needs}, has ${has}` : START_FAULTS[reason] ?? reason;
    return `${NODE_FAULTS.start_failed}: ${why}`;
  }
  const step = START_STEPS[start.step];
  return step === null ? null : `Starting: ${step}`;
}

/** Online, and it has said nothing of itself: it runs a release from before it could. */
const silent = (node: NodeLayerView): boolean => node.reach === "online" && node.boot === null;

/** Why the Node's health reads Can't tell, where Central knows the reason; null for any other. */
export function nodeUnknownWhy({ node }: NodeLayersView): string | null {
  if (node.wrong !== "cant_tell") return null;
  if (node.reach === "offline") return "Central does not reach the Node, so it cannot tell how it is.";
  if (node.reach === "cant_tell") return "Central cannot tell whether it reaches the Node.";
  return silent(node) ? "The Node has not said anything about itself. One on an older release does once a newer one is installed."
    : "The Node cannot tell how it is right now.";
}

/** What a Node on an older release needs before it can be asked to reboot. */
export const INSTALL_FIRST = "Give it this release first (Install)";

/** Why Reboot is not offered, in words; null when it is. A reboot names the start of the Node it
 * ends, so one that states none cannot be asked. */
export function rebootNotOffered({ node }: NodeLayersView): string | null {
  if (node.boot !== null) return null;
  return silent(node) ? `It cannot be rebooted from here yet. ${INSTALL_FIRST}.`
    : "It can be rebooted from here once Central reaches it.";
}
