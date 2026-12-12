import type { Meta, StoryObj } from "@storybook/react-vite";

import type { DisplayLayerView, DisplayNeed } from "../generated/contract";
import { displayLayer, KITCHEN, portLayer } from "./hardware.fixtures";
import { DisplayLayer } from "./port-layer";

/** Domain/DisplayLayer: the Display on a port, by its own last answer and when it was asked. */
const stated = (display: Partial<DisplayLayerView>, meantOff = false) =>
  ({ port: portLayer({ display: displayLayer(display), meant_off: meantOff }) });
const needed = (word: DisplayNeed["word"]) =>
  ({ ...stated({ state: word }), needs: [{ layer: "display", output_id: "HDMI-A-1", word, severity: "alarm" } as const] });

const meta = {
  title: "Domain/DisplayLayer",
  component: DisplayLayer,
  args: { port: portLayer(), feeds: KITCHEN, needs: [] },
} satisfies Meta<typeof DisplayLayer>;

export default meta;
type Story = StoryObj<typeof meta>;

export const On: Story = {};
export const OffAsMeant: Story = { args: stated({ state: "off" }, true) };
export const OffWantedOn: Story = { args: needed("off") };
export const AnotherInput: Story = { args: needed("another_input") };
/** Meant to be off and showing something else: it was left on. */
export const AnotherInputAsMeant: Story = { args: stated({ state: "another_input" }, true) };
export const NotResponding: Story = { args: needed("not_responding") };
/** No Frame on the port: grey, and nothing to do. */
export const NotRespondingSpare: Story = { args: { ...stated({ state: "not_responding" }), feeds: null } };
/** Asked, and it has no way to answer. */
export const CannotSay: Story = { args: stated({ state: "cant_tell", last_answered: null, last_power_change: "not-supported" }) };
/** It was to turn off and said nothing back, whatever it says of itself. */
export const DidNotAnswer: Story = { args: stated({ state: "cant_tell", last_answered: null, last_power_change: "did-not-answer" }, true) };
export const NotAskedYet: Story = { args: stated({ state: "cant_tell", last_answered: null, last_power_change: null }) };
