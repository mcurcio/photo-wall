import type { Meta, StoryObj } from "@storybook/react-vite";

import { UndoToast } from "./undo-toast";

const meta = {
  title: "Patterns/UndoToast",
  component: UndoToast,
  args: { message: "Deleted Source garden.", onUndo: () => {}, onExpire: () => {}, seconds: 3600 },
} satisfies Meta<typeof UndoToast>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
/** At phone width: above the bottom tabs, so Undo can be pressed. */
export const Phone: Story = { args: { message: "By the window: this photo won't show again." }, parameters: { phone: true } };
/** Undo was pressed: what it did, for the toast's last seconds, with no button. */
export const Undone: Story = { args: { message: "Back on the wall's photos.", onUndo: undefined } };
