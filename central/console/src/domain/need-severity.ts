/**
 * The colour of a layer's bad word (decision 0038, step 6): the severity of Central's entry for that
 * layer, port and word, and grey for one nobody is needed for (a spare's cable, a Display meant to be
 * off). Never worked out from the word. Pure.
 */
import type { Severity } from "../design/tokens";
import type { NeedsYou } from "../generated/contract.ts";

/** Central's severity for `word` of `layer` (on port `outputId`), or null when it lists none. */
export function needSeverity(needs: readonly NeedsYou[], layer: NeedsYou["layer"], word: string,
  outputId?: string): Severity | null {
  return needs.find((need) => need.layer === layer && need.word === word
    && ("output_id" in need ? need.output_id : undefined) === outputId)?.severity ?? null;
}

/** The same, as a bad word's chip is drawn: `unknown` when nobody is needed. */
export const badSeverity = (...given: Parameters<typeof needSeverity>): Severity => needSeverity(...given) ?? "unknown";
