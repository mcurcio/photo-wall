/**
 * Who needs a person on Hardware, in words (decision 0038, step 6). Central decides it once
 * (central/fleet/needs_you.py); every chip's colour, the list's order and the menu's count are read
 * from its answer, so they cannot disagree. Each word is its own layer's module's. Pure.
 */
import type { Severity } from "../design/tokens";
import type { NeedsYou, NeedsYouCount } from "../generated/contract.ts";
import { portName } from "../health.js";
import { DISPLAY_WORDS } from "./display-words.ts";
import { CANT_TELL } from "./layer-words.ts";
import { NODE_WORDS } from "./node-words.ts";
import { PLAYER_WORDS } from "./player-words.ts";
import { PORT_WORDS } from "./port-words.ts";

/** One layer's word with the layer named, as the list says it: "Player: Not responding", "HDMI 1:
 * Disconnected", "Display on HDMI 1: Not responding"; the Node's own word alone ("Too hot"). */
export function needWords(need: NeedsYou): string {
  switch (need.layer) {
    case "node": return NODE_WORDS[need.word];
    case "player": return `Player: ${PLAYER_WORDS[need.word]}`;
    case "port": return `${portName(need.output_id)}: ${PORT_WORDS[need.word]}`;
    case "display": return `Display on ${portName(need.output_id)}: ${DISPLAY_WORDS[need.word]}`;
  }
}

/** A count beside a place to go: its words, a numeral for a small space, and its worst. */
export interface CountBadge {
  label: string;
  /** "1", "9+"; "" when there is no number to give. */
  short: string;
  severity: Severity;
}

const MOST_SHOWN = 9;

/** The menu's count as Central counted it: "1 needs you", "2 need you", nothing for none; "Can't
 * tell" when Central did not answer (null). */
export function countBadge(count: NeedsYouCount | null): CountBadge | null {
  if (count === null) return { label: CANT_TELL, short: "", severity: "unknown" };
  if (count.count === 0) return null;
  return {
    label: count.count === 1 ? "1 needs you" : `${count.count} need you`,
    short: count.count > MOST_SHOWN ? `${MOST_SHOWN}+` : String(count.count),
    severity: count.severity ?? "unknown",
  };
}
