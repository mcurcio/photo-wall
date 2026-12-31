import type { Meta, StoryObj } from "@storybook/react-vite";

import type { SittingView } from "../../generated/contract";
import { LIGHTS, SITTING } from "./frame-setup.fixtures";
import { SittingStep } from "./sitting-step";

const meta = {
  title: "Domain/SittingStep",
  component: SittingStep,
  args: { sitting: SITTING, display: "Samsung QN43Q8F", lights: LIGHTS, busy: false, problem: null, onAnswer: () => {}, onStop: () => {} },
} satisfies Meta<typeof SittingStep>;

export default meta;
type Story = StoryObj<typeof meta>;
const at = (sitting: Partial<SittingView>): Story => ({ args: { sitting: { ...SITTING, ...sitting } } });
const LAMP: Partial<SittingView> = { part: "lights", kind: "light", light: "sofa", light_name: "Sofa lamp", cards: [1, 2, 3] };

/** Rung 1: the display's own menu, named by what each control does. */
export const PlainestPicture: Story = at({ part: "display", ask: "plainest", kind: null });
/** Something still changes the picture: what to look for. */
export const StillDiffer: Story = at({ part: "display", ask: "plainest", kind: null, hint: "still-differ" });
export const Black: Story = at({ part: "display", ask: "black", kind: null,
  codes: [1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32] });
export const OwnLight: Story = at({ part: "display", ask: "own-light", kind: null });
export const GreysGlance: Story = at({ part: "display", ask: "glance", kind: null });
export const GreysSquare: Story = at({ part: "greys", ask: "square", kind: null });
/** Rung 2: which lights reach this Frame, those on now ticked. */
export const WhichLights: Story = at({ ask: "reaches", kind: null });
export const HangTheCard: Story = at({ ask: "hang", kind: null });
/** The pad, ready. */
export const Pad: Story = {};
/** The pad waits for the Frame. */
export const PadWaiting: Story = at({ shown: false });
/** The match is kept; its colour is asked. */
export const Colour: Story = at({ ask: "colour", closeness: "close" });
export const DoesItStillMatch: Story = at({ ask: "steady", closeness: "close" });
/** Rung 3: one lamp by itself. */
export const WhereIsIt: Story = at({ ...LAMP, ask: "where" });
export const OtherCard: Story = at({ ...LAMP, ask: "compare", card: 3 });
export const NextLight: Story = at({ ...LAMP, ask: "next", closeness: "rough", left: ["Reading lamp", "Shelf lights"] });
/** A lamp has not followed: three ways on. */
export const LampStuck: Story = at({ ...LAMP, ask: "where", shown: false, late: true,
  waiting: [{ light: "shelf", name: "Shelf lights", by_hand: false, level: 0 }] });
/** Lights nobody but a person can switch. */
export const SwitchByHand: Story = at({ ...LAMP, ask: "where", shown: false, waiting: [
  { light: "sofa", name: "Sofa lamp", by_hand: true, level: 1 }, { light: "shelf", name: "Shelf lights", by_hand: true, level: 0 }] });
export const DoesItLookLikeAPrint: Story = at({ part: "print", ask: "print", kind: null });
/** The Frame shows nothing of it. */
export const NotShown: Story = at({ shown: false, unseen: true });
/** The answer was refused. */
export const Refused: Story = { args: { problem: "lamps_busy" } };
