import * as React from "react";

import { cn } from "./cn";

export interface SectionProps {
  /** The section's heading and its region's accessible name. */
  title: string;
  /** A new value (the section's next read) tries a failed section again. */
  resetKey?: unknown;
  /** `label` (default): a quiet small-caps label over a section of a page. `name`: the title is
   * a thing's own name (a connection, a card), in sentence case as typed. A `plain` section is always
   * named: it is one of the things its page lists, and reads as a list's heading does. */
  heading?: "label" | "name";
  /** On the title's line, after it: the state the section is about. */
  beside?: React.ReactNode;
  /** At the end of the title's line: what can be done about the whole section (Stop). */
  action?: React.ReactNode;
  /** How it stands apart: `card` (default), raised on the page; `plain`, under a hairline (a page whose
   * sections are its layers); `nested`, a named group inside another section, behind a rule. */
  frame?: "card" | "plain" | "nested";
  /** The heading can be landed on: its id, and tabIndex -1. */
  anchor?: string;
  children: React.ReactNode;
}

type HeadingTag = "h2" | "h3" | "h4" | "h5" | "h6";

/**
 * The level of the next heading drawn, set by `HeadingLevel`: an object page whose own name is its
 * h1 says 2. A Section's title takes it and the headings inside the Section take the next, so levels
 * never skip (WCAG 1.3.1; axe `heading-order`). Unset, each heading keeps its own level (a Section's
 * title h3, under a shell's h1 and a page's h2).
 */
const Level = React.createContext<number | null>(null);

/** Sets the level of the next heading drawn for everything inside it (see `Level`). */
export function HeadingLevel({ level, children }: { level: number; children: React.ReactNode }) {
  return <Level.Provider value={level}>{children}</Level.Provider>;
}

/** What stands under a heading drawn with `useHeadingTag(unset)`: its headings are one level lower. */
export function UnderHeading({ unset, children }: { unset: number; children: React.ReactNode }) {
  const level = React.useContext(Level) ?? unset;
  return <HeadingLevel level={level + 1}>{children}</HeadingLevel>;
}

/** A heading's tag at the current level (`HeadingLevel`), or at `unset` where none is set. */
export function useHeadingTag(unset: number): HeadingTag {
  return `h${Math.min(Math.max(React.useContext(Level) ?? unset, 2), 6)}` as HeadingTag;
}

interface BoundaryProps {
  /** A new value (the next read) tries a failed part again. */
  resetKey?: unknown;
  children: React.ReactNode;
}

/** A part of a page that fails alone: it says so in its own place, and the rest stays. */
export class Boundary extends React.Component<BoundaryProps, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidUpdate(previous: BoundaryProps) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) {
      this.setState({ failed: false });
    }
  }

  render() {
    if (this.state.failed) {
      return (
        <p role="alert" className="m-0 font-semibold text-alarm">
          This section could not be shown. The rest of the page is current.
        </p>
      );
    }
    return this.props.children;
  }
}

const FRAMES = {
  card: "rounded-card border border-line bg-surface-raised px-4 py-3",
  plain: "border-t border-line pt-4",
  nested: "border-l-2 border-line pl-4",
} as const;

/**
 * Section: a titled region with its own error boundary, a card unless `frame` says otherwise, so a
 * section whose render throws (a served payload that drifted) says so while the rest of the page stays.
 */
export function Section({ title, resetKey, heading = "label", beside, action, frame = "card", anchor, children }: SectionProps) {
  const level = React.useContext(Level) ?? 3;
  const Heading = useHeadingTag(3);
  const titled = (
    <Heading id={anchor} tabIndex={anchor === undefined ? undefined : -1} className={cn(
      "m-0", beside === undefined && action === undefined && "mb-2", anchor !== undefined && "scroll-mt-4 focus:outline-none",
      frame === "plain" ? "text-lg font-medium wrap-anywhere text-text"
        : heading === "name" ? "text-base font-medium wrap-anywhere text-text"
          : "text-sm font-normal tracking-wide text-muted uppercase")}>
      {title}
    </Heading>
  );
  const body = (
    <>
      {action !== undefined ? (
        <div className="mb-2 flex min-w-0 items-start justify-between gap-x-3 md:items-center">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5 max-md:min-h-11">{titled}{beside}</div>
          <div className="shrink-0">{action}</div>
        </div>
      ) : beside === undefined ? titled : (
        <div className="mb-2 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5">{titled}{beside}</div>
      )}
      <HeadingLevel level={level + 1}>
        <Boundary resetKey={resetKey}>{children}</Boundary>
      </HeadingLevel>
    </>
  );
  return frame === "nested"
    ? <div role="group" aria-label={title} className={cn("min-w-0", FRAMES.nested)}>{body}</div>
    : <section aria-label={title} className={cn("min-w-0", FRAMES[frame])}>{body}</section>;
}
