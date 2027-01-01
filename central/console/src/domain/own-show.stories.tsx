import type { Meta, StoryObj } from "@storybook/react-vite";

import { OwnShow } from "./own-show";

const FAMILY = { ref: "Family:3", name: "Family" };
const HOLIDAYS = { ref: "Holidays:1", name: "Holidays" };
const NONE = { device_id: "pw-3f2a9c", choice: null, source_name: null, held: null };
const PICKED = { ...NONE, choice: { source_ref: FAMILY.ref, seconds: 60 }, source_name: "Family",
  held: { state: "holding" as const, photos: 24, told: true } };

const meta = {
  title: "Domain/OwnShow",
  component: OwnShow,
  args: { view: PICKED, sources: [FAMILY, HOLIDAYS], feeding: true, saving: null, onChange: () => {} },
} satisfies Meta<typeof OwnShow>;

export default meta;
type Story = StoryObj<typeof meta>;

/** The default: a source picked, and the Node holds its photos. */
export const Default: Story = {};
/** Nothing picked: the Node keeps the last photo, or goes black, when nothing plays. */
export const None: Story = { args: { view: NONE } };
/** No Photo source is saved in this house. */
export const NoSources: Story = { args: { view: NONE, sources: [] } };
/** Picked a moment ago: Central has not reached the Node yet. */
export const NotSent: Story = { args: { view: { ...PICKED, held: { state: "no-setup", photos: 0, told: false } },
  saving: { label: "Photo source", state: "saved" } } };
/** The photo library is away: the photos it has go on. */
export const LibraryAway: Story = { args: { view: { ...PICKED, held: { state: "unreachable", photos: 24, told: true } } } };
/** A Node that said nothing of it: an older version. */
export const NotReported: Story = { args: { view: { ...PICKED, held: null } } };
/** The choice was refused. */
export const NotSaved: Story = { args: { view: NONE, saving: { label: "Photo source", state: "error",
  error: "that Photo source was changed or removed. Choose again." } } };
