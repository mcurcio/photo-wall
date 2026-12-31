import type { Meta, StoryObj } from "@storybook/react-vite";

import type { LogEntryView } from "../../generated/contract";
import { NodeLog } from "./node-log";

const NOW = "a".repeat(32);
const BEFORE = "b".repeat(32);
const line = (at: number, kind: LogEntryView["kind"], source: string, text: string, more: Partial<LogEntryView> = {}): LogEntryView =>
  ({ at, boot: NOW, source, kind, text, repeated: 1, ...more });

const ENTRIES: LogEntryView[] = [
  line(9, "information", "photo-wall-player", "INFO:player.service:showing the next picture"),
  line(8, "warning", "photo-wall-player", "WARNING:player.service:Central did not answer; playing on", { repeated: 12 }),
  line(7, "missing", "", "340 lines are missing here: the Node logged faster than it sends."),
  line(6, "error", "kernel", "Out of memory: Killed process 812 (python3)"),
  line(4, "warning", "photo-wall-display", "The display did not answer.", { boot: BEFORE }),
];

const noop = () => {};

/** Domain/NodeLog: what one Node logged, newest first, by its starts. */
const meta = {
  title: "Domain/NodeLog",
  component: NodeLog,
  args: {
    entries: ENTRIES, kept: true, filter: { problems: false, find: "" }, problem: null, busy: false, file: "#",
    when: (at) => `Dec 6, 9:0${at} PM`, onFilter: noop, onReadAgain: noop, onOlder: noop as (() => void) | null,
  },
} satisfies Meta<typeof NodeLog>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Lines: Story = {};
/** A Node on an older version: Central holds nothing of it. */
export const NothingYet: Story = { args: { entries: [], kept: false, onOlder: null } };
export const NothingFound: Story = { args: { entries: [], filter: { problems: true, find: "camera" } } };
export const NotRead: Story = { args: { problem: "The log could not be read. Try Read again." } };
export const Loading: Story = { args: { entries: null, onOlder: null } };
export const Phone: Story = { parameters: { phone: true } };
