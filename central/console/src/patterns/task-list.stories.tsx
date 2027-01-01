import type { Meta, StoryObj } from "@storybook/react-vite";

import { TaskList } from "./task-list";

const meta = {
  title: "Patterns/TaskList",
  component: TaskList,
  args: {
    label: "Parts", onOpen: () => {},
    tasks: [
      { id: "a", name: "The first part", state: "Ready · Thu 20:10", severity: "ok" },
      { id: "b", name: "The second part", state: "2 of 6 done", severity: "todo" },
      { id: "c", name: "The third part", state: "It stopped, and says why in a longer line that wraps on a phone", severity: "notice" },
      { id: "d", name: "The last part", state: "A guess", severity: "unknown" },
      { id: "e", name: "One for later", state: "After dark", severity: "todo", disabled: true },
      { id: "f", name: "One for any time", state: "What it is for", severity: null },
    ],
  },
} satisfies Meta<typeof TaskList>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Each part's state in words, with its mark; one that can't be done now, and one with no state. */
export const EveryState: Story = {};
/** A press is on its way. */
export const Busy: Story = { args: { disabled: true } };
