import type { Meta, StoryObj } from "@storybook/react-vite";
import { useState } from "react";

import { LEADERS, PACES } from "./authoring.js";
import { PaceRows } from "./SceneSettings.jsx";

/** Show/PaceRows: when a Scene's Frames move on (decision 0054), on its Playback step. */
function Rows({ pace }: { pace: object }) {
  const [value, setValue] = useState({ pace });
  const problems = { idFor: (key: string) => key, reasonFor: () => null, touch: () => {} };
  return <PaceRows value={value as never} problems={problems as never}
    patch={(partial) => setValue((held) => ({ ...held, ...partial }) as never)} />;
}

const meta = { title: "Show/PaceRows", component: Rows } satisfies Meta<typeof Rows>;

export default meta;
type Story = StoryObj<typeof meta>;

export const InStep: Story = { args: { pace: PACES.in_step } };
export const EachOnItsOwn: Story = { args: { pace: PACES.each_on_its_own } };
/** The longest: a shorter video says what its Frame shows until then. */
export const LongestLeads: Story = { args: { pace: LEADERS.longest } };
export const ShortestLeads: Story = { args: { pace: LEADERS.shortest } };
