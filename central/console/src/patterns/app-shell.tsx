import type * as React from "react";

import type { Severity } from "../design/tokens";
import { cn } from "../ui/cn";
import { Icon, type IconName } from "../ui/icon";
import { StatusChip } from "../ui/status-chip";
import type { Verdict } from "./health-badge";

/** How many things behind a place to go need a person, already counted and worded. */
export interface NavCount {
  /** "1 needs you" */
  label: string;
  /** Where there is only room for a numeral: "1", "9+". */
  short: string;
  severity: Severity;
}

/** MenuCount: a menu entry's count, beside its word. The entry's own name says it (`navName`), so it
 * is never read twice, and it is no live region: a count that changes interrupts nobody. */
export function MenuCount({ count }: { count: NavCount }) {
  return <span aria-hidden="true" className="ml-2 inline-flex font-normal"><StatusChip severity={count.severity}>{count.label}</StatusChip></span>;
}

/** A place's accessible name with its count: "Hardware, 1 needs you". */
export const navName = (label: string, count: NavCount | undefined): string =>
  (count === undefined ? label : `${label}, ${count.label.charAt(0).toLowerCase()}${count.label.slice(1)}`);

/** One bottom tab: a place to go, or (the last one) a button that opens the rest of the menu. */
export type BottomTab = { key: string; label: string; icon: IconName; count?: NavCount } & (
  | { href: string; current: boolean; onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void }
  | { onOpen: () => void; expanded: boolean }
);

export interface BottomTabsProps {
  /** The navigation's name ("Main"). */
  label: string;
  tabs: readonly BottomTab[];
  /** Pinned to the bottom of a phone's screen and absent above the switch (the app); false draws
   * it in place at any width (the catalogue). */
  pinned?: boolean;
}

const TAB = cn(
  "flex h-full min-h-11 min-w-0 cursor-pointer flex-col items-center justify-center gap-0.5 rounded-none border-0 border-t-3",
  "border-transparent bg-transparent px-1 py-0 font-sans text-xs font-medium text-text no-underline",
  "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus",
);

/** A tab's icon over its word, its count a numeral on the icon's corner. With a count, what is
 * drawn is for the eye (a numeral may be "9+") and the tab's name is its hidden text, the count in words. */
function TabFace({ tab }: { tab: BottomTab }) {
  return (
    <>
      <span className="relative inline-flex">
        <Icon name={tab.icon} size="tab" decorative />
        {tab.count !== undefined && (
          <span aria-hidden="true" className="absolute -top-2 left-full -ml-2 inline-flex rounded-pill bg-surface whitespace-nowrap">
            <StatusChip severity={tab.count.severity}>{tab.count.short}</StatusChip>
          </span>
        )}
      </span>
      <span aria-hidden={tab.count !== undefined} className="max-w-full truncate">{tab.label}</span>
      {tab.count !== undefined && <span className="sr-only">{navName(tab.label, tab.count)}</span>}
    </>
  );
}

/**
 * BottomTabs (design language §4 `AppShell`, F6): the phone's navigation, pinned to the bottom of
 * the screen below the one structural switch and absent above it, where the rail is. At most four
 * tabs, each a 44 px target or more, its icon over its word; the current one is marked by weight
 * and a bar as well as the accent, and said as the current page. The last tab may be a button
 * (More) that opens the full menu. It is `--spacing-tabs` high (design/tokens.css): a page's own
 * sticky bar sits above it.
 */
export function BottomTabs({ label, tabs, pinned = true }: BottomTabsProps) {
  return (
    <nav aria-label={label}
      className={cn("grid h-14 auto-cols-fr grid-flow-col border-t border-line bg-surface",
        pinned && "fixed inset-x-0 bottom-0 z-20 md:hidden")}>
      {tabs.map((tab) => ("href" in tab ? (
        <a key={tab.key} href={tab.href} aria-current={tab.current ? "page" : undefined} onClick={tab.onChoose}
          className={cn(TAB, tab.current && "border-accent font-semibold text-accent")}>
          <TabFace tab={tab} />
        </a>
      ) : (
        <button key={tab.key} type="button" aria-haspopup="dialog" aria-expanded={tab.expanded} onClick={tab.onOpen}
          className={TAB}>
          <TabFace tab={tab} />
        </button>
      )))}
    </nav>
  );
}

/** A state said in the top bar on every page: the one chip, as a link to where it is explained. */
function BarWord({ name, label, severity, href, onChoose }: {
  name: string; label: string; severity: Severity; href: string; onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
}) {
  return (
    <a href={href} onClick={onChoose} aria-label={name}
      className={cn("inline-flex rounded-pill no-underline",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus")}>
      <StatusChip severity={severity}>{label}</StatusChip>
    </a>
  );
}

export interface HouseWordProps {
  /** The house's word, already judged and worded ("All good", "Not showing"). */
  verdict: Verdict;
  /** Home, where the word is explained. */
  href: string;
  onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
}

/**
 * HouseWord (design language §4 `AppShell`): the house word in the top bar, on every page: the one
 * chip, as a link to Home, where the word is explained. Its name says what it is ("House: All good").
 */
export function HouseWord({ verdict, href, onChoose }: HouseWordProps) {
  return <BarWord name={`House: ${verdict.label}`} label={verdict.label} severity={verdict.severity} href={href} onChoose={onChoose} />;
}

export interface CentralWordProps {
  /** Central's word, already judged and worded ("Working", "At fault"). */
  state: { severity: Severity; label: string };
  /** Hardware, where Central says how it is. */
  href: string;
  onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
}

/** CentralWord (design language §4 `AppShell`): Central's own state in the top bar, on every page,
 * said when it changes and leading to Central's section. */
export function CentralWord({ state, href, onChoose }: CentralWordProps) {
  const words = `Central: ${state.label}`;
  return (
    <span role="status" aria-label="Central" className="inline-flex">
      <BarWord name={words} label={words} severity={state.severity} href={href} onChoose={onChoose} />
    </span>
  );
}

/**
 * WideOnly: something drawn only above the phone switch, because below it the bottom tabs carry it
 * (Home's **Show now** quick action). Absent from the phone's layout and its accessibility tree.
 */
export function WideOnly({ children }: { children: React.ReactNode }) {
  return <span className="contents max-md:hidden">{children}</span>;
}
