import type * as React from "react";

import { cn } from "../ui/cn";

export interface EntityPageProps {
  /** The page's EntityHeader. */
  header: React.ReactNode;
  /** Its Sections, in order. */
  children: React.ReactNode;
}

/** EntityPage: one entity's page, its header above its sections. */
export function EntityPage({ header, children }: EntityPageProps) {
  return (
    <div className="flex min-w-0 flex-col gap-4">
      {header}
      {children}
    </div>
  );
}

/**
 * PageEnd: what ends a page whose last parts can be landed on. With `room` it is at least a screen
 * high, so its first heading can reach the top of the window however little follows it.
 */
export function PageEnd({ room, children }: { room: boolean; children: React.ReactNode }) {
  return <div className={cn("flex min-w-0 flex-col gap-4", room && "min-h-screen")}>{children}</div>;
}

/** EmptyState: a page or section with nothing to show, and why. */
export function EmptyState({ children }: { children: React.ReactNode }) {
  return <p className="m-0 text-sm text-muted">{children}</p>;
}
