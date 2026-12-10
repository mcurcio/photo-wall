import type { Meta, StoryObj } from "@storybook/react-vite";

import { OwnerLinks } from "../patterns/link-to-owner";
import { playersByDevice } from "../players.js";
import { Button } from "../ui/button";
import { BOOT_FACTS, SNAPSHOT } from "./hardware.fixtures";
import { PiHeader } from "./pi-header";

const ROWS = playersByDevice(SNAPSHOT, BOOT_FACTS as never);
const BOUND = ROWS.find((row) => row.deviceId === "device-a")!;
const RETIRED = ROWS.find((row) => row.deviceId === "device-r")!;

const meta = {
  title: "Domain/PiHeader",
  component: PiHeader,
  args: { row: BOUND, verdict: null },
} satisfies Meta<typeof PiHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

/** A Pi that feeds a Frame: its host verdict, its standing, its Frames and its two actions. */
export const Bound: Story = {
  args: {
    verdict: { severity: "notice", label: "71 °C · warm", receipt: null },
    actions: <><Button>Restart app</Button><Button>Reboot the Pi</Button></>,
    children: <OwnerLinks label="Feeds:" links={[{ text: "lobby-left", href: "#/wall/frames/lobby-left/overview" }]} />,
  },
};
/** A retired Pi: its standing alone, no actions. */
export const Retired: Story = { args: { row: RETIRED } };
export const WithSerial: Story = { args: { row: { ...BOUND, serial: "10000000a1b2c3", name: "Pi a1b2c3" } } };
