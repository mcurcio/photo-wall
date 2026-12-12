import type { Meta, StoryObj } from "@storybook/react-vite";
import { useRef, useState } from "react";

import { Button } from "../ui/button";
import { Link } from "../ui/link";
import { SrOnly } from "../ui/sr-only";
import { Note } from "./fact-row";
import { type StatusRow, StatusRows } from "./status-rows";

/** Patterns/StatusRows: things that need a look, one row each, one way on. The words are the host's. */
const way = (name: string) => <Link href="#/hardware/d/player" onward alone>Find the cause<SrOnly>{`: ${name}`}</SrOnly></Link>;
const row = (id: string, name: string, rest: Partial<StatusRow> = {}): StatusRow => ({
  id, name, href: `#/wall/frames/${id}/overview`, chip: { severity: "alarm", label: "Needs a look" }, since: "since 21:04",
  way: way(name), ...rest,
});

const meta = {
  title: "Patterns/StatusRows",
  component: StatusRows,
  args: { title: "Frames", rows: [
    row("kitchen", "Kitchen"),
    row("hall", "Hall", { chip: { severity: "unknown", label: "Can't tell" }, since: "since Mon 21:04" }),
    row("stairs", "Stairs", { chip: { severity: "notice", label: "Getting ready" }, since: undefined }),
  ] },
} satisfies Meta<typeof StatusRows>;

export default meta;
type Story = StoryObj<typeof meta>;

export const ThreeWords: Story = {};
/** No layer says why: muted text in the link's place. */
export const CauseNotKnown: Story = { args: { rows: [row("kitchen", "Kitchen", { way: <Note>cause not known</Note> })] } };
/** A Frame that will not come on when it should. */
export const WontShow: Story = { args: { rows: [
  row("kitchen", "Kitchen", { chip: { severity: "notice", label: "Resting" }, since: undefined, note: "won't show at 07:00" })] } };
export const LongName: Story = { args: { rows: [
  row("long", "The large frame over the sideboard in the upstairs hallway, beside the window", { note: "won't show at 07:00" }),
  row("word", "Wohnzimmerbilderrahmenwandhalterung")] } };
/** The way on at the right, a thumb high. */
export const Phone: Story = { parameters: { phone: true } };

function Leaving() {
  const [rows, setRows] = useState(meta.args.rows);
  const [emptied, setEmptied] = useState(false);
  const top = useRef<HTMLHeadingElement | null>(null);
  return (
    <>
      <h2 ref={top} tabIndex={-1}>{emptied ? "Nothing needs a look" : "Home"}</h2>
      <Button onClick={() => setRows(rows.slice(1))}>The first one leaves</Button>
      <StatusRows title="Frames" rows={rows} onEmptied={() => { setEmptied(true); top.current?.focus(); }} />
    </>
  );
}
/** Rows leave by themselves: driven by tests/browser/test_console_catalog_browser.py. */
export const Interactive: Story = { render: () => <Leaving /> };
