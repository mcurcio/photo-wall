import type { Meta, StoryObj } from "@storybook/react-vite";

import { ChoiceGroup } from "./choice-group";

const box = "rounded-lg border border-edge bg-raised p-4 text-sm text-body";

/** Primitives/ChoiceGroup: a fieldset for choices that carry their own look, such as cards. */
const meta = {
  title: "Primitives/ChoiceGroup",
  component: ChoiceGroup,
  args: {
    id: "scene-choice",
    label: "Scene",
    children: (
      <>
        <label className={box}><input type="radio" name="scene" defaultChecked /> Evenings</label>
        <label className={box}><input type="radio" name="scene" /> Calm</label>
      </>
    ),
  },
} satisfies Meta<typeof ChoiceGroup>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The label over its choices. */
export const Default: Story = {};
/** Nothing chosen yet: the problem stands under the group and is said with it. */
export const Refused: Story = { args: { reason: "Choose a Scene." } };
/** Nothing to choose. */
export const Empty: Story = { args: { empty: "No Scenes yet." } };
