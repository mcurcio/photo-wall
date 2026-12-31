import type { Meta, StoryObj } from "@storybook/react-vite";

import { CheckList } from "./check-list";

/** Primitives/CheckList: which of several things, ticked and sent together. */
const meta = {
  title: "Primitives/CheckList",
  component: CheckList,
  args: {
    label: "Lights", checked: new Set(["sofa"]), onChange: () => {},
    items: [{ id: "sofa", label: "Sofa lamp (on now)" }, { id: "shelf", label: "Shelf lights" }],
  },
} satisfies Meta<typeof CheckList>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const Disabled: Story = { args: { disabled: true } };
