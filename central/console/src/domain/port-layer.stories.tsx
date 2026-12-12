import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NeedsYou, NoPictureView } from "../generated/contract";
import { AT, displayLayer, emptyPort, KITCHEN, nodeLayer, portLayer, SILENT_NODE } from "./hardware.fixtures";
import { PortLayer } from "./port-layer";
import { readinessFailure } from "./readiness-words";

/** Domain/PortLayer: one HDMI port and the Display on it, each in its own words. */
const OUT: NeedsYou = { layer: "port", output_id: "HDMI-A-1", word: "disconnected", severity: "alarm" };
const GONE = displayLayer({ state: "cant_tell", since: null, last_answered: null, last_power_change: null, identity: null });
const SINCE = new Date((AT - 15 * 60) * 1000).toISOString();
const YESTERDAY = new Date((AT - 24 * 3600) * 1000).toISOString();
const without = (why: Omit<NoPictureView, "overdue">) => ({ port: portLayer({ no_picture: { ...why, overdue: true } }) });

const meta = {
  title: "Domain/PortLayer",
  component: PortLayer,
  args: { port: portLayer(), node: nodeLayer(), feeds: KITCHEN, needs: [], now: AT, playerHref: "#/hardware/d/player" },
} satisfies Meta<typeof PortLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

/** It feeds a Frame and something is drawn: the Frame is a link, never its state. */
export const Connected: Story = {};
export const Disconnected: Story = {
  args: { port: portLayer({ state: "disconnected", picture_size: null, display: GONE }), needs: [OUT] } };
/** Nothing in it and no Frame placed: grey, no Display, and the way to connect it. */
export const DisconnectedSpare: Story = {
  args: { port: emptyPort(), feeds: null } };
/** A display meant to be off that is known to leave the port when it is. */
export const DropsWhenOff: Story = { args: { port: portLayer({ state: "disconnected", picture_size: null, meant_off: true,
  display: { ...GONE, drops_signal_when_off: true } }) } };
export const OffOnPurpose: Story = { args: { port: portLayer({ meant_off: true, display: displayLayer({ state: "off" }),
  no_picture: { layer: "port", reason: "off_on_purpose", overdue: false } }) } };
/** Dark since a time the Node gives: whose clock it is, and what to do if it stays. */
export const PlayerNotReached: Story = { args: without({ layer: "port", reason: "no_player", since: SINCE }) };
/** The Player gives the Frame's reason, and Central is the one to look at. */
export const PlayerSaysWhy: Story = { args: without({ layer: "frame", reason: "no_plan" }) };
export const PhotoNotArrived: Story = { args: without({ layer: "frame", reason: "photo_not_arrived", since: SINCE }) };
export const PhotoNotDrawn: Story = { args: without({ layer: "frame", reason: "photo_cannot_be_drawn", since: YESTERDAY }) };
export const NoTime: Story = { args: without({ layer: "frame", reason: "no_time" }) };
/** What its Player last could not do with a photo, under Details. */
export const PhotoNotReady: Story = { args: { ...without({ layer: "frame", reason: "photo_cannot_be_drawn", since: SINCE }),
  notReady: readinessFailure({ readAt: AT, readinessDiagnostics: [
    { frame_id: KITCHEN.id, output_id: "HDMI-A-1", failure_code: "decode", received_at: AT - 120 }] }, KITCHEN.id, "HDMI-A-1") } };
export const SeePlayer: Story = { args: without({ layer: "player", reason: "not_responding" }) };
export const NobodySaysWhy: Story = { args: without({ layer: "port", reason: null }) };
/** A free port with a display on it. */
export const Free: Story = { args: { feeds: null } };
/** The Node says why nothing is known of it. */
export const SeeNode: Story = { args: { node: nodeLayer({ ...SILENT_NODE, reach: "offline" }),
  port: portLayer({ state: "cant_tell", since: null, picture_size: null, display: GONE }) } };
/** A part of the Node has stopped: its own section names it. */
export const SeeNodePartStopped: Story = { args: { node: nodeLayer({ wrong: ["part_stopped"] }),
  port: portLayer({ state: "cant_tell", picture_size: null, display: GONE }) } };
/** The Node is well and has not spoken of this port yet. */
export const NotStatedYet: Story = {
  args: { port: portLayer({ state: "cant_tell", since: null, picture_size: null, display: GONE }) } };
/** The Node is well and cannot say what is on it now. */
export const NodeCannotSay: Story = {
  args: { port: portLayer({ state: "cant_tell", picture_size: null, display: GONE }) } };
export const Phone: Story = { args: { port: portLayer({ state: "disconnected", picture_size: null, display: GONE }), needs: [OUT] },
  parameters: { phone: true } };
