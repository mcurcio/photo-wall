import type * as React from "react";

import { cn } from "./cn";

export interface LinkProps {
  href: string;
  children: React.ReactNode;
  /** It leads to another page: a trailing "›", read by the eye only (its name stays the words). */
  onward?: boolean;
  /** It stands alone, not in a sentence: on a phone it is a thumb's target. */
  alone?: boolean;
}

/** Link (design language §4): text that goes somewhere, in the accent (you can act here). */
export function Link({ href, children, onward = false, alone = false }: LinkProps) {
  return (
    <a
      href={href}
      className={cn(
        "text-accent",
        alone && "narrow:inline-flex narrow:min-h-11 narrow:items-center",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
      )}
    >
      {children}
      {onward && <span aria-hidden="true" className={cn(alone && "whitespace-pre")}>{" ›"}</span>}
    </a>
  );
}
