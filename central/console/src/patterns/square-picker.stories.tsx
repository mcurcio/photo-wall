import type { Meta, StoryObj } from "@storybook/react-vite";

import { SquarePicker } from "./square-picker";

const meta = {
  title: "Patterns/SquarePicker",
  component: SquarePicker,
  args: { label: "Squares on the Frame", squares: [1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 24, 28, 32], disabled: false, onPick: () => {} },
} satisfies Meta<typeof SquarePicker>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Two rows, as on the Frame. */
export const TwoRows: Story = {};
/** The Frame does not show them yet. */
export const Waiting: Story = { args: { disabled: true } };
