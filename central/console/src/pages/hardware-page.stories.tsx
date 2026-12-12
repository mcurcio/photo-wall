import type { Meta, StoryObj } from "@storybook/react-vite";

import { BOOT_FACTS, MIXED, SNAPSHOT } from "../domain/hardware.fixtures";
import { HardwarePage } from "./hardware-page";

/** Pages/Hardware: Central's own state, then the Nodes. */
const meta = {
  title: "Pages/Hardware",
  component: HardwarePage,
  tags: ["full-page"],
  args: { snapshot: SNAPSHOT, bootFacts: BOOT_FACTS, health: { status: "ok", reason: null },
    hosts: { read: MIXED.last, failed: false, error: null, refresh: async () => undefined } },
} satisfies Meta<typeof HardwarePage>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Mixed: Story = {};
/** Central never answered: it says so once, with the one button, and the Nodes send there. */
export const NoAnswer: Story = { args: { health: { status: "unreachable", reason: null },
  hosts: { read: null, failed: true, error: null, refresh: async () => undefined } } };
/** The same with its database away: nothing to try again here. */
export const DatabaseAway: Story = { args: { health: { status: "unavailable", reason: "database unavailable" },
  hosts: { read: null, failed: true, error: null, refresh: async () => undefined } } };
export const NoAnswerPhone: Story = { ...NoAnswer, parameters: { phone: true } };
