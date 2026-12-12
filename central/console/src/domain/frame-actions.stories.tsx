import type { Meta, StoryObj } from "@storybook/react-vite";

import { Menu } from "../ui/menu";
import { SECURED, WINDOW } from "./everyday.fixtures";
import { frameActions } from "./frame-actions";

/** A Frame's list as a tile's menu draws it (domain/frame-actions.ts, the one list for Home and the Frame page). */
function FrameActionsMenu({ place }: { place: typeof WINDOW }) {
  const items = frameActions(place, undefined, { stale: false, pauseSeconds: 3600 }).map((entry) => (entry.kind === "link"
    ? { label: entry.label, href: entry.href } : { label: entry.label, onAction: () => {} }));
  return <Menu label={`More actions for ${place.name}`} items={items} as="sheet" />;
}

const meta = {
  title: "Domain/FrameActions",
  component: FrameActionsMenu,
  args: { place: WINDOW },
} satisfies Meta<typeof FrameActionsMenu>;

export default meta;
type Story = StoryObj<typeof meta>;

/** All five: Skip this photo, Previous photo, Pause for 1 hour, Never show this photo, then the three links. */
export const FrameActions: Story = {};
/** A photo placed by hand for its Scene: no Skip and no Previous, absent and never greyed. */
export const FrameActionsSecured: Story = { args: { place: SECURED.walls[0].frames[0] } };
