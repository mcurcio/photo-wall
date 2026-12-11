import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NodeLayersView, PlayerLayerView } from "../generated/contract";
import { PiPlayer } from "./pi-player";

/** Domain/PiPlayer: a Node's Player on the Pi page, in the words its own layer states. */
const AT = 1_791_900_000;
const BOOT = "11111111-2222-3333-4444-555555555555";

const said = (player: Partial<PlayerLayerView> = {}): NodeLayersView => ({
  node: { reach: "online", version: "v2.1.0", boot: BOOT, kind: "Raspberry Pi 5", start: { step: "done", failed: null }, wrong: [],
    since: AT, last_heard: null },
  player: { state: "running", why_stopped: null, notes: [], version: "2.1.0", since: AT, ...player },
  ports: [],
});
const unsaid: PlayerLayerView = { state: "cant_tell", why_stopped: null, notes: [], version: null, since: null };

const meta = {
  title: "Domain/PiPlayer",
  component: PiPlayer,
  args: { layers: said(), busy: false, onRestart: () => undefined },
} satisfies Meta<typeof PiPlayer>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Running: Story = {};
/** It runs, and something is wrong with it. */
export const WithNotes: Story = { args: { layers: said({ notes: ["low_on_open_files", "no_graphics_processor"] }) } };
export const NotResponding: Story = { args: { layers: said({ state: "not_responding" }) } };
/** Stopped, and why: Restart Player starts it. */
export const Stopped: Story = { args: { layers: said({ state: "stopped", why_stopped: "ended" }) } };
export const StoppedCouldNotStart: Story = { args: { layers: said({ state: "stopped", why_stopped: "could_not_start" }) } };
export const StoppedNotPrepared: Story = { args: { layers: said({ state: "stopped", why_stopped: "not_prepared" }) } };
/** Central does not reach the Node: nothing it last said is shown, and nothing can be asked. */
export const Offline: Story = { args: { layers: {
  node: { reach: "offline", version: null, boot: null, kind: null, start: null, wrong: "cant_tell", since: null, last_heard: AT },
  player: unsaid, ports: [] } } };
/** A Node on an older release: reached, and it says nothing about its Player. */
export const OlderRelease: Story = { args: { layers: {
  node: { reach: "online", version: null, boot: null, kind: null, start: null, wrong: "cant_tell", since: null, last_heard: null },
  player: unsaid, ports: [] } } };
/** A Node whose start failed before anything could speak for its Player. */
export const NodeNotStarted: Story = { args: { layers: { player: unsaid, ports: [], node: { ...said().node, wrong: ["start_failed"],
  start: { step: "handoff", failed: { reason: "node_measured_base_abi_mismatch", needed_bytes: null, room_bytes: null } } } } } };
/** At phone width. */
export const Phone: Story = { args: { layers: said({ notes: ["cannot_draw"] }) }, parameters: { phone: true } };
