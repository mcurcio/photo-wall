import type { Meta, StoryObj } from "@storybook/react-vite";

import type { DisplaySetupView, RunView, StepView } from "../generated/contract";
import type { PictureSession } from "./frame-picture";
import { MeasuredSetup } from "./measured-setup";

const NOW = 1_797_480_000;
const SESSION_ID = "5b7f0c1e-2d4a-4f6b-9c8e-1a2b3c4d5e6f";
const SESSION = {
  view: null, phase: "live", draft: { hardware: {}, software: {}, light: {}, signal: {}, pattern: {} }, dirty: false,
  changeHardware: () => {}, changeSoftware: () => {}, changeLight: () => {}, changeSignalRange: () => {},
  changeTestPattern: () => {}, done: async () => true, revert: async () => {},
  restore: async () => ({ ok: false, error: "session_ended" }), busy: false, error: null, unavailable: null,
  waitingFor: null, latest: 0, savedAt: null, leftAt: null, adoptRun: () => {}, sessionId: SESSION_ID,
} satisfies PictureSession;

// The room as the meter sees it: the screen in the middle, the grey card to its right.
const CELLS = Array.from({ length: 18 * 24 }, (_, index) => {
  const r = Math.floor(index / 24);
  const c = index % 24;
  if (r >= 5 && r < 13 && c >= 6 && c < 16) return 0.95;
  if (r >= 8 && r < 11 && c >= 18 && c < 21) return 0.45;
  return 0.12;
});
const NAMES = ["steady", "locate", "signal-range", "display", "lamps", "additivity", "tone", "colour", "daylight",
  "shadows", "check"];
const steps = (done: number, outcomes: Record<string, string> = {}): StepView[] => NAMES.map((step, index) => ({
  step, state: index < done ? (step === "colour" ? "skipped" : "done") : index === done ? "running" : "waiting",
  outcome: outcomes[step] ?? (step === "colour" && index < done ? "no-colorimeter" : null), numbers: {},
}));
const run = (state: RunView["state"], done: number, failure: string | null = null): RunView => ({
  run_id: "0e7c1d9a-6f4b-4c2e-9a1d-3b5c7e9f1a2b", state, steps: steps(done, { tone: "no-correction", daylight: "learning" }),
  failure, started_at: NOW - 300, ended_at: null, card_cells: [210, 211, 234, 235], session_id: SESSION_ID,
});
const SETUP: DisplaySetupView = {
  frame_id: "lobby", display_id: "8b9e4f2d-1c3a-4b5e-8f7d-2a6c9e0b1d34",
  meter: { device_id: "device-1", recorded_at: NOW - 5, camera: "imx708", columns: 24, rows: 18, cells: CELLS, colorimeter: false },
  run: null,
  status: { how: "not-set-up", display_corrected: null, exact_colour: false, lamps_learned: 0, lamps_after_dark: 0,
    additivity_off: false, daylight: "none", set_at: null },
  found: [],
};

const meta = {
  title: "Domain/MeasuredSetup",
  component: MeasuredSetup,
  args: { frameId: "lobby", setup: SETUP, session: SESSION, ready: true, now: NOW, onChanged: () => {}, onLeave: () => {} },
} satisfies Meta<typeof MeasuredSetup>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The meter sends pictures: place it and the card, tap the card's cells, Start. */
export const Place: Story = {};
/** No meter is sending pictures: by eye instead. */
export const NoMeter: Story = { args: { setup: { ...SETUP, meter: null } } };
/** Measuring: each lamp, one at a time. */
export const Measuring: Story = { args: { setup: { ...SETUP, run: run("running", 4) } } };
/** The measured steps are done: the person's Shadows. */
export const Shadows: Story = { args: { setup: { ...SETUP, run: run("waiting-for-person", 9) } } };
/** The run stopped: the display's light kept changing. */
export const Stopped: Story = { args: { setup: { ...SETUP, run: run("failed", 0, "display_unsteady") } } };
