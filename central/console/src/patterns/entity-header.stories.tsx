import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "../ui/button";
import { EntityHeader } from "./entity-header";
import { FactRow } from "./fact-row";

const meta = {
  title: "Patterns/EntityHeader",
  component: EntityHeader,
  args: {
    title: "Player …a1b2c3",
    back: { text: "All Nodes", href: "#/hardware" },
    children: <FactRow label="Standing" tone="set">Feeds 2 Frames</FactRow>,
  },
} satisfies Meta<typeof EntityHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Full: Story = { args: { title: "Node a1b2c3" } };
export const Bare: Story = { args: { back: undefined, links: [], children: undefined } };
/** An object page's header with its one status under the title and its actions, which wrap. */
export const WithStatusAndActions: Story = {
  args: {
    title: "Node a1b2c3",
    level: 1,
    status: { severity: "notice", label: "71 °C · hot", receipt: null },
    actions: (
      <>
        <Button>Restart Player</Button>
        <Button>Reboot the Node</Button>
      </>
    ),
  },
};
/** A status with since when and the one way on from it. */
export const WithSinceAndWay: Story = {
  args: {
    title: "Kitchen", level: 1, back: { text: "Wall", href: "#/wall" }, children: undefined,
    status: { severity: "alarm", label: "Not showing", receipt: null }, since: "since 21:04", way: <a href="#/hardware">Find the cause</a>,
  },
};
