import type { Meta, StoryObj } from "@storybook/react-vite";

import { type BottomTab, BottomTabs, CentralWord, HouseWord, MenuCount, type NavCount, navName } from "./app-shell";

const NEEDS_YOU: NavCount = { label: "1 needs you", short: "1", severity: "alarm" };

/** The menu entry that carries a count, as the shell draws it: its word, then the pill. */
function MenuEntry({ count }: { count: NavCount }) {
  return <a href="#/hardware" aria-label={navName("Hardware", count)} className="text-sm text-text">Hardware<MenuCount count={count} /></a>;
}

const tabs = (count?: NavCount): BottomTab[] => [
  { key: "home", label: "Home", icon: "home", href: "#/home", current: true },
  { key: "show", label: "Show now", icon: "play", href: "#/now/show/scene", current: false },
  { key: "schedule", label: "Schedule", icon: "calendar", href: "#/schedule", current: false },
  { key: "more", label: "More", icon: "more", onOpen: () => {}, expanded: false, count },
];

const meta = {
  title: "Patterns/AppShell",
  component: BottomTabs,
  args: {
    label: "Main",
    tabs: tabs(),
  },
} satisfies Meta<typeof BottomTabs>;

export default meta;
type Story = StoryObj<typeof meta>;

/**
 * The phone's bottom tabs, drawn in place here (in the app they are pinned to the bottom of the
 * screen below the switch and absent above it).
 */
export const BottomTabsPhone: Story = {
  parameters: { phone: true },
  args: { pinned: false },
};
/** The house word in the top bar: all good. */
export const HouseWordAllGood: Story = {
  render: () => <HouseWord verdict={{ severity: "ok", label: "All good", receipt: null }} href="#/home" />,
};
/** The house word when a Frame is not showing. */
export const HouseWordNotShowing: Story = {
  render: () => <HouseWord verdict={{ severity: "alarm", label: "Not showing", receipt: null }} href="#/home" />,
};
/** Central's word in the top bar: it leads to Central's section on Hardware. */
export const CentralWordWorking: Story = {
  render: () => <CentralWord state={{ severity: "ok", label: "Working" }} href="#/hardware" />,
};
export const CentralWordAtFault: Story = {
  render: () => <CentralWord state={{ severity: "alarm", label: "At fault" }} href="#/hardware" />,
};
/** Hardware in the menu, with what needs a person there. */
export const MenuNeedsYou: Story = { render: () => <MenuEntry count={NEEDS_YOU} /> };
/** Central did not answer: there is no number to give. */
export const MenuCantTell: Story = {
  render: () => <MenuEntry count={{ label: "Can't tell", short: "", severity: "unknown" }} />,
};
/** The same count on the phone's More tab, as a numeral. */
export const BottomTabsCount: Story = {
  parameters: { phone: true },
  args: { pinned: false, tabs: tabs({ ...NEEDS_YOU, label: "1 needs you on Hardware" }) },
};
export const BottomTabsCountMany: Story = {
  parameters: { phone: true },
  args: { pinned: false, tabs: tabs({ label: "12 need you on Hardware", short: "9+", severity: "alarm" }) },
};
