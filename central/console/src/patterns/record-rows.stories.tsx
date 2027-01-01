import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "../ui/button";
import { Menu } from "../ui/menu";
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
const PICTURE = `data:image/svg+xml,${encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200"><rect width="300" height="200" fill="#577"/><circle cx="150" cy="100" r="60" fill="#9bb"/></svg>')}`;
/** Photos in an order: each its picture, its words and a menu; one has no picture. */
export const Photos: Story = {
  args: {
    label: "Up next", ordered: true,
    children: (
      <>
        <RecordRow name="Photo dated 3 Mar 2025" state="Now" lines={["Added by Anna"]} picture={{ src: PICTURE, alt: "" }} />
        <RecordRow name="Photo dated 4 Mar 2025" lines={["Picked by the Node"]} picture={{ src: PICTURE, alt: "" }}
          action={<Menu label="More actions for the photo dated 4 Mar 2025" face="dots" items={[{ label: "Take out", onAction: () => {} }]} />} />
        <RecordRow name="A photo with no picture here" lines={["Picked by the Node"]} picture={null} />
      </>
    ),
  },
};
/** On a phone. */
export const Phone: Story = { render: (args) => <div className="w-90"><RecordRows {...args} /></div> };
