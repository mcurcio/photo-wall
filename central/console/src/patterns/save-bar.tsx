import type * as React from "react";

import { cn } from "../ui/cn";

export interface SaveBarProps {
  /** Its accessible name ("Source actions"). */
  label: string;
  /** Something is there to save: the bar then stays in view while the page scrolls. With nothing to save
   * it stands where it is written and covers nothing. */
  pending: boolean;
  /** Save first, then the rest (Discard). */
  children: React.ReactNode;
  /** A line beside the buttons: why Save was refused, or a receipt. */
  message?: React.ReactNode;
}

/**
 * SaveBar (design language §4, the Save model's bar): an editor's Save and Discard, kept at the
 * bottom of the view while there is something to save, so Save is never below a long preview.
 */
export function SaveBar({ label, pending, children, message }: SaveBarProps) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn(
        "flex min-w-0 flex-wrap items-center gap-3 border-t border-line px-1 py-3",
        pending && "sticky bottom-tabs z-10 bg-surface",
      )}
    >
      {children}
      {message ? <div className="min-w-0 text-sm text-muted">{message}</div> : null}
    </div>
  );
}
