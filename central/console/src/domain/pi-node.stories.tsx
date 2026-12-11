import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NodeLayersView, NodeLayerView, NodeRebootView, RebootStepName } from "../generated/contract";
import { PiNode } from "./pi-node";

/** Domain/PiNode: the Node itself on the Pi page, in the words its own layer states. */
const AT = 1_791_900_000;
const BOOT = "11111111-2222-3333-4444-555555555555";
const SILENT = { version: null, boot: null, kind: null, start: null, wrong: "cant_tell", since: null } as const;

const says = (node: Partial<NodeLayerView> = {}): NodeLayersView => ({
  node: { reach: "online", version: "v2.1.0", boot: BOOT, kind: "Raspberry Pi 5", start: { step: "done", failed: null }, wrong: [],
    since: AT, last_heard: null, ...node },
  player: { state: "running", why_stopped: null, notes: [], version: "2.1.0", since: AT },
  ports: [],
});

const reboot = (times: Partial<Record<RebootStepName, number>>, extra: Partial<NodeRebootView> = {}): NodeRebootView => ({
  request_id: "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c", by: "person:matt", reason: "console/2026-10-13", version: null,
  state: "in_progress", failure: null,
  steps: (["asked", "accepted", "online_again"] as const).map((step) => ({ step, at: times[step] ?? null })), ...extra,
});
const INSTALL = { by: "central", reason: "install:v2.2.0", version: "v2.2.0" };

const meta = {
  title: "Domain/PiNode",
  component: PiNode,
  args: { layers: says(), reboot: null },
} satisfies Meta<typeof PiNode>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Healthy: Story = {};

// Each fault the Node states.
export const TooHot: Story = { args: { layers: says({ wrong: ["too_hot"] }) } };
export const LowPower: Story = { args: { layers: says({ wrong: ["low_power"] }) } };
export const StorageLow: Story = { args: { layers: says({ wrong: ["storage_low"] }) } };
export const ClockNotSet: Story = { args: { layers: says({ wrong: ["clock_not_set"] }) } };
export const PartStopped: Story = { args: { layers: says({ wrong: ["part_stopped"] }) } };
/** Its start failed for want of room, a Player's image short of it: the numbers, told apart. */
export const StartFailed: Story = { args: { layers: says({ wrong: ["start_failed"],
  start: { step: "prepare_player", failed: { reason: "player_preparer.no_room", needed_bytes: 220_688_384, room_bytes: 159_383_552 } } }) } };
/** Its start failed and gives no numbers: the reason as given, beside another fault. */
export const StartFailedReason: Story = { args: { layers: says({ wrong: ["clock_not_set", "start_failed"],
  start: { step: "storage", failed: { reason: "storage.not_mounted", needed_bytes: null, room_bytes: null } } }) } };

/** Its first step refused the base system: plain words, not the token. */
export const StartFailedHandoff: Story = { args: { layers: says({ wrong: ["start_failed"],
  start: { step: "handoff", failed: { reason: "node_measured_base_abi_mismatch", needed_bytes: null, room_bytes: null } } }) } };

// Each step of its start.
export const StartingHandoff: Story = { args: { layers: says({ start: { step: "handoff", failed: null } }) } };
export const StartingStorage: Story = { args: { layers: says({ start: { step: "storage", failed: null } }) } };
export const StartingPlayer: Story = { args: { layers: says({ start: { step: "prepare_player", failed: null } }) } };

/** Central does not reach it: nothing it last said is shown, and no Reboot. */
export const Offline: Story = { args: { layers: says({ reach: "offline", ...SILENT }) } };
export const CantTell: Story = { args: { layers: says({ reach: "cant_tell", ...SILENT }) } };
/** On a release from before a Node spoke for itself: online, silent, and an Install comes first. */
export const OlderRelease: Story = { args: { layers: says(SILENT) } };

// Its newest reboot.
export const RebootAccepted: Story = { args: { reboot: reboot({ asked: AT, accepted: AT + 2 }) } };
export const RebootLate: Story = { args: { reboot: reboot({ asked: AT, accepted: AT + 2 }, { state: "late" }) } };
export const RebootNotPossible: Story = {
  args: { reboot: reboot({ asked: AT }, { state: "failed", failure: "reboot_not_possible" }) } };
/** An Install the Node did not answer: it takes the version at its next power cycle. */
export const InstallNotDelivered: Story = { args: { layers: says(SILENT),
  reboot: reboot({ asked: AT }, { ...INSTALL, state: "failed", failure: "not_delivered" }) } };
export const InstallOtherVersion: Story = {
  args: { reboot: reboot({ asked: AT, accepted: AT + 2, online_again: AT + 90 }, { ...INSTALL, state: "failed", failure: "other_version" }) } };
/** At phone width. */
export const Phone: Story = { args: { layers: says({ wrong: ["too_hot", "part_stopped"] }),
  reboot: reboot({ asked: AT, accepted: AT + 2 }) }, parameters: { phone: true } };
