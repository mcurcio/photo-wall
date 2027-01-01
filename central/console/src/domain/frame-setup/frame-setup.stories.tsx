import type { Meta, StoryObj } from "@storybook/react-vite";

import { FrameSetup } from "./frame-setup";
import { BY_DAYLIGHT, EVENING, FINISHED, MIXED, NEW, PARTLY, SITTING } from "./frame-setup.fixtures";

const meta = {
  title: "Domain/FrameSetup",
  component: FrameSetup,
  args: { name: "Lobby", view: PARTLY, busy: false, problem: null, ended: null, now: EVENING, onOpen: () => {}, onCarryOn: () => {}, onHold: () => {}, onSteps: () => {} },
} satisfies Meta<typeof FrameSetup>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Nothing set up yet: what it takes, and the first evening's start. */
export const New: Story = { args: { view: NEW } };
/** The TV and two of four lamps are done: the first evening goes on. */
export const Partly: Story = {};
/** Every other way a tool can stand: skipped, can't tell, or out of date. */
export const Mixed: Story = { args: { view: MIXED } };
/** By day: what needs the dark says so, and so does what comes next. */
export const ByDay: Story = { args: { view: BY_DAYLIGHT } };
/** Everything done: nothing is next. */
export const Finished: Story = { args: { view: FINISHED } };
/** A tool just ended: what it means. */
export const JustEnded: Story = { args: { ended: { words: "Brightness is set, and white on the screen matches paper.", next: null } } };
/** Something could not be told: the setup goes on. */
export const Unsure: Story = { args: { ended: { words: "That's fine. Photo Wall keeps its standard setting, and you can look again any time.", next: null } } };
/** The lamps together did not add up: the greys are named, and offered. */
export const GreysOff: Story = { args: { ended: { words: "The lamps do not add up: the greys need another look, about two minutes. Your matches are kept.", next: "greys" } } };
/** A TV that hides fine patterns: its greys rest on the lamps, unchecked. */
export const Unproved: Story = { args: { view: { ...FINISHED, unproved: true } } };
/** A tool is open, here before a reload or on another phone. */
export const CarryOn: Story = { args: { view: { ...PARTLY, sitting: { ...SITTING, tool: "lamps" } } } };
/** "Just for now" is in force. */
export const Held: Story = { args: { view: { ...PARTLY, hold: { brighter: -1, warmer: 0, until: EVENING + 11 * 3600 } } } };
const NEWER = { number: 3, news: "Clearer words for the grey band, and menu names for LG TVs.", partly: false };
/** Newer steps were found: what they bring, and one button. */
export const NewSteps: Story = { args: { view: { ...PARTLY, steps: { number: 2, since: null, newer: NEWER } } } };
/** Some of them are for a newer Central, and the steps in use were taken by hand: both are said. */
export const NewStepsPartly: Story = { args: { view: { ...PARTLY, steps: { number: 3, since: EVENING - 26 * 3600, newer: { ...NEWER, number: 4, partly: true } } } } };
/** Newer steps are in use: the way back. */
export const StepsTaken: Story = { args: { view: { ...PARTLY, steps: { number: 3, since: EVENING - 600, newer: null } } } };
/** Lamps by day: it says when to come back. */
export const TooLight: Story = { args: { problem: "too_light" } };
/** No TV seen on the Frame. */
export const NoDisplay: Story = { args: { view: { ...NEW, display_name: null, tools: [] } } };
