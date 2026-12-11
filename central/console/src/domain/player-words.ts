/**
 * The console's one home for a Node's Player in words (decision 0038; design language §6): its
 * state, why it is stopped and what is wrong with it beside its state (the Node's own words are
 * domain/node-words.ts's), each an exhaustive `Record` over the generated contract, so a word Central
 * adds and this module does not say fails the typecheck. Nothing here works a state out: the page
 * shows the one Central served, in the words its own layer stated. Pure.
 */
import type { NeedsYou, NodeLayersView, PlayerNote, PlayerStopped, PlayerWord } from "../generated/contract.ts";
import type { LayerChip, LayerSay } from "../patterns/layer-status.tsx";
import { instantWords } from "../timeWords.js";
import { CANT_TELL, type LayerWords, SEE_NODE } from "./layer-words.ts";
import { badSeverity } from "./need-severity.ts";
import { nodeExplains } from "./node-words.ts";

export const RESTART_PLAYER = "Restart Player";

const PLAYER_STATES: Record<PlayerWord, string> = {
  starting_up: "Starting up",
  running: "Running",
  not_responding: "Not responding",
  stopped: "Stopped",
  cant_tell: CANT_TELL,
};

const PLAYER_NOTES: Record<PlayerNote, string> = {
  low_on_open_files: "Low on open files",
  out_of_open_files: "Out of open files",
  no_graphics_processor: "No graphics processor",
  cannot_draw: "Could not start drawing",
};

/** Every word the Player has: its state, and what is wrong beside it. */
export const PLAYER_WORDS: Record<PlayerWord | PlayerNote, string> = { ...PLAYER_STATES, ...PLAYER_NOTES };

/** Why a stopped Player has no run. What failed in the Node's start, and its numbers, the Node says. */
const STOPPED_SAYS: Record<PlayerStopped, string> = {
  ended: "It ended, and nothing restarts it by itself.",
  could_not_start: "It could not be started.",
  not_prepared: "Its software could not be prepared. See Node.",
};

const NOTE_SAYS: Record<PlayerNote, string> = {
  low_on_open_files: "Running low on open files: it may stop loading photos soon.",
  out_of_open_files: "Out of open files: it cannot load photos.",
  no_graphics_processor: "Drawing without the graphics processor: pictures may stutter.",
  cannot_draw: "Could not start drawing: it runs, and shows nothing.",
};

const STARTER_STOPPED = "The part of the Node that starts the Player has stopped, so nobody can say what the Player is doing.";

/** The Player's section. `now`: when Central read it, on its own clock. */
export function playerSays({ node, player }: NodeLayersView, { needs, now }: { needs: readonly NeedsYou[]; now: number | null }): LayerWords {
  const state: LayerChip = { severity: player.state === "running" ? "ok" : player.state === "starting_up" ? "notice"
    : badSeverity(needs, "player", player.state), label: PLAYER_STATES[player.state] };
  const why: LayerSay | null = player.state === "starting_up" ? { text: "It becomes Running by itself." }
    : player.state === "not_responding" ? { text: "It stopped answering, and nothing restarts it by itself." }
      : player.state === "stopped" ? { text: player.why_stopped === null ? "Nothing restarts it by itself." : STOPPED_SAYS[player.why_stopped] }
        : player.state === "cant_tell" ? unknownWhy({ node, player }) : null;
  return {
    chips: [state, ...player.notes.map((note) => ({ severity: badSeverity(needs, "player", note), label: PLAYER_NOTES[note] }))],
    receipt: player.since === null ? undefined : `Stated ${instantWords(player.since, now)}`,
    says: [...(why === null ? [] : [why]), ...player.notes.map((note) => ({ text: NOTE_SAYS[note] }))],
  };
}

/** Why it reads Can't tell: in the Node's section, unless the Node is well and only what speaks for
 * the Player is gone, or has not spoken yet. */
function unknownWhy({ node, player }: Pick<NodeLayersView, "node" | "player">): LayerSay {
  if (nodeExplains(node)) return SEE_NODE;
  return { text: player.version !== null ? STARTER_STOPPED : "The Node has not said anything about its Player yet." };
}

/** Whether Restart Player can be asked: the Node is reached and says which Player it runs, or that it
 * stopped. Never while it starts, nor for one whose software could not be prepared (the Node refuses). */
export function restartOffered({ node, player }: Pick<NodeLayersView, "node" | "player">): boolean {
  if (node.reach !== "online" || player.version === null) return false;
  return player.state === "running" || player.state === "not_responding"
    || (player.state === "stopped" && player.why_stopped !== "not_prepared");
}
