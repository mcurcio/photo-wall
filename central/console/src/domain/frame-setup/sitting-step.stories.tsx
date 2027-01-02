import type { Meta, StoryObj } from "@storybook/react-vite";

import type { SittingView } from "../../generated/contract";
import { LIGHTS, SITTING, STEP, STEPS } from "./frame-setup.fixtures";
import { SittingStep } from "./sitting-step";

const meta = {
  title: "Domain/SittingStep",
  component: SittingStep,
  args: { sitting: SITTING, lights: LIGHTS, busy: false, problem: null, onAnswer: () => {}, onSay: () => Promise.resolve(true), onStop: () => {} },
} satisfies Meta<typeof SittingStep>;

export default meta;
type Story = StoryObj<typeof meta>;
const at = (sitting: Partial<SittingView>): Story => ({ args: { sitting: { ...SITTING, can_restart: false, ...sitting } } });
const LAMP: Partial<SittingView> = { tool: "lamps", light: "sofa", can_skip: true };

/** The TV's settings, each with what the person found. */
export const Settings: Story = at({ tool: "tv-settings", step: STEPS.settings, place: [1, 9] });
/** A look at the TV, asked again for a reason. */
export const Look: Story = at({ tool: "black", step: STEPS.black, place: [2, 9] });
/** The setting behind a fault, turned while the picture that shows the fault stays up. */
export const Fix: Story = at({ tool: "grey-band", step: STEPS.fix, place: [3, 9] });
/** Which lights reach this Frame, those on now ticked. */
export const WhichLights: Story = at({ tool: "room", step: STEPS.reaches, place: [7, 9] });
/** The pad, ready, with what is right and wrong. */
export const Pad: Story = at({ can_restart: true });
/** A lamp changed under the match: what changed, why it starts again, and the way back. */
export const StartedAgain: Story = at({ can_restart: true, can_carry_on: true, narrowed: 0, step: { ...STEP,
  hint: "Sofa lamp went from 80 % to 30 % while you matched, so this match started again: the same picture looks different in other light. Matches you finished earlier still count." } });
/** The pad waits for the Frame. */
export const PadWaiting: Story = at({ can_restart: true, shown: false });
/** One lamp by itself. */
export const WhereIsIt: Story = at({ ...LAMP, step: STEPS.where });
/** A lamp is kept: how close it was, and the next one. */
export const NextLamp: Story = at({ ...LAMP, step: STEPS.next, closeness: "rough" });
/** A lamp has not followed: three ways on. */
export const LampStuck: Story = at({ ...LAMP, step: STEPS.where, shown: false, late: true,
  waiting: [{ light: "shelf", name: "Shelf lights", by_hand: false, level: 0 }] });
/** Lights nobody but a person can switch. */
export const SwitchByHand: Story = at({ ...LAMP, step: STEPS.where, shown: false, waiting: [
  { light: "sofa", name: "Sofa lamp", by_hand: true, level: 1 }, { light: "shelf", name: "Shelf lights", by_hand: true, level: 0 }] });
/** The person's own photo: no picture of it here. */
export const Difference: Story = at({ tool: "difference", step: STEPS.difference, place: [9, 9] });
/** Which lamp changed. */
export const WhichLamp: Story = at({ tool: "changed", step: STEPS.which });
/** The house has no lamp to name. */
export const NoLamps: Story = { args: { ...at({ tool: "changed", step: STEPS.which }).args, lights: [] } };
/** The Frame shows nothing of it. */
export const NotShown: Story = at({ shown: false, unseen: true });
/** The answer was refused. */
export const Refused: Story = { args: { problem: "lamps_busy" } };
