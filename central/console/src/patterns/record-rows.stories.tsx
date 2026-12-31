import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "../ui/button";
import { Inline } from "../ui/stack";
import { RecordRow, RecordRows } from "./record-rows";

/** Patterns/RecordRows: stored things of one kind, each with what can be done to it. */
const meta = {
  title: "Patterns/RecordRows",
  component: RecordRows,
  args: {
    label: "Nodes",
    children: (
      <>
        <RecordRow name="Node 3f2a9c" href="#/hardware/3f2a9c" state="starts v0.59.0" lines={["Running v0.59.0", "Previous: v0.58.0"]}>
          <Inline><Button>Install on Node 3f2a9c…</Button></Inline>
        </RecordRow>
        <RecordRow name="Node 77ab10" state="starts v0.58.0" lines={["Running v0.58.0"]}>
          <Inline><Button>Install on Node 77ab10…</Button></Inline>
        </RecordRow>
      </>
    ),
  },
} satisfies Meta<typeof RecordRows>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
/** On a phone. */
export const Phone: Story = { render: (args) => <div className="w-90"><RecordRows {...args} /></div> };
