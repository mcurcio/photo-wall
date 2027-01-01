import type { Meta, StoryObj } from "@storybook/react-vite";

import { fixtureThumbnail, NOW, presenting } from "./home.fixtures";
import { PresentedPicture } from "./presented-picture";
import { setHouseClock } from "../timeWords.js";

const SHOWING = { frame_id: "hall", word: "showing" as const, setup: null, since: NOW - 7200, because: { row: "showing" as const } };
const HALL: [number, number] = [520, 900];
const LIVING = presenting("living-left", "asset-living-left", [1100, 620], NOW - 360);

const meta = {
  title: "Domain/PresentedPicture",
  component: PresentedPicture,
  args: {
    name: "Hall", status: SHOWING, presenting: presenting("hall", "asset-window", HALL, NOW - 360), place: "header", now: NOW,
    thumbnail: fixtureThumbnail,
  },
  // "Presented since" is Central's time, said on the house clock.
  beforeEach: () => {
    setHouseClock({ zone: "Europe/London", clock: "24h" });
    return () => setHouseClock({ zone: null, clock: "24h" });
  },
} satisfies Meta<typeof PresentedPicture>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The Frame page's header: the photo its Node presents, cut as the Frame cuts it, and since when. */
export const Header: Story = {};
/** Resting: known to present nothing, the solid shape says so. */
export const HeaderNothing: Story = {
  args: { status: { ...SHOWING, word: "resting", because: { row: "resting", power: "night-off", until: NOW + 36000 } }, presenting: null },
};
/** Its Node not reached: the dashed shape, no photo. */
export const HeaderCantTell: Story = {
  args: { status: { ...SHOWING, word: "cant-tell", because: { row: "pi-not-heard" } }, presenting: null },
};
/** A photo of the Node's own queue (decision 0067): Central has no picture of it. */
export const HeaderOwnPhoto: Story = { args: { presenting: { ...presenting("hall", "asset-own", HALL, NOW - 360), own: true } } };
/** Central could not give the photo's picture: "Photo not available", and since when it is presented. */
export const HeaderNotAvailable: Story = { args: { presenting: presenting("hall", "asset-gone", HALL, NOW - 360) } };
/** On a tile: fills its box's width, at the Frame's shape, decorative. */
export const Tile: Story = { args: { place: "tile", presenting: LIVING }, parameters: { phone: true } };
/** On a tile while Home's read is not current: the last photo faded. */
export const TileStale: Story = { args: { place: "tile", presenting: LIVING, stale: true }, parameters: { phone: true } };
