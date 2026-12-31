import type { LogEntryView } from "../../generated/contract";
import type { Verdict } from "../../patterns/health-badge";

const VERDICTS: Record<LogEntryView["kind"], Pick<Verdict, "severity" | "label">> = {
  error: { severity: "alarm", label: "Error" },
  warning: { severity: "notice", label: "Warning" },
  information: { severity: "ok", label: "Information" },
  missing: { severity: "unknown", label: "Missing" },
};

export const lineVerdict = ({ kind, repeated }: LogEntryView): Verdict =>
  ({ ...VERDICTS[kind], receipt: repeated > 1 ? `${repeated} times` : null });

/** The entries of one start of the Node, in the order given. */
export interface LogStart {
  /** Whether it is the newest start held. */
  newest: boolean;
  entries: LogEntryView[];
}

/** Entries, newest first, by the start they are from. One of no known start stays with those around it. */
export function byStart(entries: readonly LogEntryView[]): LogStart[] {
  const starts: LogStart[] = [];
  let boot: string | null = null;
  for (const entry of entries) {
    const last = starts.at(-1);
    if (last === undefined || (entry.boot !== null && boot !== null && entry.boot !== boot)) {
      starts.push({ newest: starts.length === 0, entries: [entry] });
    } else {
      last.entries.push(entry);
    }
    boot = entry.boot ?? boot;
  }
  return starts;
}
