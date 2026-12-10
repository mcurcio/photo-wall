import { everydayCommands } from "./domain/everyday-api.ts";
import { askReboot } from "./fleetCommands.js";
import { checkConnection } from "./libraryApi.js";
import { hold, resumeSchedule } from "./powerScheduleApi.js";

/**
 * Home's writes (decision 0036): each is its owner's own route, reached through the owner's own
 * module, and handed to the Home page as one port by its route (neutralRoutes.jsx), so the page
 * and its domain components name no write themselves. Nothing here is a new way to write: All off,
 * All on and Resume schedule are the week page's (powerScheduleApi.js), Check now is Settings ›
 * Photo library's (libraryApi.js), and Reboot the Pi is the fleet's one way to ask it
 * (fleetCommands.js `askReboot`, the Pi page's too). Restart app is the Home page's own request
 * (domain/pi-actions.tsx). The everyday actions (decision 0036, slice 3: Skip and Previous on a
 * wall or a Frame, Never show and Show again, Pause and Carry on, Back to normal) are
 * domain/everyday-api.ts's.
 */
export const homeCommands = Object.freeze({
  hold,
  resumeSchedule,
  checkConnection,
  ...everydayCommands,
  askReboot,
});
