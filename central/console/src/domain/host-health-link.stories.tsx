import type { Meta, StoryObj } from "@storybook/react-vite";

import { HostHealthLink } from "./host-health-link";

/** Domain/HostHealthLink: a Frame's host link, as the Frame page's Overview shows it. */
const meta = {
  title: "Domain/HostHealthLink",
  component: HostHealthLink,
  args: {
    frameId: "lobby-right",
    snapshot: { inventory: { read_at: 1000,
      frames: [{ id: "lobby-right", device_id: "device-b", output_id: "HDMI-A-1" }],
      players: [{ id: "p-b", device_id: "device-b", registered_at: 2, last_seen: 900, retired_at: null, authority_epoch: 3 }],
      outputs: [{ device_id: "device-b", output_id: "HDMI-A-1", observation: { connected: true } }] } },
    hosts: { failed: false, error: null, read: { read_at: 1000,
      thresholds: { host_silent_after_seconds: 60, metrics: [{ name: "soc_temperature", unit: "celsius", notice_at: 75, alarm_at: 80 }] },
      devices: [{ device_id: "device-b", bus_link: { linked: false, changed_at: 400, hub: "reachable" },
        host: { received_at: 999, fault_code: null,
          metrics: [{ name: "soc_temperature", value: 82, unit: "celsius", source: "host_sampler" }] } }] } },
  },
} satisfies Meta<typeof HostHealthLink>;

export default meta;
type Story = StoryObj<typeof meta>;

export const HostLink: Story = {};
