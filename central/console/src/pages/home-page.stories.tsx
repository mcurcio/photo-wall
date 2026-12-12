import type { Meta, StoryObj } from "@storybook/react-vite";

import {
  ALL_GOOD, CAUSE_NOT_KNOWN, EMPTY, EVERYDAY, HELD, HOUSE_TROUBLE, NOT_SHOWING, NOW, RESTARTING, SKIP_REQUESTED, TAKEOVER_AND_PAUSE,
  TWO_FRAMES, WONT_SHOW,
} from "../domain/home.fixtures";
import { HomeBoard, type HomeState } from "../domain/home-board";
import { FAMILY_ROOM, LIGHT_NAMES } from "../domain/room-lights/central-errors.fixtures";
import { SourcesInDoubt } from "../domain/room-lights/sources-in-doubt";
import type { HomeView } from "../generated/contract";
import { setHouseClock } from "../timeWords.js";

const ready = (home: HomeView, staleSince: number | null = null): HomeState => ({ kind: "ready", home, staleSince });

const meta = {
  title: "Pages/Home",
  component: HomeBoard,
  tags: ["full-page"],
  args: {
    state: ready(ALL_GOOD), now: NOW, busy: false, said: null, menuAs: "popup", onHold: () => {}, onResume: () => {},
    onAction: () => {}, onEnd: () => {}, onWallAction: () => {}, onRetry: () => {},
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
/** Slice 3: a wall whose Frames can move, with Skip and Previous at its head and each tile's
 * everyday actions behind More. */
export const Everyday: Story = { args: { state: ready(EVERYDAY) } };
/** A wall's Skip just pressed: two tiles say requested until each shows the new photo; one is
 * late, and a card says so with Retry. */
export const SkipRequested: Story = { args: { state: ready(SKIP_REQUESTED) } };
/** Show now on two Frames until 22:00 with **Back to normal**, and a pause with **Carry on**: the
 * paused Frame reads Showing, "Paused until 22:04". */
export const TakeoverAndPause: Story = { args: { state: ready(TAKEOVER_AND_PAUSE) } };
/** At phone width, slice 3: the wall's buttons wrap, each tile's menu is a sheet. */
export const EverydayPhone: Story = {
  args: { state: ready(EVERYDAY), menuAs: "sheet", showNowIn: "tab" },
  parameters: { phone: true },
};
/** At phone width: the rows' links at the right, tiles two across, each menu a sheet; Show now is in the bottom tabs. */
export const Phone: Story = {
  args: { state: ready(NOT_SHOWING), menuAs: "sheet", showNowIn: "tab" },
  parameters: { phone: true },
};
