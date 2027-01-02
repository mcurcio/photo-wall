import type { Meta, StoryObj } from "@storybook/react-vite";

import type { FrameQueueRead, QueueItem } from "../generated/contract";
import { FrameQueue } from "./frame-queue";

const PICTURE = (shade: number, width = 300, height = 200) => `data:image/svg+xml,${encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}"><rect width="${width}" height="${height}" fill="rgb(${shade},${shade + 20},${shade + 30})"/>`
  + `<circle cx="${width / 2}" cy="${height / 2}" r="60" fill="rgb(${shade + 80},${shade + 90},${shade + 90})"/></svg>`)}`;

const DAY = 86400;
const TAKEN = 1_741_000_000;
const item = (number: number, more: Partial<QueueItem> = {}): QueueItem => ({
  id: `i${number}`, photo: { asset_id: `asset-${number}`, taken_at: TAKEN + number * DAY, width: 3000, height: 2000 },
  stays: null, crop: null, added: null, added_by: null, ready: "yes", why: null, plays: null, ...more,
});
const EVERYDAY: FrameQueueRead = {
  id: "everyday.kitchen", kind: "everyday", on_top: true, on_screen: true, version: 7, seconds: 60, tops_up_below: 8,
  picks: "fine", until: null, up: item(1),
  items: [item(2, { added: "person", added_by: "Anna", stays: 300 }), item(3), item(4, { ready: "working" }),
    item(5, { photo: null }), item(6, { added: "program", ready: "cannot", why: "gone" })],
};
/** One plays, one is ready, one is being converted and one never will be. */
const VIDEOS: FrameQueueRead = {
  ...EVERYDAY, up: item(1, { plays: 42.4 }),
  items: [item(2, { plays: 12 }), item(3), item(4, { ready: "working", plays: 95 }),
    item(5, { added: "person", added_by: "Anna", ready: "cannot", why: "needs-a-media-service" })],
};
const done = () => Promise.resolve(null);
const SOURCES = [{ ref: "Family:3", name: "Family", library: "main" }, { ref: "Holidays:1", name: "Holidays", library: "main" }];

const meta = {
  title: "Domain/FrameQueue",
  component: FrameQueue,
  args: {
    frameName: "Kitchen", view: { frame_id: "kitchen", state: "answered", queues: [EVERYDAY] }, failed: null, now: TAKEN,
    sources: SOURCES, asks: { skip: done, backToNormal: done, edit: done, show: done },
    usePhotos: () => ({ photos: [], failed: false, busy: false }),
    thumbnail: (assetId) => PICTURE(40 + Number(assetId.slice(6)) * 12),
  },
} satisfies Meta<typeof FrameQueue>;

export default meta;
type Story = StoryObj<typeof meta>;

/** What is up, and what comes next: picked by the Node, added by a person, getting ready, one that can't be shown. */
export const Default: Story = {};
export const Videos: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [VIDEOS] } } };
/** Another Photo source shown for a while, with its way back. */
export const ShowNow: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [
  { ...EVERYDAY, on_top: false, on_screen: false },
  { ...EVERYDAY, id: "now.a.kitchen", kind: "show-now", until: TAKEN + 3600, up: item(8), items: [item(9), item(10)] }] } } };
/** One asked for a moment ago: the everyday photos play on until its first photo is ready. */
export const ShowNowGettingReady: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [
  EVERYDAY, { ...EVERYDAY, id: "now.a.kitchen", kind: "show-now", on_top: false, on_screen: false, until: null, up: null, items: [] }] } } };
/** One that never can: nothing of it suits the Frame. */
export const ShowNowSuitsNothing: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [
  EVERYDAY, { ...EVERYDAY, id: "now.a.kitchen", kind: "show-now", on_top: false, on_screen: false, picks: "none-found", until: null, up: null, items: [] }] } } };
/** Central's own Scene plays on the Frame: the queue waits. */
export const Waits: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [{ ...EVERYDAY, on_screen: false }] } } };
/** The photo library is away. */
export const LibraryAway: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [{ ...EVERYDAY, picks: "unreachable" }] } } };
/** One question the Node missed: what it last said stays. */
export const NodeMissed: Story = { args: { failed: "node" } };
/** Nothing is ready yet. */
export const Empty: Story = { args: { view: { frame_id: "kitchen", state: "answered", queues: [{ ...EVERYDAY, on_screen: false, up: null, items: [] }] } } };
/** The Node did not answer. */
export const NotReached: Story = { args: { view: { frame_id: "kitchen", state: "not-reached", queues: [] } } };
export const Loading: Story = { args: { view: null } };
export const CentralAway: Story = { args: { view: null, failed: "central" } };
/** Central stopped answering: what was last read stays. */
export const Stale: Story = { args: { failed: "central" } };
/** On a phone. */
export const Phone: Story = { parameters: { phone: true } };
