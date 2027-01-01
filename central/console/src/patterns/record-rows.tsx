import type * as React from "react";

import { cn } from "../ui/cn";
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
  /** Quiet lines under it. */
  lines?: readonly (string | null)[];
  /** What it looks like: a photo's own picture, drawn whole at its left, its words beside it. Null where there is
   * none, so that the words of a list of photos still line up. */
  picture?: { src: string; alt: string } | null;
  /** What can be done to it, at the end of its line (a Menu). */
  action?: React.ReactNode;
  /** Facts and what can be done to it. */
  children?: React.ReactNode;
}

const ROW = "min-w-0 border-t border-line py-3 first:border-t-0 first:pt-0";

/** One record of a RecordRows list. */
export function RecordRow({ name, href = null, label, state, lines = [], picture, action, children }: RecordRowProps) {
  const words = (
    <>
      <p className="m-0 flex min-w-0 flex-wrap items-baseline gap-x-3 wrap-anywhere">
        <span className="font-medium text-text">{href === null ? name : <Link href={href}>{name}</Link>}</span>
        {state !== undefined && <span className="text-sm text-muted">{state}</span>}
      </p>
      {lines.filter((line) => line !== null).map((line) => <Note key={line}>{line}</Note>)}
      {children}
    </>
  );
  if (picture === undefined && action === undefined) {
    return <li aria-label={label ?? name} className={cn(ROW, "flex flex-col gap-1.5")}>{words}</li>;
  }
  return (
    <li aria-label={label ?? name} className={cn(ROW, "flex items-start gap-3")}>
      {picture !== undefined && (
        <span className="grid size-16 shrink-0 place-items-center overflow-hidden rounded-input bg-surface-sunken">
          {picture !== null && <img src={picture.src} alt={picture.alt} loading="lazy" className="size-full object-contain" />}
        </span>
      )}
      <div className="flex min-w-0 grow flex-col gap-0.5">{words}</div>
      {action !== undefined && <div className="shrink-0">{action}</div>}
    </li>
  );
}
