import type { Meta, StoryObj } from "@storybook/react-vite";

import { Button } from "../ui/button";
import { FactRow, Note } from "./fact-row";
import { LayerStatus } from "./layer-status";
import { StepProgress } from "./step-progress";

/** Patterns/LayerStatus: one part that states itself, drawn the same for every part. */
const meta = {
  title: "Patterns/LayerStatus",
  component: LayerStatus,
  args: { title: "Player", chips: [{ severity: "ok", label: "Running" }], receipt: "Stated 21:04",
    details: <FactRow label="Software" tone="reported">0.52.0</FactRow> },
} satisfies Meta<typeof LayerStatus>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Well: Story = {};
export const TwoFaults: Story = {
  args: {
    title: "Node", receipt: undefined,
    chips: [{ severity: "ok", label: "Online" }, { severity: "alarm", label: "Too hot" }, { severity: "notice", label: "Low power" }],
    says: [{ text: "Too hot: it slows itself down. Give it more air, or a cooler place." },
      { text: "Low power: its power supply does not give enough." }],
  },
};
/** One part inside another, behind a rule, its heading one level down. */
export const Nested: Story = {
  args: {
    title: "HDMI 1", chips: [{ severity: "ok", label: "Connected" }], receipt: "2560 × 1440", details: undefined,
    says: [{ text: "Feeds", links: [{ text: "Kitchen", href: "#/wall/frames/kitchen/overview" }] }],
    children: (
      <LayerStatus title="Display" name="MNN" chips={[{ severity: "ok", label: "On" }]} receipt="when last asked, Tue 07:00" />
    ),
  },
};
const FROZEN = {
  chips: [{ severity: "alarm" as const, label: "Not responding" }],
  says: [{ text: "It stopped answering, and nothing restarts it by itself." }],
};
export const WithAction: Story = { args: { ...FROZEN, action: <Button>Restart Player</Button> } };
/** A request in progress stands in the part it was asked of; the button waits. */
export const WithRequest: Story = {
  args: {
    ...FROZEN, action: <Button disabled>Restart Player</Button>,
    children: (
      <>
        <Note>Restarting the Player on Node 3f2a9c</Note>
        <StepProgress label="Restarting the Player on Node 3f2a9c"
          steps={[{ label: "Asked", state: "done", at: "21:05:02" }, { label: "Stopped", state: "current" }, { label: "Running", state: "waiting" }]} />
      </>
    ),
  },
};
export const CantTell: Story = {
  args: { chips: [{ severity: "unknown", label: "Can't tell" }], receipt: undefined, says: [{ text: "See Node." }] } };
export const Loading: Story = { args: { chips: [], loading: true } };
export const Phone: Story = {
  args: { ...FROZEN, action: <Button>Restart Player</Button> }, parameters: { phone: true } };
