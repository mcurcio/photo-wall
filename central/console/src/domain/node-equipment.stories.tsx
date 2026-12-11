import type { Meta, StoryObj } from "@storybook/react-vite";
import { screen, userEvent } from "storybook/test";

import type { PiWrites } from "./equipment";
import { DisconnectAllDialog, type DisconnectAllRequest, RetireDialog } from "./node-equipment";

/** Domain/NodeEquipment: a Node's page's danger zone confirms, with fake writes (no request is sent). */
const WRITES: Pick<PiWrites, "retire" | "unbindAll"> = {
  retire: async () => ({ outcome: "done" }),
  // The second Frame changed since the dialog opened: skipped, never resent.
  unbindAll: async (targets) => targets.map((target, index) => index === 0
    ? { frameId: target.frameId, outcome: "done", label: "disconnected" }
    : { frameId: target.frameId, outcome: "changed", label: "changed since you opened this" }),
};

const REQUEST: DisconnectAllRequest = {
  node: "Node 3f2a9c",
  deviceId: "device-1",
  targets: [
    { frameId: "living-left", name: "Living room left", generation: 3, port: "HDMI 1", scenes: ["Morning light"] },
    { frameId: "hall", name: "Hall", generation: 1, port: "HDMI 2", scenes: [] },
  ],
};

const meta = {
  title: "Domain/NodeEquipment",
  component: RetireDialog,
  args: {
    node: "Node 3f2a9c", handle: "3f2a9c", deviceId: "device-1", ports: ["HDMI 1", "HDMI 2"],
    writes: WRITES, refresh: async () => undefined, onClose: () => undefined, finalFocus: () => null,
  },
} satisfies Meta<typeof RetireDialog>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Retire: its HDMI ports, what cannot be undone, and the handle to type; the confirm waits. */
export const Retire: Story = {};
/** The handle typed: the danger confirm "Retire Node 3f2a9c" is enabled. */
export const RetireTyped: Story = {
  play: async () => {
    await userEvent.type(await screen.findByRole("textbox", { name: "Type 3f2a9c to confirm" }), "3F2A9C");
  },
};
/** Disconnect every Frame: each Frame with its port and live Scenes; confirm "Disconnect 2 Frames". */
export const DisconnectAll: Story = {
  render: () => (
    <DisconnectAllDialog request={REQUEST} writes={WRITES} refresh={async () => undefined}
      onClose={() => undefined} finalFocus={() => null} />
  ),
};
/** Ended: each Frame's result and how to go on with the one that was not; only Close remains. */
export const DisconnectAllEnded: Story = {
  render: DisconnectAll.render,
  play: async () => {
    await userEvent.click(await screen.findByRole("button", { name: "Disconnect 2 Frames" }));
    await screen.findByRole("dialog", { name: "Disconnected 1 of 2 Frames from Node 3f2a9c" });
  },
};
