/**
 * What one layer's module hands the `LayerStatus` pattern (decision 0038; design language §4): its
 * chips, the words beside them and its sentences. No markup, and no state worked out: each module
 * words what its own layer stated. Whether a person is needed, and so a chip's colour, is Central's
 * one answer (domain/needs-you.ts). Pure.
 */
import type { LayerChip, LayerSay } from "../patterns/layer-status.tsx";

export interface LayerWords {
  chips: readonly LayerChip[];
  receipt?: string;
  says: readonly LayerSay[];
}

export const CANT_TELL = "Can't tell";

export const CANT_TELL_CHIP: LayerChip = { severity: "unknown", label: CANT_TELL };

/** Any layer while Central does not answer: the page says why once, and nothing is shown as current. */
export const CENTRAL_AWAY: LayerWords = { chips: [CANT_TELL_CHIP], says: [] };

/** Where a Node's page can be landed on, as its route names it (routes.js `Part`): "node", "player" or a
 * port's id; each part's heading carries this id. */
export const partAnchor = (part: string): string => `part-${part}`;

/** The reason stands in the Node's own section. */
export const SEE_NODE: LayerSay = { text: "See Node." };
