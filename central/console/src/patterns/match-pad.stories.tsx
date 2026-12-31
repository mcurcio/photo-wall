import type { Meta, StoryObj } from "@storybook/react-vite";

import { MatchPad } from "./match-pad";

const meta = {
  title: "Patterns/MatchPad",
  component: MatchPad,
  args: {
    label: "Make the screen match the card", disabled: false, narrowed: 0.4, onPress: () => {},
    choices: [{ choice: "brighter", label: "Brighter" }, { choice: "dimmer", label: "Dimmer" }],
  },
} satisfies Meta<typeof MatchPad>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The Frame shows the last press: either button. */
export const Ready: Story = {};
/** The Frame has not shown the last press yet: nothing is pressed twice for one change. */
export const Waiting: Story = { args: { disabled: true } };
/** A third button that ends it. */
export const WithAnEnd: Story = {
  args: { label: "Make the square disappear", choices: [{ choice: "lighter", label: "Lighter" }, { choice: "darker", label: "Darker" }, { choice: "gone", label: "Gone" }] },
};
