import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NodeFault, NodeLayerView, NodeNeed, NodeRebootView, RebootStepName, ReleaseView } from "../generated/contract";
import { AT, layers, SILENT_NODE } from "./hardware.fixtures";
import { NodeLayer } from "./node-layer";
import type { NodeUpdate } from "./releases/model";

/** Domain/NodeLayer: the Node itself on its page, in the words its own layer states. */
const need = (word: NodeNeed["word"], severity: NodeNeed["severity"] = "alarm"): NodeNeed => ({ layer: "node", word, severity });
const stated = (node: Partial<NodeLayerView>, ...needs: NodeNeed[]) => ({ layers: layers({ node }), needs });
const fault = (word: NodeFault, severity: NodeNeed["severity"] = "alarm") => stated({ wrong: [word] }, need(word, severity));

const reboot = (times: Partial<Record<RebootStepName, number>>, extra: Partial<NodeRebootView> = {}): NodeRebootView => ({
  request_id: "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c", by: "person:matt", reason: "console/2026-10-13", version: null,
  state: "in_progress", failure: null,
  steps: (["asked", "accepted", "online_again"] as const).map((step) => ({ step, at: times[step] ?? null })), ...extra,
});
const INSTALL = { by: "central", reason: "install:v0.53.0", version: "v0.53.0" };

const UPDATE: NodeUpdate = { serial: "100000003f2a9c", install: null, wentBack: null, offer: null, next: null };
const NEWER: ReleaseView = { version: "v0.53.0", stable: true, problem: null, deployment_id: "d", base_tag: "v0.53.0",
  app_environment_sha256: null, in_window: true, readiness: "ready", readiness_reason: null, missing_bytes: 0, discovered_at: AT };

const meta = {
  title: "Domain/NodeLayer",
  component: NodeLayer,
  args: {
    ...stated({}), now: AT, onReboot: () => undefined,
    records: { serial: "100000003f2a9c", deviceId: "device-a", node: null, offer: null },
  },
} satisfies Meta<typeof NodeLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Healthy: Story = {};
/** Releases has another version for it: what it starts next. */
export const StartsAnother: Story = { args: { update: { ...UPDATE, next: "v0.53.0" } } };
/** A newer release is ready: the notice, and Install beside Reboot. */
export const UpdateAvailable: Story = { args: { update: { ...UPDATE, offer: NEWER } } };
/** Central's own record, told of a Node nobody hears too; nothing is offered to it. */
export const WentBackOffline: Story = { args: { ...stated({ ...SILENT_NODE, reach: "offline", last_heard: AT - 18_000 }, need("offline")),
  update: { ...UPDATE, offer: NEWER, wentBack: "v0.53.0 did not come up: its Player was not running. Central put back the last version it ran well on, at 21:04." } } };
export const Installing: Story = { args: { busy: true, update: { ...UPDATE, install: "Installing v0.53.0: Central is downloading it" } } };
export const WentBack: Story = { args: { update: { ...UPDATE,
  wentBack: "v0.53.0 did not come up: its Player was not running. Central put back the last version it ran well on, at 21:04." } } };

// Each fault the Node states, with what to do about it.
export const TooHot: Story = { args: fault("too_hot") };
export const LowPower: Story = { args: fault("low_power", "notice") };
export const StorageLow: Story = { args: fault("storage_low", "notice") };
export const ClockNotSet: Story = { args: fault("clock_not_set", "notice") };
export const PartStopped: Story = { args: fault("part_stopped") };
/** Its start failed for want of room: the numbers, told apart. */
export const StartFailed: Story = { args: stated({ wrong: ["start_failed"],
  start: { step: "prepare_player", failed: { reason: "player_preparer.no_room", needed_bytes: 220_688_384, room_bytes: 159_383_552 } } },
need("start_failed")) };
/** Its start failed for a reason this console has no words for: never the token, beside another fault. */
export const StartFailedReason: Story = { args: stated({ wrong: ["clock_not_set", "start_failed"],
  start: { step: "storage", failed: { reason: "os:ENOSPC", needed_bytes: null, room_bytes: null } } },
need("clock_not_set", "notice"), need("start_failed")) };
/** Its first step refused the base system: plain words, not the token. */
export const StartFailedHandoff: Story = { args: stated({ wrong: ["start_failed"],
  start: { step: "handoff", failed: { reason: "node_measured_base_abi_mismatch", needed_bytes: null, room_bytes: null } } },
need("start_failed")) };

// Each step of its start.
export const StartingHandoff: Story = { args: stated({ start: { step: "handoff", failed: null } }) };
export const StartingStorage: Story = { args: stated({ start: { step: "storage", failed: null } }) };
export const StartingPlayer: Story = { args: stated({ start: { step: "prepare_player", failed: null } }) };

/** Central does not reach it, and it feeds a Frame: what to do, and nothing it last said. */
export const Offline: Story = { args: stated({ ...SILENT_NODE, reach: "offline", last_heard: AT - 18_000 }, need("offline")) };
/** The same Node in a drawer: grey, and nothing to do. */
export const OfflineSpare: Story = { args: stated({ ...SILENT_NODE, reach: "offline", last_heard: AT - 18_000 }) };
export const CantTell: Story = { args: stated({ ...SILENT_NODE, reach: "cant_tell" }) };
/** On a release from before a Node spoke for itself, named by the release Central offered at its boot: an
 * Install comes first. */
export const OlderRelease: Story = { args: stated({ ...SILENT_NODE, offered_release: "v0.50.1" }) };
/** It says which start it is on, and what speaks of its health has stopped. */
export const HealthNotSaid: Story = { args: stated({ wrong: "cant_tell" }) };
export const CentralAway: Story = { args: { away: true } };

// Its newest reboot.
export const RebootAccepted: Story = { args: { reboot: reboot({ asked: AT, accepted: AT + 2 }) } };
export const RebootLate: Story = { args: { reboot: reboot({ asked: AT, accepted: AT + 2 }, { state: "late" }) } };
/** Its Node went to a release that never says which start it is on: nobody can tell. */
export const RebootLateOlderRelease: Story = {
  args: { ...stated(SILENT_NODE), reboot: reboot({ asked: AT, accepted: AT + 2 }, { ...INSTALL, state: "late" }) } };
export const RebootNotPossible: Story = {
  args: { reboot: reboot({ asked: AT }, { state: "failed", failure: "reboot_not_possible" }) } };
/** An Install the Node did not answer: it takes the version at its next power cycle. */
export const InstallNotDelivered: Story = { args: { ...stated(SILENT_NODE),
  reboot: reboot({ asked: AT }, { ...INSTALL, state: "failed", failure: "not_delivered" }) } };
export const InstallOtherVersion: Story = {
  args: { reboot: reboot({ asked: AT, accepted: AT + 2, online_again: AT + 90 }, { ...INSTALL, state: "failed", failure: "other_version" }) } };
/** At phone width. */
export const Phone: Story = { args: { ...stated({ wrong: ["too_hot", "part_stopped"] }, need("too_hot"), need("part_stopped")),
  reboot: reboot({ asked: AT, accepted: AT + 2 }) }, parameters: { phone: true } };
