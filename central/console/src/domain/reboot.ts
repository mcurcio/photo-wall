/**
 * A reboot request of a Pi as Central records it, in one set of words, and when a sent reboot is
 * back (one-pi-page S1; .claude/runs/one-pi-page/SPEC.md §5 S1). Pure and erasable: it runs under
 * Node as domain/frame-status.ts does. The home of a record's state, its words, the three progress
 * steps and the "back" rule; domain/pi-actions.tsx and updateWall.js read them.
 *
 * Interface stub: the declarations below are frozen (ambient `declare`, exported by the list
 * at the end, which the console's import scan reads); S1 writes their bodies.
 */
import type { FrameStatus } from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress.tsx";

/** One reboot request as Central's device read lists it (`reboot_commands`, newest first). */
export interface RebootRecord {
  command_id: string;
  requested_at: number;
  /** true: the Pi accepted; false: not delivered (no connection, or no answer); null: not yet answered. */
  delivered: boolean | null;
  answered_at: number | null;
  /** Central's queue still holds it; anything but `false` counts as outstanding. */
  outstanding?: boolean;
  reason?: string;
  by?: string;
}

export type RebootState = "requested" | "accepted" | "not-delivered" | "outcome-unknown";

/**
 * A record's state, from Central's record alone (no clock): delivered true → accepted, false →
 * not-delivered, null and outstanding → requested, null and off the queue → outcome-unknown.
 */
declare function rebootState(record: RebootRecord): RebootState;

/**
 * The one wording of each state: the Reboots section, Update the wall's rows and the step notes.
 * Frozen text:
 *   requested:       "Requested · delivery unknown"
 *   accepted:        "Accepted by the Pi"
 *   not-delivered:   "Not delivered: the Pi had no connection to Central or did not answer"
 *   outcome-unknown: "Outcome unknown: Central no longer holds it and recorded no answer"
 */
declare const REBOOT_WORDS: Readonly<Record<RebootState, string>>;

/** What a Pi's coming back is judged by. */
export type RebootBack =
  /** It feeds Frames: back once every one reports again after having been seen not reporting. */
  | { feeds: "frames"; seenDown: boolean; statuses: readonly (FrameStatus | null)[] }
  /** It feeds none (or the caller judges by the host line, as Update the wall does): back once its
   * host line is on a later start than when the reboot was sent. */
  | { feeds: "none"; sentEpoch: string | null; epochNow: string | null; readAt: number | null };

/**
 * When the Pi was back, on Central's clock (seconds), or null. Frames: the latest `since` of their
 * statuses; none: `readAt` of the read on a new start.
 */
declare function rebootBackAt(back: RebootBack): number | null;

/**
 * A reboot's three steps for `StepProgress`: "Requested", "Accepted by the Pi", then "Showing
 * again" (feeds "frames") or "Started again" (feeds "none"). The third fails once `readAt` passes
 * `requested_at + CONSTANTS.REBOOT_ALLOWED_SECONDS` with no `back`. `readAt` is Central's clock.
 */
declare function rebootSteps(record: RebootRecord | null, back: number | null, readAt: number | null,
  feeds: "frames" | "none"): ProgressStepView[];

export { rebootState, REBOOT_WORDS, rebootBackAt, rebootSteps };
