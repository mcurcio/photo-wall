import type { Meta, StoryObj } from "@storybook/react-vite";

import { fact } from "../facts.js";
import { identifyRequested, portInterrupted, PortRow, type PortView } from "./hdmi-port";

/** Domain/HdmiPort: one HDMI port as the Pi page lists it (read-only for its binding). */
const NOW = fact({ kind: "reported", source: "Display Host", receipt: "first", value: "Panel connected now", receivedAt: 100, readAt: 220 });

const FED: PortView = {
  outputId: "HDMI-A-1",
  port: "HDMI 1",
  state: "bound",
  display: "Display connected, 2560 × 1440",
  enrolled: NOW,
  live: true,
  frame: { id: "living-left", name: "Living room left", href: "#/wall/frames/living-left/overview",
    chip: { severity: "ok", label: "Showing" } },
  interruption: null,
  identify: { absent: true },
};

const FREE: PortView = {
  outputId: "HDMI-A-2",
  port: "HDMI 2",
  state: "free",
  display: "Display connected, 1920 × 1080",
  enrolled: NOW,
  live: true,
  frame: null,
  interruption: null,
  identify: { offer: true },
};

const meta = {
  title: "Domain/HdmiPort",
  component: PortRow,
  args: { view: FED, busy: false, identified: null, onIdentify: () => undefined },
} satisfies Meta<typeof PortRow>;

export default meta;
type Story = StoryObj<typeof meta>;

/** A port that feeds a Frame: its Display, its Frame's link and status chip; no Identify. */
export const Fed: Story = {};
/** A free port: Identify, and the way to connect it (CONNECT_FROM_A_FRAME, linked to the Wall). */
export const Free: Story = { args: { view: FREE } };
/** No display on the port: Identify waits, described by why. */
export const NoDisplay: Story = {
  args: { view: { ...FREE, state: "no-display", display: "No display connected",
    identify: { offer: false, reason: "Connect a display" } } },
};
/** The photo app lost this port: the sentence on the row, its evidence under Details. */
export const Interrupted: Story = {
  args: { view: { ...FED, interruption: { sentence: portInterrupted("21:04"),
    evidence: fact({ kind: "derived", value: "Output interrupted", basis: "Display Host reported the app surface withdrawn" }) } } },
};
/** An Identify answered for this port: the request's sentence is the whole feedback. */
export const Identifying: Story = {
  args: { view: FREE, identified: { outputId: "HDMI-A-2", tone: "status", text: identifyRequested("HDMI-A-2") } },
};

