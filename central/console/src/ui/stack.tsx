import type * as React from "react";

interface GroupProps {
  /** With a label the container is a named group. */
  label?: string;
  children: React.ReactNode;
}

/** Inline: controls side by side (fields, or a set of buttons), wrapping on a narrow screen. */
export function Inline({ label, children }: GroupProps) {
  return (
    <div role={label ? "group" : undefined} aria-label={label} className="flex min-w-0 flex-wrap items-end gap-3">
      {children}
    </div>
  );
}

/** Buttons: what can be done here, side by side; on a phone one under the other, each the full width, so
 * a thumb finds it (design language §4, Phone). */
export function Buttons({ children }: { children: React.ReactNode }) {
  return <div className="flex min-w-0 flex-wrap gap-3 max-md:w-full max-md:flex-col">{children}</div>;
}

/** Stack: blocks one under the other, evenly spaced. */
export function Stack({ label, children }: GroupProps) {
  return (
    <div role={label ? "group" : undefined} aria-label={label} className="flex min-w-0 flex-col gap-3">
      {children}
    </div>
  );
}
