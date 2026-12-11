import { hold, resumeSchedule } from "./powerScheduleApi.js";

/**
 * Home's writes (decision 0036): each is its owner's own route, reached through the owner's own
 * module, and handed to the Home page as one port by its route (neutralRoutes.jsx), so the page
 * and its domain components name no write themselves. Nothing here is a new way to write: All off,
 * All on and Resume schedule are the week page's (powerScheduleApi.js). Nothing is asked of a Node here:
 * its own page does (owner, 2026-12-11, N3 = A).
 */
export const homeCommands = Object.freeze({
  hold,
  resumeSchedule,
});
