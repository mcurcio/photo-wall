import type { Meta, StoryObj } from "@storybook/react-vite";

import { UnreachedNodes } from "./unreached-nodes";

const meta = {
  title: "Domain/UnreachedNodes",
  component: UnreachedNodes,
  args: {
    nodes: [
      { device_id: "device-a", name: "Bedroom and Hall Node", frame_ids: ["bedroom", "hall"], why: "offline" },
      { device_id: "device-b", name: "Kitchen Node", frame_ids: ["kitchen"], why: "waiting" },
    ],
  },
} satisfies Meta<typeof UnreachedNodes>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One Node is off, another was sent the change and has not taken it. */
export const Default: Story = {};
/** Central is not reading its Nodes: it says so and guesses nothing. */
export const CantTell: Story = { args: { nodes: [{ device_id: "device-a", name: "Bedroom and Hall Node", frame_ids: ["bedroom"], why: "cant-tell" }] } };
/** After a copy of picture settings: one Node is off, another has not taken them. */
export const Picture: Story = { args: { about: "picture" } };
/** At phone width. */
export const Phone: Story = { parameters: { phone: true } };
