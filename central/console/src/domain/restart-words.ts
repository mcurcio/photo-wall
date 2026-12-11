/**
 * Restart Player in words (decision 0038): each step, each way it can fail and each reason Central
 * does not take the request, an exhaustive `Record` over the generated contract, so a code Central
 * adds (central/fleet/player_restart.py) and this module does not word fails the typecheck; and a
 * restart's steps as `StepProgress` draws them. Pure.
 */
import type { PlayerRestartRefusal, PlayerRestartView, RestartFailure, RestartStepName } from "../generated/contract.ts";
import type { ProgressStepView } from "../patterns/step-progress";
import { askSteps, firstUndated } from "./ask-steps.ts";

/** Each step of a restart, in order, as its line says it. */
export const RESTART_STEPS: Record<RestartStepName, string> = {
  asked: "Asked",
  stopped: "Stopped",
  starting_up: "Starting up",
  running: "Running",
};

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

/** Why a late one (domain/ask-steps.ts `ASK_LATE`) reads so. */
export const RESTART_LATE_WHY = "The Player has not said it is running since it was asked to restart.";

/** Why Central did not take a restart request, in plain words: every code Central can answer. */
export const RESTART_REFUSALS: Record<PlayerRestartRefusal, string> = {
  node_player_restart_outstanding: "Another restart of this Pi's Player is already on its way.",
  node_player_not_heard: "Central does not hear this Pi's Player now, so it cannot be asked.",
  node_device_unavailable: "Central does not know this Pi any more.",
  node_player_restart_unavailable: "Central cannot send requests to Pis right now.",
  invalid_operator_player_restart: "Central could not read the request.",
};

/** A restart's four steps for `StepProgress` (domain/ask-steps.ts). A failed one stopped at the first
 * step Central has no time for, or at its last when the Player that was started failed. A request
 * Central did not take (`refusedNote`) stopped at its first step: nothing is awaited. */
export function restartSteps(view: PlayerRestartView | null, refusedNote?: string): ProgressStepView[] {
  const served = view?.steps ?? [];
  const failure = view?.failure ?? null;
  if (refusedNote !== undefined) return askSteps(RESTART_STEPS, [], { step: "asked", note: refusedNote });
  return askSteps(RESTART_STEPS, served, failure === null ? null : {
    step: OF_THE_NEW_RUN.has(failure) ? "running" : firstUndated(RESTART_STEPS, served), note: RESTART_FAILURES[failure],
  });
}
