import type { Meta, StoryObj } from "@storybook/react-vite";

import type { Severity } from "../design/tokens";
import { type EntityColumn, EntityList } from "./entity-list";

interface Row {
  key: string;
  severity: Severity | null;
  name: string;
  state: string;
}

const columns: EntityColumn<Row>[] = [
  { id: "name", header: "Node", cell: (row) => row.name, rowHeader: true },
  { id: "state", header: "State", cell: (row) => row.state },
];

const driving: Row[] = [
  { key: "a", severity: "ok", name: "node-01", state: "Reporting" },
  { key: "b", severity: "alarm", name: "node-02", state: "Throttled now" },
  { key: "c", severity: "unknown", name: "node-03", state: "Not read" },
  { key: "d", severity: "notice", name: "node-04", state: "Warm" },
];
const spares: Row[] = [{ key: "e", severity: null, name: "node-05", state: "Online" }];

const meta = {
  title: "Patterns/EntityList",
  component: EntityList<Row>,
  args: {
    label: "Nodes",
    columns,
    empty: "No Nodes yet.",
    groups: [
      { title: "Feeds a Frame", rows: driving, worstFirst: true },
      { title: "Feeds no Frame", rows: spares },
    ],
  },
} satisfies Meta<typeof EntityList<Row>>;

export default meta;
type Story = StoryObj<typeof meta>;

/** Groups, the first worst first. */
export const Grouped: Story = {};
/** No row in any group: the empty state. */
export const Empty: Story = { args: { groups: [{ title: "Feeds a Frame", rows: [] }] } };
/** Not read yet. */
export const Loading: Story = { args: { loading: true } };
/** At phone width each row is a card: its name, then each cell with its header's word. */
export const Phone: Story = { parameters: { phone: true } };
