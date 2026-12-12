import type { Meta, StoryObj } from "@storybook/react-vite";

import { SECURED, WINDOW } from "../domain/everyday.fixtures";
import { fixtureThumbnail, NOW, presenting } from "../domain/home.fixtures";
import { frameActions } from "../domain/frame-actions";
import type { FrameAsk } from "../domain/frame-asks";
import type { FrameHeaderView } from "../domain/frame-status";
import { AckBadge } from "../patterns/ack-badge";
import { FramePageHeader } from "./frame-page-header";
import { setHouseClock } from "../timeWords.js";

const status = (severity: "ok" | "alarm" | "unknown" | "todo", label: string, since: string | null,
  cause: FrameHeaderView["cause"] = null): FrameHeaderView => ({ chip: { severity, label }, since, cause });

const meta = {
  title: "Pages/FramePageHeader",
  component: FramePageHeader,
  args: {
    name: "Living room left", status: status("ok", "Showing", "since 17:00"), wall: null,
    fedBy: { name: "Node 3f2a9c, HDMI 1", href: "#/hardware/device-a/HDMI-A-1" },
    back: { text: "Wall", href: "#/wall" }, onRename: async () => ({ ok: true as const }),
  },
  // "Presented since" is Central's time, said on the house clock.
  beforeEach: () => {
    setHouseClock({ zone: "Europe/London", clock: "24h" });
    return () => setHouseClock({ zone: null, clock: "24h" });
  },
} satisfies Meta<typeof FramePageHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

const NOT_SHOWING = status("alarm", "Not showing", "since 21:04", { at: { kind: "node", device_id: "device-a", part: "player" } });

/** Showing, on the house's one wall. */
export const Showing: Story = {};
/** In Night off: Central's status says Resting, so the chip says Resting. */
export const Resting: Story = { args: { status: status("ok", "Resting", "since 21:00"), wall: "Upstairs" } };
/** Not showing: since when, and Find the cause. */
export const NotShowing: Story = { args: { status: NOT_SHOWING, wall: "Upstairs" } };
/** Central stopped answering: Can't tell since the last read, and no link. */
export const CantTell: Story = { args: { status: status("unknown", "Can't tell", "since 21:10") } };
/** No layer says why: plain words in the link's place. */
export const CauseNotKnown: Story = { args: { status: status("alarm", "Not showing", "since 21:04", { at: null }) } };
/** In setup: the step, with no time and nothing that feeds it. */
export const NeedsANode: Story = { args: { status: status("todo", "Needs a Node", null), fedBy: null } };
/** At phone width, Not showing: the link is a line of its own. */
export const Phone: Story = { args: { status: NOT_SHOWING }, parameters: { phone: true } };

const actionsOf = (place: typeof WINDOW, ask?: FrameAsk) => ({
  frameId: place.frame_id, onAsk: () => {}, entries: frameActions(place, ask, { stale: false, pauseSeconds: 3600 }),
});

/** Skip this photo and Pause for 1 hour as buttons; Previous, Never show and Show now here… in More. */
export const Actions: Story = { args: { name: WINDOW.name, actions: actionsOf(WINDOW) } };
/** A skip on its way under the actions; the button waits. */
export const ActionsRequested: Story = {
  args: { name: WINDOW.name, actions: actionsOf(WINDOW, { action: "skip", state: "requested" }), ask: <AckBadge state="requested" /> },
};
/** Paused: Carry on in Pause's place, and until when in its line. */
export const Paused: Story = {
  args: {
    name: WINDOW.name, paused: "Paused until 22:04",
    actions: actionsOf({ ...WINDOW, can: ["carry-on", "never-show"] }),
  },
};
/** A photo placed by hand for its Scene: no Skip, no Previous, absent and never greyed. */
export const ActionsAbsent: Story = { args: { actions: actionsOf(SECURED.walls[0].frames[0]) } };
/** At phone width, with the actions: the two buttons stack full width. */
export const ActionsPhone: Story = { args: { name: WINDOW.name, actions: actionsOf(WINDOW) }, parameters: { phone: true } };

/** What the Frame presents now (#106): its picture beside the name, and since when. */
const PRESENTED = { status: WINDOW.status, presenting: presenting("window", "asset-window", [520, 900], NOW - 360), now: NOW,
  thumbnail: fixtureThumbnail };

/** Showing, with what it presents beside its name: "Presented since 21:04". */
export const WithPicture: Story = { args: { name: WINDOW.name, actions: actionsOf(WINDOW), presented: PRESENTED } };
/** At phone width: the picture under the status line, the actions under it. */
export const WithPicturePhone: Story = { ...WithPicture, parameters: { phone: true } };
/** Resting: "Nothing presented" in the Frame's shape. */
export const NothingPresented: Story = {
  args: {
    status: status("ok", "Resting", "since 21:00"),
    presented: { ...PRESENTED, presenting: null,
      status: { ...WINDOW.status, word: "resting", because: { row: "resting", power: "night-off", until: NOW + 36000 } } },
  },
};
