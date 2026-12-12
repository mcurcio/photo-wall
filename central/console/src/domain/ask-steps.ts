/**
 * The steps of something asked of a Node, as `StepProgress` draws them: one rule for a Reboot
 * (domain/reboot.ts) and a Restart Player (domain/restart-words.ts). Central serves each step with
 * its time, or none while it is not reached; what the console adds is the label. Pure.
 */
import type { ProgressStepView } from "../patterns/step-progress";
import { timeOfDay } from "../timeWords.js";

/** A request past Central's limit: it may still end, and its steps go on being read. */
export const ASK_LATE = "Has not come back";

/** Where a request stopped, and why in words. */
export interface StoppedAt<Step extends string> { step: Step; note: string }

/**
 * `words` in order, each with its time. A request that stopped: the steps before it are done, that one
 * failed, none after it is awaited. Else the first step with no time is the one awaited now.
 */
export function askSteps<Step extends string>(words: Readonly<Record<Step, string>>,
  served: readonly { step: Step; at: number | null }[], stopped: StoppedAt<Step> | null): ProgressStepView[] {
  const order = Object.keys(words) as Step[];
  const at = new Map(served.map((each) => [each.step, each.at === null ? null : timeOfDay(each.at)]));
  const next = stopped === null ? order.findIndex((step) => at.get(step) == null) : order.indexOf(stopped.step);
  return order.map((step, index) => {
    const label = words[step];
    if (next === -1 || index < next) return { label, state: "done", at: at.get(step) ?? null };
    if (index > next) return { label, state: "waiting" };
    return stopped === null ? { label, state: "current" } : { label, state: "failed", note: stopped.note };
  });
}

/** The first step of `words` that Central serves no time for: where a request that failed stopped. */
export function firstUndated<Step extends string>(words: Readonly<Record<Step, string>>,
  served: readonly { step: Step; at: number | null }[]): Step {
  const order = Object.keys(words) as Step[];
  return order.find((step) => !served.some((each) => each.step === step && each.at !== null)) ?? order[order.length - 1]!;
}
