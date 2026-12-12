import type { Meta, StoryObj } from "@storybook/react-vite";

import type { CausePlace } from "../generated/contract";
import { causeHref, FindTheCause } from "./find-the-cause";

/** Domain/FindTheCause: the one way on from a Frame to the layer that says what is wrong. */
const meta = {
  title: "Domain/FindTheCause",
  component: FindTheCause,
  args: { at: { kind: "node", device_id: "d", part: "player" }, name: "Kitchen" },
} satisfies Meta<typeof FindTheCause>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Known: Story = {};
/** No layer says it: plain words, no link. */
export const NotKnown: Story = { args: { at: null } };

/** Every place Central may name opens where that layer says its cause: a pure check the catalogue runs
 * before any story renders. */
const PLACES: { [Kind in CausePlace["kind"]]: [Extract<CausePlace, { kind: Kind }>, string] } = {
  node: [{ kind: "node", device_id: "d", part: "HDMI-A-1" }, "#/hardware/d/HDMI-A-1"],
  central: [{ kind: "central" }, "#/hardware"],
  scene: [{ kind: "scene", scene_id: "evening" }, "#/scenes/evening/edit/photos"],
  library: [{ kind: "library" }, "#/photo-library"],
  lights: [{ kind: "lights" }, "#/lights"],
};
for (const [at, meant] of Object.values(PLACES)) {
  if (causeHref(at) !== meant) throw new Error(`${at.kind} opens ${causeHref(at)}, not ${meant}`);
}
