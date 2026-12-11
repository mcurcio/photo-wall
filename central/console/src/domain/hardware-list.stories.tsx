import type { Meta, StoryObj } from "@storybook/react-vite";

import { HardwareList } from "./hardware-list";
import {
  ALL_WELL, BOOT_FACTS, CENTRAL_AT_FAULT, MIXED, OLDER, SNAPSHOT, snapshotOf, SPARE_OFFLINE, STALE,
} from "./hardware.fixtures";

/** Domain/HardwareList: the Nodes, each with what its layers say and what a person is needed for. */
const meta = {
  title: "Domain/HardwareList",
  component: HardwareList,
  args: { snapshot: SNAPSHOT, bootFacts: BOOT_FACTS, hosts: MIXED },
} satisfies Meta<typeof HardwareList>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Feeds a Frame and Feeds no Frame worst first, then Retired. */
export const Mixed: Story = {};
export const AllWell: Story = { args: { hosts: ALL_WELL, snapshot: snapshotOf("device-a", "device-b", "device-c") } };
/** Central names its own fault above; every Node reads Can't tell, in grey. */
export const CentralAtFault: Story = { args: { hosts: CENTRAL_AT_FAULT, snapshot: snapshotOf("device-a", "device-c") } };
/** Central never answered: no row can be shown, and its own section says why. */
export const CentralNoAnswer: Story = { args: { hosts: { state: "away", last: null } } };
/** Central stopped answering: the rows stay, each one Can't tell, and one line says since when. */
export const Stale: Story = { args: { hosts: STALE } };
export const Empty: Story = { args: { snapshot: snapshotOf(), bootFacts: null, hosts: SPARE_OFFLINE } };
export const Loading: Story = { args: { hosts: { state: "loading", last: null } } };
/** Nobody misses a spare: Offline in grey. */
export const SpareOffline: Story = { args: { hosts: SPARE_OFFLINE, snapshot: snapshotOf("device-d") } };
export const OlderRelease: Story = { args: { hosts: OLDER, snapshot: snapshotOf("device-a") } };
/** Each row is a card: the Version is left to the Node's page. */
export const Phone: Story = { parameters: { phone: true } };
