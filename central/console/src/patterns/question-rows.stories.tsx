import type { Meta, StoryObj } from "@storybook/react-vite";
import { userEvent, within } from "storybook/test";

import { type QuestionRow, QuestionRows } from "./question-rows";

const row = (id: string, name: string, line: string | null, chip: QuestionRow["chip"]): QuestionRow => ({
  id, name, href: `#/wall/${id}/overview`, line, chip,
  questions: [
    { key: "why", label: "Why?", name: `Why? ${name}`, answer: () => "Evenings is playing; it beat calm, which has lower priority." },
    { key: "nothing", label: "Why nothing new?", name: `Why nothing new? ${name}`, answer: () => "Its Photo source has no new photos." },
  ],
});

/** Patterns/QuestionRows: one row each, its state, what it does now, and its questions answered in place. */
const meta = {
  title: "Patterns/QuestionRows",
  component: QuestionRows,
  args: {
    title: "Frames",
    empty: "No Frames yet.",
    rows: [
      row("fireplace", "Fireplace", "Evenings · until 23:00", { severity: "ok", label: "Showing" }),
      row("hall", "Hall by the front door", null, { severity: "alarm", label: "Not showing" }),
      row("stairs", "Top of the stairs", "Night off until 07:00", { severity: "ok", label: "Resting" }),
    ],
  },
} satisfies Meta<typeof QuestionRows>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Every answer closed. */
export const Default: Story = {};
/** One answer open under its row. */
export const Answered: Story = {
  play: async ({ canvasElement }) => {
    await userEvent.click(within(canvasElement).getByRole("button", { name: "Why? Fireplace" }));
  },
};
/** On a phone: the questions stand under the row, each a thumb's target. */
export const Phone: Story = { render: (args) => <div className="w-90"><QuestionRows {...args} /></div> };
/** None yet. */
export const Empty: Story = { args: { rows: [] } };
