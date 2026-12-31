import type * as React from "react";
import { useId } from "react";

import type { Severity } from "../design/tokens";
import { cn } from "../ui/cn";
import { Icon, type IconName } from "../ui/icon";
import { Button } from "../ui/button";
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
  return <span aria-hidden="true" className="inline-flex font-normal"><StatusChip severity={count.severity}>{count.label}</StatusChip></span>;
}

/** A place's accessible name with its count: "Hardware, 1 needs you". */
export const navName = (label: string, count: NavCount | undefined): string =>
  (count === undefined ? label : `${label}, ${count.label.charAt(0).toLowerCase()}${count.label.slice(1)}`);

/** One place in the menu. */
export interface MenuEntry {
  key: string;
  label: string;
  href: string;
  current: boolean;
  count?: NavCount;
  /** It holds something not saved: said in a word ("Draft"), as the link's description. */
  mark?: string;
  onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
}

/** A named part of the menu ("Everyday"). */
export interface MenuGroup {
  name: string;
  entries: readonly MenuEntry[];
}

export interface SectionMenuProps {
  /** The navigation's name ("Sections"). */
  label: string;
  groups: readonly MenuGroup[];
  /** `rail`: one column beside the page, each entry a pill on the trailing edge. `sheet`: the phone's
   * menu, two columns of thumb targets, so every place fits one screen. */
  layout: "rail" | "sheet";
}

/**
 * SectionMenu (design language §4 `AppShell`): every place in the console, under the name of its group.
 * The current one is marked by weight and a bar as well as the tint, and said as the current page.
 */
export function SectionMenu({ label, groups, layout }: SectionMenuProps) {
  const id = useId();
  const rail = layout === "rail";
  return (
    <nav aria-label={label} className="flex flex-col gap-4">
      {groups.map(({ name, entries }, at) => (
        <div key={name}>
          <p id={`${id}-${at}`} className={cn("m-0 mb-1 text-xs font-semibold text-muted", rail ? "pl-5" : "px-3")}>{name}</p>
          <ul aria-labelledby={`${id}-${at}`} className={cn("m-0 list-none p-0", !rail && "grid grid-cols-2 gap-x-2")}>
            {entries.map((entry) => (
              <li key={entry.key} className="relative min-w-0">
                <a href={entry.href} aria-current={entry.current ? "page" : undefined}
                  aria-label={navName(entry.label, entry.count)}
                  aria-describedby={entry.mark === undefined ? undefined : `${id}-${entry.key}`}
                  onClick={entry.onChoose}
                  className={cn("flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm no-underline",
                    "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus",
                    rail ? "min-h-10 rounded-r-pill border-l-3 py-1.5 pr-3 pl-4.25" : "min-h-11 rounded-input border-l-3 px-2.25 py-1.5",
                    entry.current ? "border-accent bg-accent-tint font-semibold text-accent"
                      : "border-transparent font-medium text-text hover:bg-surface-sunken")}>
                  {entry.label}
                  {entry.count !== undefined && <MenuCount count={entry.count} />}
                </a>
                {entry.mark !== undefined && (
                  <span id={`${id}-${entry.key}`} className="pointer-events-none absolute inset-y-0 right-2 inline-flex items-center">
                    <StatusChip severity="notice">{entry.mark}</StatusChip>
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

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

/** A tab's icon over its word, its count a numeral beside the icon, so neither covers the other. With a count, what is
 * drawn is for the eye (a numeral may be "9+") and the tab's name is its hidden text, the count in words. */
function TabFace({ tab }: { tab: BottomTab }) {
  return (
    <>
      <span className="inline-flex max-w-full items-center gap-1">
        <Icon name={tab.icon} size="tab" decorative />
        {tab.count !== undefined && (
          <span aria-hidden="true" className="inline-flex whitespace-nowrap">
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
function BarWord({ name, label, severity, href, onChoose, quietOnPhone = false }: {
  name: string; label: string; severity: Severity; href: string; quietOnPhone?: boolean; onChoose?: (event: React.MouseEvent<HTMLAnchorElement>) => void;
}) {
  return (
    <a href={href} onClick={onChoose} aria-label={name}
      className={cn("inline-flex rounded-pill no-underline max-md:min-h-11 max-md:items-center", quietOnPhone && "max-md:hidden",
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
 * said when it changes and leading to Central's section. On a phone it is drawn only while Central is not
 * all right: one row holds the wordmark, the house and what is wrong. */
export function CentralWord({ state, href, onChoose }: CentralWordProps) {
  const words = `Central: ${state.label}`;
  return (
    <span role="status" aria-label="Central" className={cn("inline-flex", state.severity === "ok" && "max-md:absolute")}>
      <BarWord name={words} label={words} severity={state.severity} href={href} onChoose={onChoose}
        quietOnPhone={state.severity === "ok"} />
    </span>
  );
}

export interface ReadStatusProps {
  /** Whether a read is on its way (`aria-busy`). */
  busy: boolean;
  /** Set when the newest read failed: how old what the page shows is, in words ("40 s ago"), or null when
   * nothing was ever read. */
  failed?: { age: string | null };
  onRetry: () => void;
}

/**
 * ReadStatus (design language §5): the console keeps itself up to date, so while it does this says nothing.
 * When a read fails it says how old the page is and offers **Try again**.
 */
export function ReadStatus({ busy, failed, onRetry }: ReadStatusProps) {
  return (
    <div role="group" aria-label="Snapshot status" aria-busy={busy ? "true" : undefined}
      className={cn(failed !== undefined && "flex flex-wrap items-center justify-between gap-x-4 gap-y-1 border-b border-notice bg-surface-raised px-4 py-1.5 md:px-6")}>
      {failed !== undefined && (
        <>
          <p className="m-0 text-sm text-text">
            Not updating. {failed.age === null ? "Nothing has been read yet." : `This page is from ${failed.age}.`}
          </p>
          <Button onClick={onRetry}>Try again</Button>
        </>
      )}
    </div>
  );
}

/**
 * WideOnly: something drawn only above the phone switch, because below it the bottom tabs carry it
 * (Home's **Show now** quick action). Absent from the phone's layout and its accessibility tree.
 */
export function WideOnly({ children }: { children: React.ReactNode }) {
  return <span className="contents max-md:hidden">{children}</span>;
}
