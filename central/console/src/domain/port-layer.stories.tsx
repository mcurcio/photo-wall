import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NeedsYou, NoPictureView } from "../generated/contract";
import { AT, displayLayer, emptyPort, KITCHEN, nodeLayer, portLayer, SILENT_NODE } from "./hardware.fixtures";
import { identifyRequested } from "./hdmi-port";
import { PortLayer } from "./port-layer";

/** Domain/PortLayer: one HDMI port and the Display on it, each in its own words. */
const OUT: NeedsYou = { layer: "port", output_id: "HDMI-A-1", word: "disconnected", severity: "alarm" };
const GONE = displayLayer({ state: "cant_tell", since: null, last_answered: null, last_power_change: null, identity: null });
const IDENTIFY = { reason: null, busy: false, said: null, onIdentify: () => undefined };
const without = (why: Omit<NoPictureView, "overdue">) => ({ port: portLayer({ no_picture: { ...why, overdue: true } }) });

const meta = {
  title: "Domain/PortLayer",
  component: PortLayer,
  args: { port: portLayer(), node: nodeLayer(), feeds: KITCHEN, needs: [], now: AT },
} satisfies Meta<typeof PortLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

/** It feeds a Frame and something is drawn: the Frame is a link, never its state. */
export const Connected: Story = {};
export const Disconnected: Story = {
  args: { port: portLayer({ state: "disconnected", picture_size: null, display: GONE }), needs: [OUT] } };
/** Nothing in it and no Frame placed: grey, no Display, and the way to connect it; Identify waits. */
export const DisconnectedSpare: Story = {
  args: { port: emptyPort(), feeds: null, identify: { ...IDENTIFY, reason: "Connect a display" } } };
/** A display meant to be off that is known to leave the port when it is. */
export const DropsWhenOff: Story = { args: { port: portLayer({ state: "disconnected", picture_size: null, meant_off: true,
  display: { ...GONE, drops_signal_when_off: true } }) } };
export const OffOnPurpose: Story = { args: { port: portLayer({ meant_off: true, display: displayLayer({ state: "off" }),
  no_picture: { layer: "port", reason: "off_on_purpose", overdue: false } }) } };
export const NoPlayerReached: Story = { args: without({ layer: "port", reason: "no_player" }) };
/** The Player gives the Frame's reason, and Central is the one to look at. */
export const PlayerSaysWhy: Story = { args: without({ layer: "frame", reason: "no_plan" }) };
export const PhotoNotArrived: Story = { args: without({ layer: "frame", reason: "photo_not_arrived" }) };
export const SeePlayer: Story = { args: without({ layer: "player", reason: "not_responding" }) };
export const NobodySaysWhy: Story = { args: without({ layer: "port", reason: null }) };
/** A free port with a display on it: Identify. */
export const Free: Story = { args: { feeds: null, identify: IDENTIFY } };
/** An Identify answered for this port: the request's sentence is the whole feedback. */
export const Identifying: Story = { args: { feeds: null,
  identify: { ...IDENTIFY, said: { outputId: "HDMI-A-1", tone: "status", text: identifyRequested("HDMI-A-1") } } } };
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
