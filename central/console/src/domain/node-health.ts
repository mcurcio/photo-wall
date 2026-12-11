/**
 * Central's statements of a Node's own health, for the two views that still speak of it: Home's card and
 * the Frame page's one line. The words are the Node's layer's (domain/node-words.ts) and the severity is
 * Central's (`needs_you`); nothing here judges either. Pure.
 */
import { type Severity, WORST_FIRST } from "../design/tokens.ts";
import type { ServedNode } from "./hosts-read.ts";
import { CANT_TELL } from "./layer-words.ts";
import { badSeverity, needSeverity } from "./need-severity.ts";
import { NODE_HEALTHY, NODE_REACH_WORDS, NODE_WORDS, onAnOlderRelease } from "./node-words.ts";

export interface NodeTrouble {
  key: string;
  /** Whether it speaks of its health: it never has, it does not now, or it does and this is what it says. */
  state: "never" | "silent" | "reporting";
  severity: Severity;
  /** The word itself: "Too hot". */
  words: string;
  /** The same with the Node's name, for Details. */
  text: string;
}

/** Home's: none for a Node that is well, or that Central cannot tell of because of itself. */
export function nodeTroubles(node: ServedNode): readonly NodeTrouble[] {
  const trouble = (key: string, state: NodeTrouble["state"], severity: Severity, words: string, why = words): NodeTrouble =>
    ({ key: `node:${node.device_id}:${key}`, state, severity, words, text: `${node.name}: ${why}` });
  const { reach, wrong } = node.layers.node;
  const offline = needSeverity(node.needs_you, "node", "offline");
  if (offline !== null) return [trouble("offline", "silent", offline, NODE_WORDS.offline)];
  if (reach !== "online") return [];
  if (onAnOlderRelease(node.layers.node)) {
    return [trouble("health", "never", "unknown", CANT_TELL, "it runs an older release, which says nothing about itself")];
  }
  if (wrong === "cant_tell") {
    return [trouble("health", "silent", "unknown", CANT_TELL, "the part of it that says how it is has stopped")];
  }
  return wrong.map((fault) => trouble(fault, "reporting", badSeverity(node.needs_you, "node", fault), NODE_WORDS[fault]));
}

/** The Frame page's one line: the worst, else "Healthy". A Node Central does not reach, with nobody needed
 * for it (it is rebooting, or Central cannot reach any), says that and no more. */
export function nodeChip(node: ServedNode): { text: string; severity: Severity } {
  const troubles = nodeTroubles(node);
  for (const severity of WORST_FIRST) {
    const worst = troubles.find((trouble) => trouble.severity === severity);
    if (worst !== undefined) return { text: worst.words, severity };
  }
  const { reach } = node.layers.node;
  return reach === "online" ? { text: NODE_HEALTHY, severity: "ok" } : { text: NODE_REACH_WORDS[reach], severity: "unknown" };
}
