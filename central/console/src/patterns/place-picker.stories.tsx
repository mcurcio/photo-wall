import type { Meta, StoryObj } from "@storybook/react-vite";

import { PlacePicker } from "./place-picker";

const meta = {
  title: "Patterns/PlacePicker",
  component: PlacePicker,
  args: { label: "Where it is", middle: "Frame", disabled: false, onPick: () => {} },
} satisfies Meta<typeof PlacePicker>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const Waiting: Story = { args: { disabled: true } };
