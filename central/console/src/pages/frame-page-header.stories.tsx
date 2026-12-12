import type { Meta, StoryObj } from "@storybook/react-vite";

import type { FrameHeaderView } from "../domain/frame-status";
import { FramePageHeader } from "./frame-page-header";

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
/** Slice 3: the Frame's own everyday actions behind More, only those Central offers now. */
export const WithActions: Story = {
  args: {
    menu: {
      label: "More actions for Living room left",
      items: [
        { label: "Skip this Frame", onAction: () => {} },
        { label: "Previous on this Frame", onAction: () => {} },
        { label: "Pause for 1 hour", onAction: () => {} },
        { label: "Never show this photo", onAction: () => {} },
        { label: "Why is this playing?", href: "#/wall/frames/living-left/overview" },
      ],
    },
  },
};
