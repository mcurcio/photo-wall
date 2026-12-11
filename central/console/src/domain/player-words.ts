/**
 * The console's one home for a Node's layers in words (decision 0038; design language §6): the
 * Player's state, what is wrong with it beside its state, and whether Central reaches the Node, each
 * an exhaustive `Record` over the generated contract, so a word Central adds and this module does not
 * say fails the typecheck. Nothing here works a state out: the page shows the one Central served, in
 * the words its own layer stated. Pure.
 */
import type { Severity } from "../design/tokens";
import type { NodeLayersView, NodeLayerView, PlayerNote, PlayerWord } from "../generated/contract.ts";

export type NodeReach = NodeLayerView["reach"];

export const RESTART_PLAYER = "Restart Player";

export const PLAYER_WORDS: Record<PlayerWord, string> = {
  starting_up: "Starting up",
  running: "Running",
  not_responding: "Not responding",
  stopped: "Stopped",
  cant_tell: "Can't tell",
};

export const PLAYER_SEVERITY: Record<PlayerWord, Severity> = {
  starting_up: "notice",
  running: "ok",
  not_responding: "alarm",
  stopped: "alarm",
  cant_tell: "unknown",
};

export const PLAYER_NOTES: Record<PlayerNote, string> = {
  low_on_open_files: "Running low on open files",
  out_of_open_files: "Out of open files",
  no_graphics_processor: "Drawing without the graphics processor",
  cannot_draw: "Could not start drawing",
};

export const NODE_REACH_WORDS: Record<NodeReach, string> = {
  online: "Online",
  offline: "Offline",
  cant_tell: "Can't tell",
};

/** Why the Player reads Can't tell, where Central knows the reason; null for any other word. */
export function playerUnknown({ node, player }: NodeLayersView): string | null {
  if (player.state !== "cant_tell") return null;
  if (node.reach === "offline") return "Central does not reach the Node, so it cannot tell what its Player is doing.";
  if (node.reach === "cant_tell") return "Central cannot tell whether it reaches the Node.";
  return player.version === null
    ? "The Node has not said anything about its Player. A Pi on an older release does once a newer one is installed."
    : "What starts the Player on the Node is not speaking for it now.";
}

/** Whether Restart Player can be asked: the Node is reached and has said which Player it runs (or
 * that it is stopped). */
export function restartOffered({ node, player }: NodeLayersView): boolean {
  return node.reach === "online" && player.version !== null;
}
