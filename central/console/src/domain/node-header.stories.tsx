import type { Meta, StoryObj } from "@storybook/react-vite";

import { Note } from "../patterns/fact-row";
import { NodeHeader } from "./node-header";

/** Domain/NodeHeader: the name and the way back; how the Node is stands with its layers. */
const meta = {
  title: "Domain/NodeHeader",
  component: NodeHeader,
  args: { name: "Node 3f2a9c" },
} satisfies Meta<typeof NodeHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Named: Story = {};
export const Retired: Story = { args: { retired: "Retired 3 d ago" } };
export const CentralAway: Story = { args: { children: <Note>Can&apos;t tell since 21:04: Central did not answer.</Note> } };
