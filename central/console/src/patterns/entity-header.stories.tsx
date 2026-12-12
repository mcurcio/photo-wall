import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "../ui/button";
import { FrameTile } from "./crop-thumb";
import { EntityHeader } from "./entity-header";
import { FactRow, Note } from "./fact-row";
import { crop } from "./fit-board.fixtures";

/** The picture slot as the Frame page fills it (domain/presented-picture.tsx): 96 px high, with since when. */
const PICTURE = (
  <>
    <FrameTile aspect={16 / 9} lead={{ ...crop("kitchen", 3, 2, 16 / 9), alt: "a photo" }} height={96} label="What Kitchen presents now" />
    <Note>Presented since 21:04</Note>
  </>
);
const SHOWING = { severity: "ok" as const, label: "Showing", receipt: null };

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
/** A picture of the entity beside its name and status (what a Frame presents now). */
export const WithPicture: Story = {
  args: { title: "Kitchen", level: 1, back: { text: "Wall", href: "#/wall" }, children: undefined, status: SHOWING,
    since: "since 17:00", picture: PICTURE },
};
/** At phone width: the picture under the status line. */
export const WithPicturePhone: Story = { ...WithPicture, parameters: { phone: true } };
/** Nothing presented: the solid shape says so. */
export const NothingPresented: Story = {
  args: {
    ...WithPicture.args, status: { severity: "ok", label: "Resting", receipt: null }, since: "since 21:00",
    picture: <FrameTile aspect={16 / 9} lead={null} height={96} label="What Kitchen presents now" empty="nothing" emptyText="Nothing presented" />,
  },
};
