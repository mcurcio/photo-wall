import type * as React from "react";

/** SrOnly: words for a screen reader alone, after the visible ones: what a link is about where several on
 * one page read the same ("Find the cause", then ": Kitchen"). */
export function SrOnly({ children }: { children: React.ReactNode }) {
  return <span className="sr-only">{children}</span>;
}
