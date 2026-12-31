import type { Meta, StoryObj } from "@storybook/react-vite";

import type { ChannelView, NotificationsView, ProblemView } from "../../generated/contract";
import { Notifications } from "./notifications";

const NOON = 1795443600;
const PHONE: ChannelView = { id: "11111111-1111-4111-8111-111111111111", kind: "ntfy", name: "Phone", host: "ntfy.sh", enabled: true,
  last_tried_at: NOON, last_outcome: "sent" };
const DISCORD: ChannelView = { id: "22222222-2222-4222-8222-222222222222", kind: "discord", name: "House channel", host: "discord.com",
  enabled: true, last_tried_at: NOON, last_outcome: "status-404" };
const HOT: ProblemView = { id: "33333333-3333-4333-8333-333333333333", layer: "node", subject: `device-${"0".repeat(64)}`, part: "",
  title: "Node 28d0c1 (Hall) is too hot", text: "It slows down to cool. Give it more air, or fit a fan.",
  began_at: NOON - 3600, ended_at: null, told_at: NOON - 2700, clear: false };
const DARK: ProblemView = { ...HOT, id: "44444444-4444-4444-8444-444444444444", layer: "frame", subject: "stairs", title: "Stairs is not showing a picture",
  text: "Open its page to see why.", began_at: NOON - 240, told_at: null };
const EARLIER: ProblemView = { ...DARK, id: "55555555-5555-4555-8555-555555555555", began_at: NOON - 90000, told_at: NOON - 89000, ended_at: NOON - 80000 };
const VIEW: NotificationsView = {
  settings: { tell_after_minutes: 15, quiet_during_night_off: true, tell_when_over: true },
  channels: [PHONE, DISCORD], problems: [HOT, DARK, EARLIER],
};
const done = () => Promise.resolve(null);

const meta = {
  title: "Domain/Notifications",
  component: Notifications,
  tags: ["full-page"],
  args: { view: VIEW, since: (at) => (at < NOON - 50000 ? "Mon 11:20" : "Tue 14:20"),
    actions: { save: done, add: done, change: done, remove: done, test: done } },
} satisfies Meta<typeof Notifications>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One place that works and one whose address was withdrawn; one problem told, one too new, one over. */
export const InUse: Story = {};
/** A house where nobody chose a place yet, and nothing was wrong. */
export const NobodyToTell: Story = { args: { view: { ...VIEW, channels: [], problems: [] } } };
/** Another choice than the default, a place turned off, and one never tried. */
export const TurnedOff: Story = {
  args: { view: { settings: { tell_after_minutes: 60, quiet_during_night_off: false, tell_when_over: false },
    channels: [{ ...PHONE, enabled: false }, { ...DISCORD, last_tried_at: null, last_outcome: null }], problems: [{ ...HOT, clear: true }] } },
};
/** At phone width. */
export const Phone: Story = { parameters: { phone: true } };
