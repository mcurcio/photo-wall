import type { Meta, StoryObj } from "@storybook/react-vite";

import {
  ALL_GOOD, CAUSE_NOT_KNOWN, EMPTY, fixtureThumbnail, HELD, HOUSE_TROUBLE, NOT_SHOWING, NOW, presentingOn, RESTARTING,
  TWO_FRAMES, WONT_SHOW,
} from "../domain/home.fixtures";
import { EVERY_BANNER, EVERYDAY, PAUSED, PAUSED_UNDER_NIGHT_OFF, SHOW_NOW_RUNNING } from "../domain/everyday.fixtures";
import type { FrameAsk } from "../domain/frame-asks";
import { type Everyday, HomeBoard, type HomeState } from "../domain/home-board";
import { FAMILY_ROOM, LIGHT_NAMES } from "../domain/room-lights/central-errors.fixtures";
import { SourcesInDoubt } from "../domain/room-lights/sources-in-doubt";
import type { HomeView } from "../generated/contract";
import { setHouseClock } from "../timeWords.js";

const ready = (home: HomeView, staleSince: number | null = null): HomeState => ({ kind: "ready", home, staleSince });

/** Every banner's way back, answered at once. */
const WAYS = { "power-hold": async () => ({ ok: true as const }), pause: async () => ({ ok: true as const }),
  takeover: async () => ({ ok: true as const }) };

/** The everyday actions, with `asks` the requests in progress by Frame. */
const everyday = (asks: Readonly<Record<string, FrameAsk>> = {}): Everyday => ({
  askOn: (frameId) => asks[frameId], onAsk: () => {}, pauseSeconds: 3600,
});

const meta = {
  title: "Pages/Home",
  component: HomeBoard,
  tags: ["full-page"],
  // What each Frame presents is drawn from the catalogue's local pictures, never Central's or Immich's.
  args: {
    state: ready(ALL_GOOD), now: NOW, busy: false, said: null, menuAs: "popup", onHold: () => {}, ways: WAYS,
    thumbnail: fixtureThumbnail,
  },
  // Every time on Home is Central's, said on the house clock.
  beforeEach: () => {
    setHouseClock({ zone: "Europe/London", clock: "24h" });
    return () => setHouseClock({ zone: null, clock: "24h" });
  },
} satisfies Meta<typeof HomeBoard>;

export default meta;
type Story = StoryObj<typeof meta>;

/** A Node runs hot and its photos play: All good, no card and no row. Hardware says it. */
export const HotNode: Story = {};
/** Each word once and a Frame in setup: a row for each that needs a look, with Find the cause. */
export const NotShowing: Story = { args: { state: ready(NOT_SHOWING) } };
/** One Node darkens two Frames: two rows that lead to the same place. */
export const TwoFramesOneNode: Story = { args: { state: ready(TWO_FRAMES) } };
/** Nobody says why: plain words in the link's place. */
export const CauseNotKnown: Story = { args: { state: ready(CAUSE_NOT_KNOWN) } };
/** Central can't reach any Node: one card for the house, and no row for the Frames it explains. */
export const HouseTrouble: Story = { args: { state: ready(HOUSE_TROUBLE) } };
/** A room light Central is in doubt of: its card, with the Frames that use it. */
export const RoomLightInDoubt: Story = {
  args: {
    more: <SourcesInDoubt read={{ view: { in_doubt: [FAMILY_ROOM] }, failed: false }} names={LIGHT_NAMES} since={() => "18:05"}
      frameLink={(frameId) => <a href={`#/wall/frames/${frameId}/overview`}>{`Frame ${frameId}`}</a>} lightsHref="#/lights" />,
  },
};
/** A Node restarts: Getting ready on its tiles, and no row. */
export const Restarting: Story = { args: { state: ready(RESTARTING) } };
/** The first read is on its way: skeletons in the page's shape. */
export const Loading: Story = { args: { state: { kind: "loading" } } };
/** No Frame yet: the first step. */
export const Empty: Story = { args: { state: ready(EMPTY) } };
/** Central did not answer and nothing was ever read: one house card, no guess. */
export const NoAnswer: Story = { args: { state: { kind: "error" } } };
/** Central stopped answering: the rows and their links as last read, the tiles sunk, since when. */
export const Stale: Story = { args: { state: ready(NOT_SHOWING, NOW - 360) } };
/** All off in force on the hall: its banner with Resume schedule, its Frames resting. */
export const Held: Story = { args: { state: ready(HELD), said: "Holding every display off." } };
/** A failure during Night off: Needs a look, and when it won't show (finding F1). */
export const WontShow: Story = { args: { state: ready(WONT_SHOW) } };
/** At phone width: the rows' links at the right, tiles two across, each menu a sheet; Show now is in the bottom tabs. */
export const Phone: Story = {
  args: { state: ready(EVERY_BANNER), menuAs: "sheet", showNowIn: "tab", everyday: everyday({ door: { action: "skip", state: "requested" } }) },
  parameters: { phone: true },
};
/** "By the window" paused for an hour: still Showing, "Paused until 22:04", its banner with Carry on. */
export const Paused: Story = { args: { state: ready(PAUSED), everyday: everyday() } };
/** A pause on a Frame resting for Night off: Resting (power wins); the banner says so and keeps Carry on. */
export const PausedUnderNightOff: Story = { args: { state: ready(PAUSED_UNDER_NIGHT_OFF), everyday: everyday() } };
/** Show now of "Garden" on two Frames until 22:04: its banner names them, with Back to normal. */
export const ShowNowRunning: Story = { args: { state: ready(SHOW_NOW_RUNNING), everyday: everyday() } };
/** A skip on its way, one presented, and one Central refused: each under its own tile. */
export const SkipRequested: Story = {
  args: {
    state: ready(EVERYDAY),
    everyday: everyday({
      "living-left": { action: "skip", state: "requested" },
      window: { action: "skip", state: "done", at: NOW - 3 },
      door: { action: "skip", state: "refused", refusal: "unreachable" },
    }),
  },
};
/** Never show pressed on a tile: the toast with Undo, above the bottom tabs on a phone. */
export const NeverShowToast: Story = {
  args: {
    state: ready(EVERYDAY), everyday: everyday(),
    toast: { key: "t", message: "By the window: this photo won't show again.", onUndo: () => {}, onExpire: () => {}, seconds: 600 },
  },
};
/** Central stopped answering: each tile's menu holds the three links alone. */
export const StaleNoActions: Story = { args: { state: ready(EVERYDAY, NOW - 360), everyday: everyday() } };
/** Skip pressed on "By the window": its old photo stays, with "Sent, waiting for the Frame", until its Node presents the next. */
export const SkipWaiting: Story = {
  args: { state: ready(EVERYDAY), everyday: everyday({ window: { action: "skip", state: "requested" } }) },
};
/** Its Node presented the next photo: the new picture and "Presented · 21:09:57" in the same read. */
export const SkipPresented: Story = {
  args: { state: ready(presentingOn(EVERYDAY, "window", "asset-next")), everyday: everyday({ window: { action: "skip", state: "done", at: NOW - 3 } }) },
};
/** At phone width, with what each Frame presents: two across, each picture above its words. */
export const PhonePictures: Story = {
  args: { state: ready(EVERYDAY), menuAs: "sheet", showNowIn: "tab", everyday: everyday() },
  parameters: { phone: true },
};
