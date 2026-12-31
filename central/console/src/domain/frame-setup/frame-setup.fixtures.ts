import type { SetupLightView, SetupStepView, SetupView, SittingView } from "../../generated/contract";

/** A Thursday evening after dark (Central's clock). */
export const EVENING = 1_798_776_600;
const HOUR = 3600;

const light = (id: string, name: string, on: boolean, matched: boolean): SetupLightView => ({
  light: id, name, on, asked: true, reaches: matched ? true : null, matched_at: matched ? EVENING - HOUR : null,
  closeness: matched ? "close" : null,
});
export const LIGHTS: SetupLightView[] = [
  light("sofa", "Sofa lamp", true, true), light("ceiling", "Ceiling", true, true), light("reading", "Reading lamp", false, false),
  light("shelf", "Shelf lights", false, false),
];

const step = (part: SetupStepView["part"], state: SetupStepView["state"], more: Partial<SetupStepView> = {}): SetupStepView =>
  ({ part, state, at: null, done: null, of: null, ...more });
export const NEW: SetupView = {
  frame_id: "lobby", display_name: "Samsung QN43Q8F", dark: true, sun_up: false,
  steps: [step("display", "to-do"), step("greys", "to-do"), step("room", "to-do"), step("lights", "to-do", { done: 0, of: 4 }),
    step("daylight", "guess", { done: 0 })],
  next: "display", next_light: null, lights: LIGHTS.map((each) => ({ ...each, reaches: null, matched_at: null, closeness: null })),
  together: null, room: null, unproved: false, paper_at: null, sitting: null, hold: null, ended: null,
};
export const PARTLY: SetupView = {
  ...NEW, lights: LIGHTS, next: "lights", next_light: "Reading lamp",
  steps: [step("display", "done", { at: EVENING - 2 * 24 * HOUR }), step("greys", "done", { at: EVENING - 2 * 24 * HOUR }),
    step("room", "done", { at: EVENING - HOUR }), step("lights", "to-do", { done: 2, of: 4, at: EVENING - HOUR }),
    step("daylight", "guess", { done: 0 })],
};
export const FINISHED: SetupView = {
  ...PARTLY, next: null, next_light: null,
  steps: PARTLY.steps.map((each) => each.part === "lights" ? { ...each, state: "done", done: 4 }
    : each.part === "daylight" ? { ...each, state: "done", done: 3, at: EVENING - 9 * HOUR } : each),
};

export const SITTING: SittingView = {
  sitting_id: "7d1f0c1e-2d4a-4f6b-9c8e-1a2b3c4d5e6f", sequence: 5, part: "room", ask: "pad", kind: "room", light: null,
  light_name: null, low: false, level: null, card: 1, cards: [1], hint: null, row: 0, codes: [], narrowed: 0.4, closeness: null,
  left: [], shown: true, waiting: [], late: false, unseen: false, lease_until: EVENING + 600,
};
