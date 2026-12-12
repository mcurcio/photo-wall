import type { Meta, StoryObj } from "@storybook/react-vite";
import type * as React from "react";

import { FrameTile } from "./crop-thumb";
import { crop } from "./fit-board.fixtures";
import { NowNextStrip, WallMap, type WallMapFrame } from "./wall-map";
import { WallTile } from "./wall-tile";

const tile = (name: string, label = "Showing", severity: "ok" | "alarm" | "notice" | "unknown" | "todo" = "ok", line: string | null = "Evenings · until 23:00",
  picture?: React.ReactNode) => (
  <WallTile name={name} href="#/wall/frames/sample/overview" chip={{ severity, label }} line={line} picture={picture}
    menu={{ label: `More actions for ${name}`, as: "popup", items: [{ label: "Open Frame", href: "#/wall/frames/sample/overview" }] }} />
);

/* What each Frame presents (domain/presented-picture.tsx draws it so on Home): a photo, or its empty shape. */
const photo = (key: string, w: number, h: number, size: [number, number]) => (
  <FrameTile fluid decorative aspect={size[0] / size[1]} lead={crop(key, w, h, size[0] / size[1])} label="" />
);
const nothing = (size: [number, number], empty: "nothing" | "unknown" = "nothing") => (
  <FrameTile fluid decorative aspect={size[0] / size[1]} lead={null} label="" empty={empty} emptyText="" />
);

/** A wall drawn to scale in the catalogue's width, each Frame with what its Node presents. */
const PICTURED: WallMapFrame[] = [
  { key: "left", x: 0, y: 0, size: [1000, 560], tile: tile("Living room left", "Showing", "ok", "Evenings · until 23:00", photo("left", 3, 2, [1000, 560])) },
  { key: "tall-1", x: 1100, y: 0, size: [560, 1000], tile: tile("By the window", "Resting", "ok", "Night off until 07:00", nothing([560, 1000])) },
  { key: "tall-2", x: 1760, y: 0, size: [560, 1000], tile: tile("By the door", "Showing", "ok", "Evenings · until 23:00", photo("door", 2, 3, [560, 1000])) },
  { key: "small", x: 0, y: 700, size: [700, 400], tile: tile("Under the shelf", "Can't tell", "unknown", null, nothing([700, 400], "unknown")) },
];

/** A living room wall: a large landscape Frame, two portrait ones beside it, one small one under them. */
const LIVING: WallMapFrame[] = [
  { key: "left", x: 0, y: 0, size: [1100, 620], tile: tile("Living room left") },
  { key: "tall-1", x: 1200, y: 0, size: [520, 900], tile: tile("By the window", "Resting", "ok", "Night off until 07:00") },
  { key: "tall-2", x: 1800, y: 0, size: [520, 900], tile: tile("By the door", "Not showing", "alarm", null) },
  { key: "small", x: 0, y: 700, size: [700, 400], tile: tile("Under the shelf", "Getting ready", "notice", "Preparing photos, 3 of 12") },
];

const meta = {
  title: "Patterns/WallMap",
  component: WallMap,
  args: {
    name: "Living room wall",
    room: "Living room",
    frames: LIVING,
    below: <NowNextStrip now="Evenings · until 23:00" next="Mornings · 07:00" />,
  },
} satisfies Meta<typeof WallMap>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One wall, its Frames to scale, with now and next under it. */
export const OneWall: Story = {};
/** Two walls, one under the other, each with its own strip. */
export const TwoWalls: Story = {
  render: (args) => (
    <div className="flex flex-col gap-6">
      <WallMap name={args.name} room={args.room} frames={args.frames} below={args.below} />
      <WallMap name="Hall" room="Upstairs" below={<NowNextStrip now="Default Scene: family" next={null} />}
        frames={[
          { key: "a", x: 0, y: 0, size: [600, 400], tile: tile("Hall left", "Showing", "ok", "Default Scene: family") },
          { key: "b", x: 700, y: 0, size: [600, 400], tile: tile("Hall right", "Can't tell", "unknown", null) },
        ]} />
    </div>
  ),
};
/** A wall with no Frame yet: its name, and nothing under it. */
export const Empty: Story = { args: { frames: [], below: undefined } };
/** A Frame whose size is not known: the wall is not drawn to scale, and says so. */
export const NotToScale: Story = {
  args: { frames: [...LIVING.slice(0, 2), { key: "new", x: 0, y: 0, size: null, tile: tile("New Frame", "Needs a Node", "todo", "Choose which Node and HDMI port feeds this Frame") }] },
};
/** The first read is on its way: skeleton tiles in the Frames' places. */
export const Loading: Story = { args: { loading: true } };
/** At phone width: the same tiles two across; nothing scrolls sideways. */
export const Phone: Story = { parameters: { phone: true } };

/** What each Node presents, to scale: each photo fills its Frame's box, its words on a compact strip at its foot. */
export const OneWallPictures: Story = { args: { frames: PICTURED } };
/** Two walls with pictures, each to scale. */
export const TwoWallsPictures: Story = {
  render: (args) => (
    <div className="flex flex-col gap-6">
      <WallMap name={args.name} room={args.room} frames={PICTURED} below={args.below} />
      <WallMap name="Hall" room="Upstairs" below={<NowNextStrip now="Default Scene: family" next={null} />}
        frames={[
          { key: "a", x: 0, y: 0, size: [600, 400], tile: tile("Hall left", "Showing", "ok", "Default Scene: family", photo("hall-a", 16, 9, [600, 400])) },
          { key: "b", x: 700, y: 0, size: [600, 400], tile: tile("Hall right", "Can't tell", "unknown", null, nothing([600, 400], "unknown")) },
        ]} />
    </div>
  ),
};
/** At phone width, with pictures: two across, each picture above its words at its Frame's shape. */
export const PhonePictures: Story = { args: { frames: PICTURED }, parameters: { phone: true } };
/** Not drawn to scale, with pictures: each above its words. */
export const NotToScalePictures: Story = {
  args: { frames: [...PICTURED.slice(0, 2), { key: "new", x: 0, y: 0, size: null, tile: tile("New Frame", "Needs a Node", "todo", "Choose which Node and HDMI port feeds this Frame") }] },
};
