import { cva } from "class-variance-authority";
import type * as React from "react";

import type { Severity, TruthKind } from "../design/tokens";
import { cn } from "../ui/cn";
import { useHeadingTag } from "../ui/section";
import { severityBand } from "../ui/severity";

/** A fact's tone per truth kind: a `cva`, so the colour lint (eslint.config.js) reads it. */
const truthTone = cva("", {
  variants: {
    tone: {
      set: "text-truth-set",
      reported: "text-truth-reported",
      claimed: "text-truth-claimed",
      derived: "text-truth-derived",
      planned: "text-truth-planned",
      unknown: "text-truth-unknown",
    },
  },
});

export interface FactRowProps {
  /** The fact's name; with none the line stands alone. */
  label?: string;
  /** Its truth kind, carried as a tone so an unknown reads differently at a glance. */
  tone: TruthKind;
  /** The judge's band for this line, if any (`data-band`); never decided here. */
  band?: Severity | null;
  /** The fact in its model's one wording. */
  children: React.ReactNode;
}

/** FactRow: one labelled fact line in its truth kind's tone. */
export function FactRow({ label, tone, band = null, children }: FactRowProps) {
  return (
    <p
      data-truth={tone}
      data-band={band ?? "none"}
      className={cn("m-0 mt-0.5 min-w-0 text-sm wrap-anywhere", truthTone({ tone }), band && severityBand({ severity: band }))}
    >
      {label ? <span className="text-muted">{`${label}: `}</span> : null}
      {children}
    </p>
  );
}

export interface FactGroupProps {
  /** The group's heading and its accessible name. */
  title: string;
  children: React.ReactNode;
}

/** FactGroup: a named group of fact lines inside a section; its heading one level below the
 *  section's (ui/section `useHeadingTag`). */
export function FactGroup({ title, children }: FactGroupProps) {
  const Heading = useHeadingTag(4);
  return (
    <div role="group" aria-label={title} className="mt-3 min-w-0">
      <Heading className="m-0 mb-1 text-sm font-medium text-label">{title}</Heading>
      {children}
    </div>
  );
}

/** Note: a plain line beside a page's facts (a read time, a read that failed); `live` reads it
 * out when it changes (a status line). */
export function Note({ children, live = false }: { children: React.ReactNode; live?: boolean }) {
  return <p role={live ? "status" : undefined} className="m-0 mt-1 text-sm text-muted wrap-anywhere">{children}</p>;
}
