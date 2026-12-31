import type { Meta, StoryObj } from "@storybook/react-vite";

import { FrameSetup } from "./frame-setup";
import { EVENING, FINISHED, NEW, PARTLY, SITTING } from "./frame-setup.fixtures";

const meta = {
  title: "Domain/FrameSetup",
  component: FrameSetup,
  args: { view: PARTLY, busy: false, problem: null, ended: null, now: EVENING, onOpen: () => {}, onCarryOn: () => {}, onHold: () => {} },
} satisfies Meta<typeof FrameSetup>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Nothing set up yet: what it takes, and the first part. */
export const New: Story = { args: { view: NEW } };
/** The room and two of four lights matched: the next light by name. */
export const Partly: Story = {};
/** Everything matched: nothing is next. */
export const Finished: Story = { args: { view: FINISHED } };
/** A part just ended: what it means. */
export const JustEnded: Story = { args: { ended: { part: "room", how: "done" } } };
/** The lights together did not add up: the greys are named, and offered. */
export const GreysOff: Story = { args: { ended: { part: "lights", how: "greys-off" } } };
/** A display that hides fine patterns: its greys rest on the lamps, unchecked. */
export const Unproved: Story = { args: { view: { ...FINISHED, unproved: true } } };
/** A part is open, here before a reload or on another phone. */
export const CarryOn: Story = { args: { view: { ...PARTLY, sitting: { ...SITTING, part: "lights" } } } };
/** "Just for now" is in force. */
export const Held: Story = { args: { view: { ...PARTLY, hold: { brighter: -1, warmer: 0, until: EVENING + 11 * 3600 } } } };
/** Lamps by day: it says when to come back. */
export const TooLight: Story = { args: { problem: "too_light" } };
/** No display seen on the Frame. */
export const NoDisplay: Story = { args: { view: { ...NEW, display_name: null, steps: [] } } };
