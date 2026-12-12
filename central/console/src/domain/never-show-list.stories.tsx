import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NeverShowEntry } from "../generated/contract";
import { UndoToast } from "../patterns/undo-toast";
import { setHouseClock } from "../timeWords.js";
import { NOW } from "./home.fixtures";
import { NeverShowList } from "./never-show-list";

function photo(width: number, height: number): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">`
    + `<rect width="${width}" height="${height}" fill="rgb(90,110,130)"/>`
    + `<circle cx="${width / 2}" cy="${height / 2}" r="${Math.min(width, height) / 3}" fill="rgb(200,190,160)"/></svg>`;
  return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

const ENTRIES: NeverShowEntry[] = [
  { entry_id: "e1", asset_id: "portrait", kind: "image", taken_at: Date.UTC(2025, 2, 3) / 1000, listed_at: NOW - 600, by: "person:op_abcdefghijklmnop", by_name: "Matt" },
  { entry_id: "e2", asset_id: "landscape", kind: "video", taken_at: Date.UTC(2024, 7, 12) / 1000, listed_at: NOW - 86400, by: "console" },
  { entry_id: "e3", asset_id: null, kind: null, taken_at: null, listed_at: NOW - 3 * 86400, by: "person:op_qrstuvwxyz234567" },
];

const meta = {
  title: "Domain/NeverShowList",
  component: NeverShowList,
  // Each photo's thumbnail is Central's; here, a drawn one of its shape.
  args: { read: { kind: "ready", entries: ENTRIES, staleSince: null }, now: NOW, onShowAgain: () => {},
    thumbnail: (assetId: string) => (assetId === "portrait" ? photo(90, 160) : photo(160, 90)) },
  beforeEach: () => {
    setHouseClock({ zone: "Europe/London", clock: "24h" });
    return () => setHouseClock({ zone: null, clock: "24h" });
  },
} satisfies Meta<typeof NeverShowList>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Newest first: each photo whole, who added it and when, Show again; a deleted photo says so. */
export const Ready: Story = {};
/** Nothing on the list: what it is for, and where a photo is added. */
export const Empty: Story = { args: { read: { kind: "ready", entries: [], staleSince: null } } };
/** The first read on its way: three cards' shapes. */
export const Loading: Story = { args: { read: { kind: "loading" } } };
/** Central did not answer: one card, no guess. */
export const Error: Story = { args: { read: { kind: "error" } } };
/** Show again pressed: the card left, with Undo. */
export const ShowAgainToast: Story = {
  args: { read: { kind: "ready", entries: ENTRIES.slice(1), staleSince: null } },
  render: (args) => (
    <>
      <NeverShowList read={args.read} now={args.now} onShowAgain={args.onShowAgain} thumbnail={args.thumbnail} />
      <UndoToast message="Photo from 3 Mar 2025 can show again." onUndo={() => {}} onExpire={() => {}} seconds={3600} />
    </>
  ),
};
/** At phone width: one column, each Show again full width. */
export const Phone: Story = { parameters: { phone: true } };
