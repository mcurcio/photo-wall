import type { Meta, StoryObj } from "@storybook/react-vite";
import { screen, userEvent } from "storybook/test";

import { Note } from "../patterns/fact-row";
import { NodeHeader } from "./node-header";
import { NameNode } from "./node-name";

/** Domain/NodeHeader: the name and the way back; how the Node is stands with its layers. */
const meta = {
  title: "Domain/NodeHeader",
  component: NodeHeader,
  args: { name: "Hall Node", actions: <NameNode name="Hall Node" given={null} onSave={async () => ({ ok: true })} /> },
} satisfies Meta<typeof NodeHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Named: Story = {};
export const Retired: Story = { args: { name: "Node 3f2a9c", actions: undefined, retired: "Retired 3 d ago" } };
export const CentralAway: Story = { args: { children: <Note>Can&apos;t tell since 21:04: Central did not answer.</Note> } };
/** Naming it: an empty name calls it by the Frame it feeds. */
export const Naming: Story = {
  play: async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Name this Node…" }));
    await screen.findByRole("dialog", { name: "Name Hall Node" });
  },
};
