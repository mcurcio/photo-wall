/**
 * Restart Player in words (decision 0038): each step, each way it can fail and each reason Central
 * does not take the request, an exhaustive `Record` over the generated contract, so a code Central
 * adds (central/fleet/player_restart.py) and this module does not word fails the typecheck; and a
 * restart's steps as `StepProgress` draws them. Pure.
 */
import type { PlayerRestartRefusal, PlayerRestartView, RestartFailure, RestartStepName } from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress";
import { timeOfDay } from "../timeWords.js";

/** Each step of a restart, as its line says it. */
export const RESTART_STEPS: Record<RestartStepName, string> = {
  asked: "Asked",
  stopped: "Stopped",
  starting_up: "Starting up",
  running: "Running",
};
export const RESTART_ORDER: readonly RestartStepName[] = ["asked", "stopped", "starting_up", "running"];

/** Why a restart did not finish, in plain words naming the part. */
export const RESTART_FAILURES: Record<RestartFailure, string> = {
  not_delivered: "The request did not reach the Pi: it has no connection to Central, or it did not answer.",
  another_in_progress: "The Pi was already restarting its Player for another request.",
  player_not_prepared: "The Pi has no Player ready to start yet.",
  could_not_stop: "The Player could not be stopped, so nothing was started.",
  could_not_start: "The Player was stopped and could not be started again.",
  new_run_stopped: "The Player started again and then stopped.",
  new_run_not_responding: "The Player started again and is not responding.",
  node_rebooted: "The Node restarted before this was done.",
};

/** The failures of the Player that was started: it got as far as its last step and that one failed,
 * whatever Central recorded of the steps before it. */
const OF_THE_NEW_RUN: ReadonlySet<RestartFailure> = new Set(["new_run_stopped", "new_run_not_responding"]);

/** A restart past Central's limit: it may still end, and its steps go on being read. */
export const RESTART_LATE = "Has not come back";
export const RESTART_LATE_WHY = "The Player has not said it is running since it was asked to restart.";

/** Why Central did not take a restart request, in plain words: every code Central can answer. */
export const RESTART_REFUSALS: Record<PlayerRestartRefusal, string> = {
  node_player_restart_outstanding: "Another restart of this Pi's Player is already on its way.",
  node_player_not_heard: "Central does not hear this Pi's Player now, so it cannot be asked.",
  node_device_unavailable: "Central does not know this Pi any more.",
  node_player_restart_unavailable: "Central cannot send requests to Pis right now.",
  invalid_operator_player_restart: "Central could not read the request.",
};

/** A restart's four steps for `StepProgress`: reported ones done with their time, the next one
 * awaited (or failed, where it stopped), the rest not yet. A request Central did not take
 * (`refusedNote`) stopped at its first step: nothing is awaited. */
export function restartSteps(view: PlayerRestartView | null, refusedNote?: string): ProgressStepView[] {
  const failed = (step: RestartStepName, note: string): ProgressStepView => ({ label: RESTART_STEPS[step], state: "failed", note });
  const waiting = (step: RestartStepName): ProgressStepView => ({ label: RESTART_STEPS[step], state: "waiting" });
  if (refusedNote !== undefined) {
    return RESTART_ORDER.map((step, index) => (index === 0 ? failed(step, refusedNote) : waiting(step)));
  }
  const at = new Map((view?.steps ?? []).map((step) => [step.step, step.at]));
  const failure = view?.failure ?? null;
  const last = RESTART_ORDER.length - 1;
  const undated = RESTART_ORDER.findIndex((step) => at.get(step) == null);
  const next = failure !== null && OF_THE_NEW_RUN.has(failure) ? last : undated;
  return RESTART_ORDER.map((step, index) => {
    const time = at.get(step) ?? null;
    if (time !== null || (next !== -1 && index < next)) {
      return { label: RESTART_STEPS[step], state: "done", at: time === null ? null : timeOfDay(time) };
    }
    if (index !== next) return waiting(step);
    return failure !== null ? failed(step, RESTART_FAILURES[failure]) : { label: RESTART_STEPS[step], state: "current" };
  });
}
