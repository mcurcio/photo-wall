import type { DisplaySetupView, RunView, SetupStatusView, StepView } from "../generated/contract";
import type { ProgressStepView } from "../patterns/step-progress";

/*
 * Display setup in words (decision 0041 §2, §7): the status line from Central's facts, each step's
 * name and what came of it. Central states facts only; every sentence about setup lives here. Pure,
 * no markup. Never the forbidden words (design language: not "calibration", not "draft", not
 * "on screen").
 */

/** Each step a run takes, in its order, by Central's step name (central/display_setup/model.py Step). */
export const STEP_NAMES: Record<string, string> = {
  steady: "The room holds still",
  locate: "Finding the screen and the card",
  "signal-range": "Signal range",
  display: "The display's own settings",
  lamps: "Each lamp, one at a time",
  additivity: "Lamps together",
  tone: "Photo Wall's correction",
  colour: "Exact colour",
  daylight: "Daylight",
  shadows: "Shadows",
  check: "Check and keep",
};

/** What came of a step, by its outcome word; a word not listed reads as the step's own state. */
const OUTCOME_WORDS: Record<string, string> = {
  "room-moving": "the room's light moved a little; the readings allow for it",
  "no-correction": "the display needed no correction",
  corrected: "Photo Wall corrects what the display left",
  "check-after-dark": "a lamp is faint against the daylight: run setup again after dark for it",
  off: "the lamps together read differently from each alone",
  "no-lamps": "no room lights that Photo Wall can switch",
  "too-few-lamps": "one lamp: nothing to add up",
  "no-colorimeter": "no colorimeter on the meter",
  learning: "still learning: it improves with each clear day",
  "no-place": "set the house's place in Settings › House to learn the daylight",
  "no-meter": "no meter: set up by eye instead",
  "not-offered": "this display doesn't offer it to Photo Wall",
  full: "Full",
  limited: "Limited",
};

/** Why a run stopped, by Central's failure word. */
const FAILURE_WORDS: Record<string, string> = {
  display_unsteady: "The display's light kept changing. Let it warm up for ten minutes and start again.",
  screen_not_seen: "The meter can't see the screen. Point it at the screen and start again.",
  card_on_screen: "The grey card you chose is on the screen. Choose the card beside it and start again.",
  central_stopped: "Photo Wall restarted during setup. Start again.",
  "timeout:picture": "The Frame did not show the change in time. Check that it is on and start again.",
  "timeout:pattern": "The Frame did not show the pattern in time. Check that it is on and start again.",
  "timeout:meter": "The meter stopped sending pictures. Check its Node and start again.",
  "timeout:lamps": "A lamp did not reach its level in time. Check it in the smart home and start again.",
};

export function failureWords(failure: string | null): string {
  if (failure === null) return "Setup stopped.";
  return FAILURE_WORDS[failure] ?? `Setup stopped. Photo Wall's answer: ${failure}`;
}

export function outcomeWords(step: StepView): string | null {
  if (step.outcome === null) return null;
  return OUTCOME_WORDS[step.outcome] ?? step.outcome;
}

const STATE: Record<string, ProgressStepView["state"]> = {
  waiting: "waiting", running: "current", done: "done", skipped: "done", failed: "failed",
};

/** The run's measured steps as StepProgress rows (the person's two, Shadows and Check, are the page's). */
export function runProgress(run: RunView): ProgressStepView[] {
  return run.steps.filter((step) => step.step !== "shadows" && step.step !== "check").map((step) => {
    const said = outcomeWords(step);
    return {
      label: STEP_NAMES[step.step] ?? step.step,
      state: STATE[step.state] ?? "waiting",
      at: step.state === "skipped" ? "Skipped" : null,
      ...(said === null ? {} : { note: said }),
    };
  });
}

const HOW: Record<SetupStatusView["how"], string> = {
  "not-set-up": "Not set up yet",
  "by-eye": "Set up by eye",
  measured: "Measured",
  colorimeter: "Measured with a colorimeter",
};

/**
 * The one-line status: how the display was set up, then what it found, e.g. "Measured · display
 * needed no correction · 6 lamps learned · daylight learning".
 */
export function statusLine(status: SetupStatusView): string {
  const parts = [HOW[status.how]];
  if (status.display_corrected === false) parts.push("display needed no correction");
  if (status.display_corrected === true) parts.push("Photo Wall corrects the display");
  if (status.exact_colour) parts.push("exact colour");
  if (status.lamps_learned > 0) parts.push(status.lamps_learned === 1 ? "1 lamp learned" : `${status.lamps_learned} lamps learned`);
  if (status.lamps_after_dark > 0) parts.push(`${status.lamps_after_dark} to check after dark`);
  if (status.additivity_off) parts.push("lamps together read differently");
  if (status.daylight !== "none") parts.push(status.daylight === "learned" ? "daylight learned" : "daylight learning");
  return parts.join(" · ");
}

/** Where the person stands with the newest run. */
export type RunPhase = "none" | "running" | "for-you" | "ended";

export function runPhase(view: DisplaySetupView, sessionId: string | null): RunPhase {
  const run = view.run;
  if (run === null) return "none";
  if (run.state === "running") return "running";
  if (run.state === "waiting-for-person") return run.session_id === sessionId ? "for-you" : "ended";
  return "ended";
}

/** The meter is stating pictures now (its newest is under a minute and a half old). */
export function meterPresent(view: DisplaySetupView, now: number): boolean {
  return view.meter !== null && now - view.meter.recorded_at < 90;
}

/** The meter's picture as rows of cells, top left first, each a brightness 0..1 or null (clipped). */
export function meterRows(view: DisplaySetupView): (number | null)[][] {
  if (view.meter === null) return [];
  const columns = view.meter.columns ?? 24;
  const rows: (number | null)[][] = [];
  for (let start = 0; start < view.meter.cells.length; start += columns) rows.push(view.meter.cells.slice(start, start + columns));
  return rows;
}
