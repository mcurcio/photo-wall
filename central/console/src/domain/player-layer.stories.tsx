import type { Meta, StoryObj } from "@storybook/react-vite";

import type { PlayerLayerView, PlayerNeed } from "../generated/contract";
import { AT, layers, SILENT_NODE, SILENT_PLAYER } from "./hardware.fixtures";
import { PlayerLayer } from "./player-layer";

/** Domain/PlayerLayer: a Node's Player on its page, in the words its own layer states. */
const need = (word: PlayerNeed["word"], severity: PlayerNeed["severity"] = "alarm"): PlayerNeed => ({ layer: "player", word, severity });
const stated = (player: Partial<PlayerLayerView>, ...needs: PlayerNeed[]) => ({ layers: layers({ player }), needs });

const meta = {
  title: "Domain/PlayerLayer",
  component: PlayerLayer,
  args: {
    ...stated({}), nodeHref: "#/hardware/device-a/node", now: AT, readAt: AT, onRestart: () => undefined, drawn: { device_id: "device-a", state: "drawn", reported_at: AT },
    enrolled: { id: "player-a", authority_epoch: 3, last_seen: AT - 86_400, last_report_at: AT - 4 },
  },
} satisfies Meta<typeof PlayerLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Running: Story = {};
export const StartingUp: Story = { args: stated({ state: "starting_up" }) };
export const NotResponding: Story = { args: stated({ state: "not_responding" }, need("not_responding")) };
/** Stopped, and why: Restart Player starts it. */
export const Stopped: Story = { args: stated({ state: "stopped", why_stopped: "ended" }, need("stopped")) };
export const StoppedCouldNotStart: Story = { args: stated({ state: "stopped", why_stopped: "could_not_start" }, need("stopped")) };
/** Nothing to start: the Node says why, and refuses a restart. */
export const StoppedNotPrepared: Story = { args: stated({ state: "stopped", why_stopped: "not_prepared" }, need("stopped")) };
/** Stopped while a reboot is under way: grey, because nobody is needed. */
export const StoppedNotCounted: Story = { args: stated({ state: "stopped", why_stopped: "ended" }) };
/** It runs, and something is wrong with it. */
export const LowOnOpenFiles: Story = { args: stated({ notes: ["low_on_open_files"] }, need("low_on_open_files", "notice")) };
export const OutOfOpenFiles: Story = { args: stated({ notes: ["out_of_open_files"] }, need("out_of_open_files")) };
export const NoGraphicsProcessor: Story = { args: stated({ notes: ["no_graphics_processor"] }, need("no_graphics_processor", "notice")) };
export const CannotDraw: Story = { args: stated({ notes: ["cannot_draw"] }, need("cannot_draw")) };
/** It draws with an older copy of the house's lights: a line, not a state. */
export const LightsBehind: Story = { args: { drawn: { device_id: "device-a", state: "behind", reported_at: AT } } };
/** The Node is not reached, or on an older release: it says why. */
export const SeeNode: Story = { args: { needs: [], layers: { node: layers({ node: SILENT_NODE }).node, player: SILENT_PLAYER, ports: [] } } };
/** The Node is well, and what starts the Player cannot say what it does now. */
export const StarterStopped: Story = { args: stated({ ...SILENT_PLAYER, version: "0.52.0" }) };
/** At phone width. */
export const Phone: Story = { args: stated({ notes: ["cannot_draw"] }, need("cannot_draw")), parameters: { phone: true } };
