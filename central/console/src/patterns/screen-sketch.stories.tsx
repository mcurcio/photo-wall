import type { Meta, StoryObj } from "@storybook/react-vite";

import { ScreenSketch, type ScreenPicture } from "./screen-sketch";

const band = (caption: string, patches: readonly string[]): ScreenPicture => ({
  caption, view: [0, 0, 1600, 900],
  boxes: [
    { kind: "lit", at: [0, 0, 1600, 900], fill: "#595959" },
    ...patches.map((fill, index) => ({ kind: "lit" as const, at: [300 + index * 200, 150, 200, 160] as const, fill })),
    { kind: "mark", at: [280, 130, 1040, 200] },
  ],
});
const card = (caption: string, screen: string): ScreenPicture => ({
  caption, view: [500, 0, 600, 420],
  boxes: [{ kind: "lit", at: [0, 0, 1600, 900], fill: screen }, { kind: "card", at: [700, 80, 200, 260], fill: "#f6e7cf" }],
});
const EVEN = band("Right: one even grey", ["#bababa", "#bababa", "#bababa", "#bababa", "#bababa"]);

const meta = {
  title: "Patterns/ScreenSketch",
  component: ScreenSketch,
  args: {
    label: "What the Frame should look like",
    pictures: [EVEN, band("Not right: patches", ["#bababa", "#9a9a9a", "#bababa", "#dadada", "#a6a6a6"])],
  },
} satisfies Meta<typeof ScreenSketch>;

export default meta;
type Story = StoryObj<typeof meta>;

/** What is right, beside what is not; the dashed line says where to look. */
export const RightAndWrong: Story = {};
/** Nothing to judge: what the Frame shows. */
export const OnlyRight: Story = { args: { pictures: [EVEN] } };
/** A part of the screen close up, off in either direction. */
export const CloseUp: Story = { args: { pictures: [
  card("Right: card and screen look the same", "#f6e7cf"), card("Not yet: the screen is brighter", "#ffffff"),
  card("Not yet: the screen is darker", "#a99c88")] } };
