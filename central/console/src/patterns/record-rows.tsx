import type * as React from "react";

import { Link } from "../ui/link";
import { Note } from "./fact-row";

/**
 * RecordRows: stored things of one kind, one under the other with a hairline between: each its name, a line
 * or two on it, and what can be done to it. `ordered` where the order means something (the order they restart in).
 */
export function RecordRows({ label, ordered = false, children }: {
  label: string; ordered?: boolean; children: React.ReactNode;
}) {
  const List = ordered ? "ol" : "ul";
  return <List aria-label={label} className="m-0 flex min-w-0 list-none flex-col p-0">{children}</List>;
}

export interface RecordRowProps {
  name: string;
  /** The page of its own, where it has one. */
  href?: string | null;
  /** The row's accessible name, where the name alone does not say what kind of thing it is. */
  label?: string;
  /** How it is now, beside its name ("starts v0.59.0"). */
  state?: string;
  /** The state is the outcome of something under way: said when it changes. */
  live?: boolean;
  /** Quiet lines under it. */
  lines?: readonly (string | null)[];
  /** Facts and what can be done to it. */
  children?: React.ReactNode;
}

/** One record of a RecordRows list. */
export function RecordRow({ name, href = null, label, state, live = false, lines = [], children }: RecordRowProps) {
  return (
    <li aria-label={label ?? name} className="flex min-w-0 flex-col gap-1.5 border-t border-line py-3 first:border-t-0 first:pt-0">
      <p className="m-0 flex min-w-0 flex-wrap items-baseline gap-x-3 wrap-anywhere">
        <span className="font-medium text-text">{href === null ? name : <Link href={href}>{name}</Link>}</span>
        {state !== undefined && <span role={live ? "status" : undefined} className="text-sm text-muted">{state}</span>}
      </p>
      {lines.filter((line) => line !== null).map((line) => <Note key={line}>{line}</Note>)}
      {children}
    </li>
  );
}
