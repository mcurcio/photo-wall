import type { Meta, StoryObj } from "@storybook/react-vite";

import { AckBadge } from "./ack-badge";
import { ProblemCard } from "./problem-card";
import { WallTile } from "./wall-tile";

const MENU = {
  label: "More actions for Living room left",
  as: "popup" as const,
  items: [
    { label: "Why is this playing?", href: "#/wall/frames/living-left/overview" },
    { label: "Open Frame", href: "#/wall/frames/living-left/overview" },
  ],
};

const meta = {
  title: "Patterns/WallTile",
  component: WallTile,
  args: {
    name: "Living room left",
    href: "#/wall/frames/living-left/overview",
    chip: { severity: "ok", label: "Showing" },
    line: "Evenings · until 23:00",
    menu: MENU,
  },
  decorators: [(Story) => <div className="w-56"><Story /></div>],
} satisfies Meta<typeof WallTile>;

export default meta;
type Story = StoryObj<typeof meta>;

/** What plays and until when. */
export const Showing: Story = {};
/** Dark on purpose: why, and until when. */
export const Resting: Story = { args: { chip: { severity: "ok", label: "Resting" }, line: "Night off until 07:00" } };
/** Should be showing and is not: the chip alone; its row above the wall has since when and Find the cause. */
export const NotShowing: Story = {
  args: { chip: { severity: "alarm", label: "Not showing" }, line: null },
};
/** No report: the chip alone, never a guess. */
export const CantTell: Story = {
  args: { chip: { severity: "unknown", label: "Can't tell" }, line: null },
};
/** Playing, with something to look at. */
export const NeedsALook: Story = {
  args: { chip: { severity: "notice", label: "Needs a look" }, line: null },
};
/** On its way by itself: the step and its count. */
export const GettingReady: Story = {
  args: { chip: { severity: "notice", label: "Getting ready" }, line: "Preparing photos, 3 of 12" },
};
/** Still in setup: its step on a `todo` chip, and no actions (the tile opens its page). */
export const Setup: Story = {
  args: { chip: { severity: "todo", label: "Check its Position" }, line: "Check where the picture sits on its display", menu: undefined },
};
/** The last read is not current: greyed, with since when. */
export const Stale: Story = { args: { stale: "Can't tell since 21:04" } };
/** At phone width, two across: half the width, and its menu opens as a sheet. */
export const Phone: Story = {
  args: { menu: { ...MENU, as: "sheet" }, chip: { severity: "alarm", label: "Not showing" }, line: null },
  decorators: [(Story) => <div className="w-44"><Story /></div>],
};
/** A skip on its way: "Sent, waiting for the Frame" under the line until the next photo is presented. */
export const Requested: Story = { args: { ask: <AckBadge state="requested" /> } };
/** The Frame presented the next photo: said for one read, with its time. */
export const Presented: Story = { args: { ask: <AckBadge state="acknowledged" at="21:04:07" /> } };
/** Central refused the skip: why, in words, on the tile it was pressed on; pressing Skip again is the fix. */
export const Refused: Story = {
  args: {
    ask: (
      <ProblemCard scope="action" variant="inline" verdict={{ severity: "notice", label: "Not done", receipt: null }}
        what="Not skipped: this photo is kept until Evenings ends." doing={null} />
    ),
  },
};
/** Paused while lit: still Showing, and until when it holds its photo. */
export const PausedShowing: Story = { args: { line: "Paused until 22:04" } };
