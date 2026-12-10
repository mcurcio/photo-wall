import type { Meta, StoryObj } from "@storybook/react-vite";

import { RebootHistory } from "./pi-actions";
import type { RebootRecord } from "./reboot";

// 2026-10-13 in UTC, newest first: the story's times show in the browser's zone (no house clock here).
const AT = 1_791_900_000;
const RECORDS: RebootRecord[] = [
  { command_id: "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c", requested_at: AT, delivered: null, answered_at: null,
    outstanding: true, by: "person:matt", reason: "console/2026-10-13" },
  { command_id: "5e0b1f2a-9c3d-4e4f-7a5b-6c7d8e9f0a1b", requested_at: AT - 900, delivered: true, answered_at: AT - 895,
    outstanding: false, by: "person:matt", reason: "console/2026-10-13" },
  { command_id: "4d9a0e1f-8b2c-4d3e-6f4a-5b6c7d8e9f0a", requested_at: AT - 86_400, delivered: false,
    answered_at: AT - 86_390, outstanding: false, by: "central", reason: "install:v2.0.0" },
  { command_id: "3c8f9d0e-7a1b-4c2d-5e3f-4a5b6c7d8e9f", requested_at: AT - 86_400 - 3600, delivered: null,
    answered_at: null, outstanding: false, by: "console" },
];

const meta = {
  title: "Domain/RebootHistory",
  component: RebootHistory,
  args: { records: RECORDS, unread: null, busy: false },
} satisfies Meta<typeof RebootHistory>;

export default meta;
type Story = StoryObj<typeof meta>;

/** One record in each state: requested, accepted, not delivered, outcome unknown. */
export const EachState: Story = {};
export const Empty: Story = { args: { records: [] } };
/** The node read failed before anything was read: its words as the list's problem. */
export const NotRead: Story = { args: { records: null, unread: "the node read failed (500)" } };
