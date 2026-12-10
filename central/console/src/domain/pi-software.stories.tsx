import type { Meta, StoryObj } from "@storybook/react-vite";

import type { NodeDevice } from "../nodeRead.js";
import { HOSTS, SNAPSHOT } from "./hardware.fixtures";
import { PiSoftware } from "./pi-software";

/** Domain/PiSoftware: a Pi's version, its photo app and its software facts under Details. */
const NODE = {
  read: { read_at: 1000, host: { received_at: 990, epoch: "e-1", born_at: 900 } },
  readAt: 1000, error: null, busy: false, refresh: async () => undefined, latest: () => null,
} as unknown as NodeDevice;

// The photo app last reported 5 s before the read.
const HEARD = { inventory: { ...SNAPSHOT.inventory, silent_after_seconds: 60,
  players: SNAPSHOT.inventory.players.map((player) => (player.id === "p-a" ? { ...player, last_report_at: 995 } : player)) } };

const meta = {
  title: "Domain/PiSoftware",
  component: PiSoftware,
  args: {
    version: { serial: "10000000a1b2c3", player_id: "p-a", name: "10000000a1b2c3", version: "v1.4.2",
      chosen: true, previous: "v1.4.1", install: null, running: "v1.4.2" },
    releases: { read: { players: [] } as never, failed: false }, node: NODE, snapshot: HEARD, playerId: "p-a", hosts: HOSTS, deviceId: "device-a",
  },
} satisfies Meta<typeof PiSoftware>;

export default meta;
type Story = StoryObj<typeof meta>;

/** A version chosen for this Pi. */
export const Chosen: Story = {};
/** The Releases read is not there: why, in words. */
export const NotRead: Story = { args: { version: null, releases: { read: null, failed: true } } };
