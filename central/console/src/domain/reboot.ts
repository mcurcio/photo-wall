/**
 * A Reboot of a Node in words (decision 0038): each step, each way it can fail and each reason Central
 * does not take the request, an exhaustive `Record` over the generated contract, so a code Central adds
 * (central/fleet/pi_reboot.py) and this module does not word fails the typecheck. Central judges how a
 * reboot stands (`NodeRebootView.state`), by the Node's own statements alone; nothing here works that
 * out, and no Frame is part of it. Home, the Node's page and Update the wall read these. Pure.
 */
import type {
  NodeRebootRefusal, NodeRebootView, RebootFailure, RebootStepName,
} from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress";
import { ASK_LATE, askSteps, firstUndated } from "./ask-steps.ts";
import { CANT_TELL } from "./layer-words.ts";

/** Each step of a reboot, in order, as its line says it. */
export const REBOOT_STEPS: Record<RebootStepName, string> = {
  asked: "Asked",
  accepted: "Accepted",
  online_again: "Online again",
};

/** Why a reboot failed. */
export const REBOOT_FAILURES: Record<RebootFailure, string> = {
  not_delivered: "The Node did not answer",
  reboot_not_possible: "The Node could not reboot",
  other_version: "Started on another version",
};

/** How a late one reads. `untold`: its Node is reached and runs a release that never says which start it
 * is on, so nobody can tell whether it restarted (decision 0038, steps 5 and 6). */
export const rebootLate = (untold: boolean): { severity: "notice" | "unknown"; label: string; why: string; doing: string } => (untold
  ? { severity: "unknown", label: CANT_TELL, why: "The release this Node runs does not say when it starts again, so nobody can tell whether it did.",
    doing: "Photo Wall does not try again by itself." }
  : { severity: "notice", label: ASK_LATE, why: "The Node has not said it started again since it was asked to reboot.",
    doing: "If it does, it still shows here. Photo Wall does not try again by itself." });

/** A reboot that failed, as its request's result. On another version it did start again: what did not
 * happen then is the Install. */
export const REBOOT_FAILED: Record<RebootFailure, string> = {
  not_delivered: "Not rebooted",
  reboot_not_possible: "Not rebooted",
  other_version: "Not installed",
};

/** An Install whose reboot was not delivered: nothing is lost, only later. */
export const NEXT_POWER_CYCLE = "It takes this version at its next power cycle";

/** Why Central did not take a reboot request: every code Central can answer. */
export const NODE_REBOOT_REFUSALS: Record<NodeRebootRefusal, string> = {
  node_reboot_outstanding: "Another reboot of this Node is already on its way",
  node_not_heard: "Central has not heard which start this Node is on, so it cannot be asked: it is offline, "
    + "or its release is older and needs an Install first",
  node_reboot_unavailable: "Central cannot send requests to Nodes right now",
  invalid_operator_reboot: "Central could not read the request",
  node_device_unavailable: "Central does not know this Node any more",
};

/** Why a failed reboot failed, with what an Install's still brings; null for any other. */
export function rebootFailure({ failure, version }: NodeRebootView): string | null {
  if (failure === null) return null;
  return failure === "not_delivered" && version !== null ? `${REBOOT_FAILURES[failure]}. ${NEXT_POWER_CYCLE}`
    : REBOOT_FAILURES[failure];
}

/** A reboot's three steps for `StepProgress`. Not served yet (null): the ask itself is awaited. One
 * that started on another version took every step, and its last says what came of it; any other failed
 * where Central has no time. */
export function rebootSteps(reboot: NodeRebootView | null): ProgressStepView[] {
  if (reboot === null) return askSteps(REBOOT_STEPS, [], null);
  const why = rebootFailure(reboot);
  if (reboot.failure === "other_version") {
    return askSteps(REBOOT_STEPS, reboot.steps, null)
      .map((step, index, steps) => (index === steps.length - 1 ? { ...step, note: `${why}.` } : step));
  }
  return askSteps(REBOOT_STEPS, reboot.steps,
    why === null ? null : { step: firstUndated(REBOOT_STEPS, reboot.steps), note: `${why}.` });
}

/** How a reboot stands, in a few words: why it failed, that it has not come back, or its last step. */
export function rebootWords(reboot: NodeRebootView, untold = false): string {
  if (reboot.failure !== null) return REBOOT_FAILURES[reboot.failure];
  if (reboot.state === "late") return rebootLate(untold).label;
  const reached = reboot.steps.filter((step) => step.at !== null);
  return REBOOT_STEPS[reached[reached.length - 1]?.step ?? "asked"];
}

/** When it was asked (Central's clock, seconds). */
export function rebootAskedAt(reboot: NodeRebootView): number | null {
  return reboot.steps.find((step) => step.step === "asked")?.at ?? null;
}

/** Whether the worker still holds the ask: in progress, and the Node has not answered it. While it
 * does, Central takes no other (its `node_reboot_outstanding`). */
export function rebootOutstanding(reboot: NodeRebootView): boolean {
  return reboot.state === "in_progress" && !reboot.steps.some((step) => step.step === "accepted" && step.at !== null);
}

/** A device read's newest reboot (`reboot`, the only one Central serves), null when it keeps none. */
export function newestReboot(read: object | null | undefined): NodeRebootView | null {
  return (read as { reboot?: NodeRebootView | null } | null | undefined)?.reboot ?? null;
}

/** The reboot `requestId`, while it is still the newest of its Node; else null. */
export function rebootNamed(read: object | null | undefined, requestId: string): NodeRebootView | null {
  const reboot = newestReboot(read);
  return reboot?.request_id === requestId ? reboot : null;
}
