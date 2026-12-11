import type { Meta, StoryObj } from "@storybook/react-vite";
import { screen, userEvent } from "storybook/test";

import type { PortWrites } from "./equipment";
import { DisconnectDialog, type DisconnectRequest } from "./hdmi-port";

const REQUEST: DisconnectRequest = {
  frameId: "living-left",
  name: "Living room left",
  generation: 3,
  node: "Node 3f2a9c",
  port: "HDMI 1",
  scenes: ["Morning light", "Family 2019"],
  others: ["Hall"],
};

/** A fake write port: Disconnect answers "changed", as when the Frame moved since it opened. */
const CHANGED: Pick<PortWrites, "unbind"> = {
  unbind: async () => ({ outcome: "changed", code: "binding_generation_conflict",
    message: "Changed since you opened this. Reopen to review." }),
};

const meta = {
  title: "Domain/DisconnectDialog",
  component: DisconnectDialog,
  args: {
    request: REQUEST,
    writes: { unbind: async () => ({ outcome: "done" }) },
    refresh: async () => undefined,
    onClose: () => undefined,
  },
} satisfies Meta<typeof DisconnectDialog>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Open: what goes dark, the Scenes planned again without it, and the Node's other Frames; a plain confirm. */
export const Open: Story = {};

/** Ended: the Frame changed since the dialog opened; its words stay, only Close remains, nothing is resent. */
export const Ended: Story = {
  args: { writes: CHANGED },
  play: async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Disconnect Living room left" }));
    await screen.findByText("Changed since you opened this. Reopen to review.");
  },
};
