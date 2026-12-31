import type { Meta, StoryObj } from "@storybook/react-vite";

import { RowHead } from "./row-head";

/** Patterns/RowHead: the thing and its state, as every row of things starts. The words are the host's. */
const meta = {
  title: "Patterns/RowHead",
  component: RowHead,
  args: { name: "Kitchen", href: "#/wall/frames/kitchen/overview", chip: { severity: "alarm", label: "Needs a look" } },
  decorators: [(Story) => <div className="flex min-w-0 flex-wrap items-center gap-x-3"><Story /></div>],
} satisfies Meta<typeof RowHead>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const LongName: Story = {
  args: { name: "The Frame at the top of the back stairs, beside the window", chip: { severity: "unknown", label: "Can't tell" } },
};
