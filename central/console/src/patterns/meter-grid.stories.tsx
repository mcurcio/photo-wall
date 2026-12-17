import type { Meta, StoryObj } from "@storybook/react-vite";

import { MeterGrid } from "./meter-grid";

// A room as the meter sees it: a bright screen in the middle, a grey card to its right, a lamp's
// hot spot clipped at the top left.
const ROWS = Array.from({ length: 18 }, (_, r) => Array.from({ length: 24 }, (_, c) => {
  if (r < 2 && c < 2) return null;
  if (r >= 5 && r < 13 && c >= 6 && c < 16) return 0.95;
  if (r >= 8 && r < 11 && c >= 18 && c < 21) return 0.45;
  return 0.12;
}));
const CARD = new Set([8 * 24 + 18, 8 * 24 + 19, 9 * 24 + 18, 9 * 24 + 19]);

const meta = {
  title: "Patterns/MeterGrid",
  component: MeterGrid,
  args: { label: "What the meter sees", rows: ROWS, chosen: new Set<number>(), onToggle: () => {} },
} satisfies Meta<typeof MeterGrid>;

export default meta;
type Story = StoryObj<typeof meta>;

export const NothingChosen: Story = {};
export const CardChosen: Story = { args: { chosen: CARD } };
export const Disabled: Story = { args: { chosen: CARD, disabled: true } };
