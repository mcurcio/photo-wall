/**
 * A Pi's equipment writes as the domain sees them (one-pi-page S2, S3;
 * .claude/runs/one-pi-page/SPEC.md §5): an answer's shape, the write port equipmentApi.js
 * `equipmentWrites` implements, and the fold of an answer into a dialog's outcome. Pure.
 *
 * Interface stub for the rest: S3 adds `PiWrites`.
 */
import type { Ended } from "../patterns/save-dialog.tsx";

export type EquipmentOutcome = "done" | "already" | "changed" | "refused" | "unknown";

/**
 * One equipment write's answer (equipmentApi.js). A done answer carries no words (the success
 * sentence is the caller's); every other carries its verb's words, never empty.
 */
export type EquipmentAnswer =
  | { outcome: "done" }
  | { outcome: Exclude<EquipmentOutcome, "done">; code: string | null; message: string };

/** The writes a Pi's HDMI port takes (equipmentApi.js `equipmentWrites` is the one implementation). */
export interface PortWrites {
  bind(frameId: string, playerId: string, outputId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
  unbind(frameId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
  identify(playerId: string, outputId: string): Promise<EquipmentAnswer>;
}

/**
 * An answer as a dialog's outcome: done → null; refused → its message (the dialog stays open);
 * already, changed, unknown → `{ ended: message }` (never resent).
 */
export function dialogOutcome(answer: EquipmentAnswer): string | null | Ended {
  switch (answer.outcome) {
    case "done":
      return null;
    case "refused":
      return answer.message;
    default:
      return { ended: answer.message };
  }
}
