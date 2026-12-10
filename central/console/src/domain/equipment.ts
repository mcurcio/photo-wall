/**
 * A Pi's equipment writes as the domain sees them (one-pi-page S2, S3;
 * .claude/runs/one-pi-page/SPEC.md §5): an answer's shape, the write port equipmentApi.js
 * `equipmentWrites` implements, and the fold of an answer into a dialog's outcome. Pure.
 *
 * `PiWrites` is what the Pi page writes (one-pi-page S3).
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

/** One Frame's result in a Disconnect every Frame sequence: its answer, or not attempted after an unknown. */
export type SequenceOutcome = EquipmentOutcome | "not-attempted";
export interface SequenceResult { frameId: string; outcome: SequenceOutcome; label: string }

/** Everything the Pi page writes to the Pi's equipment. */
export interface PiWrites extends Pick<PortWrites, "identify"> {
  /** One fenced unbind per target, in order; an unknown outcome stops the rest (equipmentApi.js `unbindSequence`). */
  unbindAll(targets: readonly { frameId: string; generation: number }[]): Promise<readonly SequenceResult[]>;
  retire(playerId: string): Promise<EquipmentAnswer>;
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
