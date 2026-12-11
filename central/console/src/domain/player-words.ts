/**
 * The console's one home for a Node's Player in words (decision 0038; design language §6): its
 * state, why it is stopped and what is wrong with it beside its state (the Node's own words are
 * domain/node-words.ts's), each an exhaustive `Record` over the generated contract, so a word Central adds and this module does not
 * say fails the typecheck. Nothing here works a state out: the page shows the one Central served, in
 * the words its own layer stated. Pure.
 */
import type { Severity } from "../design/tokens";
import type { NodeLayersView, PlayerLayerView, PlayerNote, PlayerStopped, PlayerWord } from "../generated/contract.ts";

export const RESTART_PLAYER = "Restart Player";

export const PLAYER_WORDS: Record<PlayerWord, string> = {
  starting_up: "Starting up",
  running: "Running",
  not_responding: "Not responding",
  stopped: "Stopped",
  cant_tell: "Can't tell",
};

/** Why a stopped Player has no run. What failed in the Node's start, and its numbers, the Node says. */
export const PLAYER_STOPPED: Record<PlayerStopped, string> = {
  ended: "it ended",
  could_not_start: "could not start",
  not_prepared: "its software could not be prepared",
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

/** The Player's state, with why it is stopped when the Node says: "Stopped: it ended". */
export function playerWords({ state, why_stopped: why }: PlayerLayerView): string {
  return why === null ? PLAYER_WORDS[state] : `${PLAYER_WORDS[state]}: ${PLAYER_STOPPED[why]}`;
}

/** Why the Player reads Can't tell, where Central knows the reason; null for any other word. */
export function playerUnknown({ node, player }: NodeLayersView): string | null {
  if (player.state !== "cant_tell") return null;
  if (node.reach === "offline") return "Central does not reach the Node, so it cannot tell what its Player is doing.";
  if (node.reach === "cant_tell") return "Central cannot tell whether it reaches the Node.";
  if (player.version !== null) return "What starts the Player on the Node is not speaking for it now.";
  if (node.boot === null) {
    return "The Node has not said anything about its Player. A Pi on an older release does once a newer one is installed.";
  }
  // It speaks for itself. A start that failed at its first step leaves nothing to speak for the Player.
  return node.start?.failed != null ? "The Node could not start fully, so it cannot tell what its Player is doing."
    : "The Node has not said anything about its Player yet.";
}

/** Whether Restart Player can be asked: the Node is reached and has said which Player it runs (or
 * that it is stopped). */
export function restartOffered({ node, player }: NodeLayersView): boolean {
  return node.reach === "online" && player.version !== null;
}
