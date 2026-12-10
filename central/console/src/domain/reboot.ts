/**
 * A reboot request of a Pi as Central records it, in one set of words, and when a sent reboot is
 * back (the Pi page and Home; docs/runbook.md, "The Hardware list and a Pi's page"). Pure: it runs under
 * Node as domain/frame-status.ts does. The home of a record's state, its words, the three progress
 * steps and the "back" rule; domain/pi-actions.tsx and updateWall.js read them.
 */
import { CONSTANTS } from "../generated/contract.ts";
import type { FrameStatus } from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress.tsx";
import { clockTime, timeOfDay } from "../timeWords.js";
import { piReports } from "./frame-status.ts";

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
export function rebootState(record: RebootRecord): RebootState {
  if (record.delivered === true) return "accepted";
  if (record.delivered === false) return "not-delivered";
  return record.outstanding !== false ? "requested" : "outcome-unknown";
}

/**
 * The one wording of each state: the Reboots section, Update the wall's rows and the step notes.
 * Frozen text:
 *   requested:       "Requested · delivery unknown"
 *   accepted:        "Accepted by the Pi"
 *   not-delivered:   "Not delivered: the Pi had no connection to Central or did not answer"
 *   outcome-unknown: "Outcome unknown: Central no longer holds it and recorded no answer"
 */
export const REBOOT_WORDS: Readonly<Record<RebootState, string>> = Object.freeze({
  requested: "Requested · delivery unknown",
  accepted: "Accepted by the Pi",
  "not-delivered": "Not delivered: the Pi had no connection to Central or did not answer",
  "outcome-unknown": "Outcome unknown: Central no longer holds it and recorded no answer",
});

/** What a Pi's coming back is judged by. */
export type RebootBack =
  /** It feeds Frames: back once every one reports again after having been seen not reporting. */
  | { feeds: "frames"; seenDown: boolean; statuses: readonly (FrameStatus | null)[] }
  /** It feeds none (or the caller judges by the host line, as Update the wall does): back once its
   * host line is on a later start than when the reboot was sent. */
  | { feeds: "none"; sentEpoch: string | null; epochNow: string | null; readAt: number | null };

/**
 * When the Pi was back, on Central's clock (seconds), or null. Frames: the latest `since` of their
 * statuses; none: `readAt` of the read on a new start (null when `readAt` is null but the start is
 * new: callers that only need "is it back" test `!== null` and pass a read time).
 */
export function rebootBackAt(back: RebootBack): number | null {
  if (back.feeds === "frames") {
    const { seenDown, statuses } = back;
    if (!seenDown || statuses.length === 0 || !statuses.every((status) => piReports(status))) return null;
    return Math.max(...statuses.map((status) => status?.since ?? 0));
  }
  const { sentEpoch, epochNow, readAt } = back;
  // Two starts of the host line, compared to each other only: never a clock.
  return sentEpoch !== null && epochNow !== null && epochNow !== sentEpoch ? readAt : null;
}

/** How long a Pi may take to come back, on Central's clock, before the progress says it did not:
 * Central's own number for a reboot on its way (central/frame_status/policy.py). */
const REBOOT_WAIT_SECONDS = CONSTANTS.REBOOT_ALLOWED_SECONDS;

const STEP = { requested: "Requested", accepted: "Accepted by the Pi" } as const;
const BACK = { frames: "Showing again", none: "Started again" } as const;
const NOT_BACK = {
  frames: (by: string) => `no report from its Frames by ${by}.`,
  none: (by: string) => `the Pi had not started again by ${by}.`,
} as const;

/**
 * A reboot's three steps for `StepProgress`: "Requested", "Accepted by the Pi", then "Showing
 * again" (feeds "frames") or "Started again" (feeds "none"). The third fails once `readAt` passes
 * `requested_at + CONSTANTS.REBOOT_ALLOWED_SECONDS` with no `back`. `readAt` is Central's clock.
 */
export function rebootSteps(record: RebootRecord | null, back: number | null, readAt: number | null,
  feeds: "frames" | "none"): ProgressStepView[] {
  const third = BACK[feeds];
  if (record === null) {
    return [{ label: STEP.requested, state: "current" }, { label: STEP.accepted, state: "waiting" },
      { label: third, state: "waiting" }];
  }
  const requested: ProgressStepView = { label: STEP.requested, state: "done", at: timeOfDay(record.requested_at) };
  const state = rebootState(record);
  if (state === "requested") {
    return [requested, { label: STEP.accepted, state: "current" }, { label: third, state: "waiting" }];
  }
  if (state === "not-delivered" || state === "outcome-unknown") {
    return [requested, { label: STEP.accepted, state: "failed", note: `${REBOOT_WORDS[state]}.` },
      { label: third, state: "waiting" }];
  }
  const accepted: ProgressStepView = { label: STEP.accepted, state: "done",
    at: record.answered_at === null ? null : timeOfDay(record.answered_at) };
  if (back !== null) return [requested, accepted, { label: third, state: "done", at: timeOfDay(back) }];
  const deadline = record.requested_at + REBOOT_WAIT_SECONDS;
  return [requested, accepted, readAt !== null && readAt > deadline
    ? { label: third, state: "failed", note: NOT_BACK[feeds](clockTime(deadline)) }
    : { label: third, state: "current" }];
}
