/**
 * A Node's equipment writes as the domain sees them: an answer's shape, the write port
 * equipmentApi.js `equipmentWrites` implements, the fold of an answer into a dialog's outcome, and
 * the read after a write (`reread`).
 *
 * `PiWrites` is what a Node's page writes.
 */
import type { Ended } from "../patterns/save-dialog.tsx";
import type { NameAnswer } from "./given-name.ts";

export type EquipmentOutcome = "done" | "already" | "changed" | "refused" | "unknown";

/**
 * One equipment write's answer (equipmentApi.js). A done answer carries no words (the success
 * sentence is the caller's); every other carries its verb's words, never empty.
 */
export type EquipmentAnswer =
  | { outcome: "done" }
  | { outcome: Exclude<EquipmentOutcome, "done">; code: string | null; message: string };

/** The writes a Node's HDMI port takes (equipmentApi.js `equipmentWrites` is the one implementation). */
export interface PortWrites {
  bind(frameId: string, deviceId: string, outputId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
  unbind(frameId: string, expectedGeneration: number): Promise<EquipmentAnswer>;
}

/** One Frame's result in a Disconnect every Frame sequence: its answer, or not attempted after an unknown. */
export type SequenceOutcome = EquipmentOutcome | "not-attempted";
export interface SequenceResult { frameId: string; outcome: SequenceOutcome; label: string }

/** Everything a Node's page writes to its equipment. */
export interface PiWrites {
  /** One fenced unbind per target, in order; an unknown outcome stops the rest (equipmentApi.js `unbindSequence`). */
  unbindAll(targets: readonly { frameId: string; generation: number }[]): Promise<readonly SequenceResult[]>;
  retire(deviceId: string): Promise<EquipmentAnswer>;
  /** Name the Node; null takes its name back. */
  name(deviceId: string, name: string | null): Promise<NameAnswer>;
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

/** Read the page again after a write, whatever its answer: a failed read is the read's ("last
 * refresh failed"), never the write's. */
export async function reread(refresh: () => Promise<unknown>): Promise<void> {
  try {
    await refresh();
  } catch {
    // Shown by the shell's "Not updating"; the next poll catches up.
  }
}
