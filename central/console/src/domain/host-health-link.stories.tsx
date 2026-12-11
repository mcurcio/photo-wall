import type { Meta, StoryObj } from "@storybook/react-vite";

import { BOOT_FACTS, hostsDocument, layers, snapshotOf } from "./hardware.fixtures";
import type { ServedNode } from "./hosts-read";
import { HostHealthLink } from "./host-health-link";

const node: ServedNode = { device_id: "device-a", name: "Node 3f2a9a", layers: layers({ node: { wrong: ["too_hot"] } }),
  needs_you: [{ layer: "node", word: "too_hot", severity: "alarm" }], host: null, facts: null };

/** Domain/HostHealthLink: a Frame's host link, as the Frame page's Overview shows it. */
const meta = {
  title: "Domain/HostHealthLink",
  component: HostHealthLink,
  args: {
    frameId: "kitchen",
    snapshot: snapshotOf("device-a"),
    bootFacts: BOOT_FACTS,
    hosts: { failed: false, error: null, read: hostsDocument([node]) },
  },
} satisfies Meta<typeof HostHealthLink>;

export default meta;
type Story = StoryObj<typeof meta>;

export const HostLink: Story = {};
