import * as React from "react";

import type { Severity } from "../design/tokens";
import { Link } from "../ui/link";
import { Section } from "../ui/section";
import { StatusChip } from "../ui/status-chip";

export interface StatusRow {
  id: string;
  name: string;
  /** The name's link. */
  href: string;
  chip: { severity: Severity; label: string };
  /** "since 21:04" */
  since?: string;
  /** "won't show at 07:00" */
  note?: string;
  /** The one way on: a link, or muted text. */
  way: React.ReactNode;
}

export interface StatusRowsProps {
  title: string;
  rows: readonly StatusRow[];
  /** The last row left while it held the focus: the host says where the focus goes. */
  onEmptied?: () => void;
}

/**
 * StatusRows (design language §4): things that need a look, one row each: its name, its state, since
 * when, and one way on; no cause, no button. It knows no word and orders nothing: the host gives both.
 * No rows: it draws nothing. Rows come and go by themselves, so when the focused one leaves, the focus goes to the
 * heading, or with the last row to the host (`onEmptied`): keep it mounted while there are none.
 */
export function StatusRows({ title, rows, onEmptied }: StatusRowsProps): React.JSX.Element | null {
  const heading = React.useId();
  const focused = React.useRef<string | null>(null);
  React.useEffect(() => {
    const id = focused.current;
    if (id === null || rows.some((row) => row.id === id)) return;
    focused.current = null;
    // The focus has gone on by itself: leave it there.
    if (document.activeElement !== null && document.activeElement !== document.body) return;
    if (rows.length === 0) onEmptied?.();
    else document.getElementById(heading)?.focus({ preventScroll: true });
  }, [rows, heading, onEmptied]);
  if (rows.length === 0) return null;
  return (
    <div className="@container min-w-0">
      <Section title={title} heading="name" frame="plain" anchor={heading}>
        <ul aria-label={title} className="m-0 flex list-none flex-col p-0">
          {rows.map((row) => (
            <li key={row.id} onFocus={() => { focused.current = row.id; }} onBlur={() => { focused.current = null; }}
              className="flex min-w-0 flex-wrap items-center justify-between gap-x-4 border-t border-line py-2 text-sm first:border-t-0">
              <div className="flex min-w-0 flex-1 basis-48 flex-wrap items-center gap-x-3 gap-y-1">
                <span className="min-w-0 text-base font-medium wrap-anywhere narrow:basis-full">
                  <Link href={row.href} alone>{row.name}</Link>
                </span>
                <StatusChip severity={row.chip.severity}>{row.chip.label}</StatusChip>
                {row.since !== undefined && <span className="text-muted">{row.since}</span>}
                {row.note !== undefined && <span className="text-text">{row.note}</span>}
              </div>
              <div className="shrink-0">{row.way}</div>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
