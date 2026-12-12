import type { Meta, StoryObj } from "@storybook/react-vite";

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
/** An everyday action asked of it that it has not shown yet (decision 0036, slice 3). */
export const Requested: Story = {
  args: { chip: { severity: "ok", label: "Showing" }, line: "Evenings · until 23:00", requested: "Skip requested" },
};
/** The last read is not current: greyed, with since when. */
export const Stale: Story = { args: { stale: "Can't tell since 21:04" } };
/** At phone width, two across: half the width, and its menu opens as a sheet. */
export const Phone: Story = {
  args: { menu: { ...MENU, as: "sheet" }, chip: { severity: "alarm", label: "Not showing" }, line: null },
  decorators: [(Story) => <div className="w-44"><Story /></div>],
};
