import type { Meta, StoryObj } from "@storybook/react-vite";

import { AckBadge } from "./ack-badge";
import { FrameTile } from "./crop-thumb";
import { crop } from "./fit-board.fixtures";
import { ProblemCard } from "./problem-card";
import { WallTile } from "./wall-tile";

/* What the Frame presents, as Home draws it (domain/presented-picture.tsx): a fluid FrameTile over local pictures. */
const LANDSCAPE = 1100 / 620;
const PORTRAIT = 520 / 900;
const photo = (key: string, w: number, h: number, aspect = LANDSCAPE, faded = false) => (
  <FrameTile fluid decorative aspect={aspect} lead={crop(key, w, h, aspect)} label="" faded={faded} />
);
const emptyShape = (empty: "unknown" | "nothing", emptyText = "", aspect = LANDSCAPE) => (
  <FrameTile fluid decorative aspect={aspect} lead={null} label="" empty={empty} emptyText={emptyText} />
);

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

/** What its Node presents, above the words, at the Frame's shape (the live map, decision 0039). */
export const Presenting: Story = { args: { picture: photo("living", 3, 2) } };
/** A portrait Frame: its picture is taller, at its own shape, never cut to even the row. */
export const PresentingPortrait: Story = {
  args: { name: "By the window", picture: photo("window", 4, 3, PORTRAIT), menu: { ...MENU, label: "More actions for By the window" } },
};
/** A skip on its way: the old photo stays, with "Sent, waiting for the Frame", until the Node presents the next. */
export const SkipWaiting: Story = { args: { picture: photo("living", 3, 2), ask: <AckBadge state="requested" /> } };
/** The Node presented the next photo: the new picture and "Presented · 21:04:07" in the same read. */
export const SkipPresented: Story = { args: { picture: photo("next", 4, 5), ask: <AckBadge state="acknowledged" at="21:04:07" /> } };
/** Resting for Night off: the solid shape (known: nothing presented), the line says why. */
export const NothingPresented: Story = {
  args: { chip: { severity: "ok", label: "Resting" }, line: "Night off until 07:00", picture: emptyShape("nothing") },
};
/** Not showing: the solid shape; the chip and its row above the wall say the rest. */
export const NotShowingNothingPresented: Story = {
  args: { chip: { severity: "alarm", label: "Not showing" }, line: null, picture: emptyShape("nothing") },
};
/** Central could not give the photo's picture: "Photo not available" in the Frame's shape. */
export const PhotoNotAvailable: Story = { args: { picture: emptyShape("nothing", "Photo not available") } };
/** Its Node not reached: the dashed shape and no photo, never a last-known one. */
export const CantTellPicture: Story = {
  args: { chip: { severity: "unknown", label: "Can't tell" }, line: null, picture: emptyShape("unknown") },
};
/** Home's read is not current: the last photo faded, the tile sunk and dashed, since when. */
export const StalePicture: Story = { args: { stale: "Can't tell since 21:04", picture: photo("living", 3, 2, LANDSCAPE, true) } };
/** Paused: the held photo, and until when. */
export const PausedPicture: Story = { args: { line: "Paused until 22:04", picture: photo("living", 3, 2) } };
/** At phone width: the picture above the words, edge to edge; the menu a sheet. */
export const PhonePicture: Story = {
  args: { menu: { ...MENU, as: "sheet" }, picture: photo("living", 3, 2) },
  decorators: [(Story) => <div className="w-44"><Story /></div>],
};
