import type { Meta, StoryObj } from "@storybook/react-vite";

import { type BottomTab, BottomTabs, CentralWord, HouseWord, type MenuGroup, type NavCount, ReadStatus, SectionMenu } from "./app-shell";

const NEEDS_YOU: NavCount = { label: "1 needs you", short: "1", severity: "alarm" };

const groups = (count?: NavCount): MenuGroup[] => [
  { name: "Everyday", entries: [
    { key: "home", label: "Home", href: "#/home", current: true },
    { key: "schedule", label: "Schedule", href: "#/schedule", current: false },
    { key: "scenes", label: "Scenes", href: "#/scenes", current: false, mark: "Draft" },
    { key: "never-show", label: "Never show list", href: "#/never-show", current: false },
  ] },
  { name: "Set up", entries: [
    { key: "wall", label: "Wall", href: "#/wall", current: false },
    { key: "hardware", label: "Hardware", href: "#/hardware", current: false, count },
  ] },
];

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
/** The menu beside the page, with what needs a person on Hardware and a Scene not saved. */
export const MenuNeedsYou: Story = { render: () => <SectionMenu label="Sections" layout="rail" groups={groups(NEEDS_YOU)} /> };
/** Central did not answer: there is no number to give. */
export const MenuCantTell: Story = {
  render: () => <SectionMenu label="Sections" layout="rail" groups={groups({ label: "Can't tell", short: "", severity: "unknown" })} />,
};
/** The phone's menu: two columns of thumb targets. */
export const MenuPhone: Story = {
  parameters: { phone: true },
  render: () => <SectionMenu label="Sections" layout="sheet" groups={groups(NEEDS_YOU)} />,
};
/** The newest read failed: how old the page is, and Try again. While reads succeed nothing is drawn. */
export const ReadFailed: Story = {
  render: () => <ReadStatus busy={false} failed={{ age: "40 s ago" }} onRetry={() => {}} />,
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
