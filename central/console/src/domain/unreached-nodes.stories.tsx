import type { Meta, StoryObj } from "@storybook/react-vite";

import { UnreachedNodes } from "./unreached-nodes";

const meta = {
  title: "Domain/UnreachedNodes",
  component: UnreachedNodes,
  args: {
    names: { bedroom: "Bedroom", hall: "Hall", kitchen: "Kitchen" },
    nodes: [
      { device_id: "device-a", frame_ids: ["bedroom", "hall"], why: "offline" },
      { device_id: "device-b", frame_ids: ["kitchen"], why: "waiting" },
    ],
  },
} satisfies Meta<typeof UnreachedNodes>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One Node is off, another was sent the change and has not taken it. */
export const Default: Story = {};
/** Central is not reading its Nodes: it says so and guesses nothing. */
export const CantTell: Story = { args: { nodes: [{ device_id: "device-a", frame_ids: ["bedroom"], why: "cant-tell" }] } };
/** At phone width. */
export const Phone: Story = { parameters: { phone: true } };
