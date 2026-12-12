import { everydayCommands } from "./domain/everyday-api.ts";
import { hold, resumeSchedule } from "./powerScheduleApi.js";

/**
 * Home's writes (decision 0036): each is its owner's own route, reached through the owner's own
 * module, and handed to the Home page as one port by its route (neutralRoutes.jsx), so the page
 * and its domain components name no write themselves. Nothing here is a new way to write: All off,
 * All on and Resume schedule are the week page's (powerScheduleApi.js). The everyday actions (decision
 * 0036, slice 3: Skip and Previous on a wall or a Frame, Never show and Show again, Pause and Carry on,
 * Back to normal) are domain/everyday-api.ts's. Nothing is asked of a Node here: its own page does
 * (owner, 2026-12-11, N3 = A).
 */
export const homeCommands = Object.freeze({
  hold,
  resumeSchedule,
  ...everydayCommands,
});
