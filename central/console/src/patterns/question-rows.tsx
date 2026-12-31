import * as React from "react";

import type { Severity } from "../design/tokens";
import { cn } from "../ui/cn";
import { Link } from "../ui/link";
import { Section } from "../ui/section";
import { StatusChip } from "../ui/status-chip";

/** A question a row answers in place. */
export interface RowQuestion {
  key: string;
  /** What its button shows: "Why?" */
  label: string;
  /** The button's accessible name, which says what it is asked of: "Why? Fireplace". */
  name: string;
  /** The answer; drawn only while it is open, so what it reads is read on demand. */
  answer: () => React.ReactNode;
}

export interface QuestionRow {
  id: string;
  name: string;
  /** The name's link. */
  href: string;
  chip: { severity: Severity; label: string };
  /** What it does now, in one line: "Evenings · until 23:00". */
  line?: string | null;
  questions: readonly RowQuestion[];
}

export interface QuestionRowsProps {
  title: string;
  rows: readonly QuestionRow[];
  /** Said when there is no row. */
  empty: string;
}

const TOGGLE = cn(
  "group/ask inline-flex cursor-pointer items-center gap-1.5 border-0 bg-transparent p-0 font-sans text-sm text-accent",
  "max-md:min-h-11",
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
);

/**
 * QuestionRows (design language §4): things that are fine or not, one row each: name, state, what it does
 * now, and the questions a person has about it, each answered in place (a WAI-ARIA disclosure). Which
 * answers are open is kept while the list is mounted; a closed one draws, and reads, nothing.
 */
export function QuestionRows({ title, rows, empty }: QuestionRowsProps) {
  const base = React.useId();
  const [open, setOpen] = React.useState<ReadonlySet<string>>(new Set());
  const toggle = (key: string) => setOpen((before) => {
    const next = new Set(before);
    if (!next.delete(key)) next.add(key);
    return next;
  });
  return (
    <Section title={title} heading="name" frame="plain">
      {rows.length === 0 ? <p className="m-0 text-sm text-muted">{empty}</p> : (
        <ul aria-label={title} className="m-0 flex list-none flex-col p-0">
          {rows.map((row) => {
            const asked = row.questions.map((question) => ({
              ...question, id: `${base}-${row.id}-${question.key}`, shown: open.has(`${row.id}:${question.key}`),
            }));
            return (
              <li key={row.id} className="min-w-0 border-t border-line py-2 text-sm first:border-t-0">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-6">
                  <div className="flex min-w-0 flex-1 basis-60 flex-col">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-3">
                      <span className="min-w-0 text-base font-medium wrap-anywhere">
                        <Link href={row.href} alone>{row.name}</Link>
                      </span>
                      <StatusChip severity={row.chip.severity}>{row.chip.label}</StatusChip>
                    </div>
                    {row.line ? <span className="wrap-anywhere text-muted">{row.line}</span> : null}
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center gap-x-6">
                    {asked.map((question) => (
                      <button key={question.key} type="button" aria-label={question.name} aria-expanded={question.shown}
                        aria-controls={question.id} className={TOGGLE} onClick={() => toggle(`${row.id}:${question.key}`)}>
                        <span aria-hidden="true" className="transition-transform group-aria-expanded/ask:rotate-90">▸</span>
                        {question.label}
                      </button>
                    ))}
                  </div>
                </div>
                {asked.map((question) => (
                  <div key={question.key} id={question.id} hidden={!question.shown}
                    className="my-2 min-w-0 border-l-2 border-line pl-4 wrap-anywhere">
                    {question.shown ? question.answer() : null}
                  </div>
                ))}
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}
