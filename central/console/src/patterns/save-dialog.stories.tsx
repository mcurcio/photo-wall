import type { Meta, StoryObj } from "@storybook/react-vite";
import { screen, userEvent } from "storybook/test";

import { Field, TextInput } from "../ui/field";
import { Note } from "./fact-row";
import { type Outcome, RemoveDialog, SaveDialog } from "./save-dialog";

const meta = {
  title: "Patterns/SaveDialog",
  component: SaveDialog,
  args: {
    title: "Change Window Sensor",
    action: "Save Sensor",
    onSave: async (): Outcome => null,
    onClose: () => undefined,
    children: ({ busy, edited }) => (
      <Field label="Name">
        <TextInput value="Window Sensor" onChange={edited} disabled={busy} />
      </Field>
    ),
  },
} satisfies Meta<typeof SaveDialog>;

export default meta;
type Story = StoryObj<typeof meta>;

/** A change: the form, Cancel and the confirm button. */
export const Change: Story = {};

/** A remove: what is forgotten, and the danger button. */
export const Remove: Story = {
  render: () => (
    <RemoveDialog name="Bookshelf spot" what="Photo Wall forgets this light." onClose={() => undefined}
      onRemove={async () => null} />
  ),
};

const FRAMES = ["Living room left", "Living room right", "Hall", "Landing", "Kitchen", "Study", "Stairs",
  "Bedroom", "Guest room", "Porch", "Garage", "Office", "Den", "Library", "Gallery", "Attic"];

/**
 * An answer that ends it, after a sequence: its words in role=status and each item's result as a
 * list; only Close remains. The list is long, so the dialog stays inside the view and scrolls.
 */
export const Ended: Story = {
  args: {
    title: "Disconnect every Frame of Node 3f2a9c?",
    action: "Disconnect 16 Frames",
    danger: true,
    onSave: async () => ({
      ended: "15 of 16 disconnected",
      each: {
        label: "Result for each Frame",
        lines: FRAMES.map((frame, index) => `${frame}: ${index === 3 ? "changed since you opened this" : "disconnected"}`),
      },
    }),
    children: () => <Note>Each Frame goes dark now, one at a time.</Note>,
  },
  play: async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Disconnect 16 Frames" }));
    await screen.findByRole("list", { name: "Result for each Frame" });
  },
};

/** A confirm that waits for its form (Retire's typed handle, not typed yet): the danger confirm is disabled. */
export const Typed: Story = {
  args: {
    title: "Retire Node 3f2a9c?",
    action: "Retire Node 3f2a9c",
    danger: true,
    ready: false,
    children: ({ busy }) => (
      <Field label="Type 3f2a9c to confirm">
        <TextInput value="3f2" onChange={() => undefined} disabled={busy} />
      </Field>
    ),
  },
};
