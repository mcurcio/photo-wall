import { useState } from "react";

import type { LogEntryView } from "../../generated/contract";
import { type EntityColumn, type EntityGroup, EntityList } from "../../patterns/entity-list";
import { EmptyState } from "../../patterns/entity-page";
import { Note } from "../../patterns/fact-row";
import { HealthBadge } from "../../patterns/health-badge";
import { Button } from "../../ui/button";
import { Field, TextInput } from "../../ui/field";
import { Link } from "../../ui/link";
import { SegmentedControl } from "../../ui/segmented-control";
import { Inline, Stack } from "../../ui/stack";
import type { LogFilter } from "./api";
import { byStart, lineVerdict } from "./model";

export interface NodeLogProps {
  /** Newest first; null: not read yet. */
  entries: readonly LogEntryView[] | null;
  /** Central holds something of this Node's log, whatever the filter found. */
  kept: boolean;
  filter: LogFilter;
  /** The words of a read that failed. */
  problem: string | null;
  busy: boolean;
  /** Its time in words, by the Node's own clock. */
  when: (epochSeconds: number) => string;
  /** Where the text file is. */
  file: string;
  onFilter: (filter: LogFilter) => void;
  onReadAgain: () => void;
  /** Read older lines; null when there are none. */
  onOlder: (() => void) | null;
}

type Row = LogEntryView & { key: string; severity: ReturnType<typeof lineVerdict>["severity"] };

/** NodeLog: what one Node logged, newest first, by its starts (decision 0051). It filters nothing itself:
 * Central does, over everything it holds. */
export function NodeLog({ entries, kept, filter, problem, busy, when, file, onFilter, onReadAgain, onOlder }: NodeLogProps) {
  const [find, setFind] = useState(filter.find);
  const columns: EntityColumn<Row>[] = [
    { id: "at", header: "Time", rowHeader: true, cell: (row) => when(row.at) },
    { id: "kind", header: "Kind", card: "bare", cell: (row) => <HealthBadge verdict={lineVerdict(row)} /> },
    { id: "source", header: "Part", cell: (row) => row.source || "–" },
    { id: "text", header: "What it said", card: "bare", cell: (row) => row.text },
  ];
  let place = 0;
  const groups: EntityGroup<Row>[] = byStart(entries ?? []).map((start) => ({
    title: start.newest ? "Since its latest start" : `The start before, until ${when(start.entries[0]!.at)}`,
    rows: start.entries.map((entry) => ({ ...entry, key: String(place++), severity: lineVerdict(entry).severity })),
  }));
  const search = () => onFilter({ ...filter, find: find.trim() });
  return (
    <Stack>
      <Inline>
        <SegmentedControl label="Lines" value={filter.problems ? "problems" : "all"}
          onChange={(value) => onFilter({ find: find.trim(), problems: value === "problems" })}
          options={[{ value: "all", label: "Everything" }, { value: "problems", label: "Warnings and errors" }]} />
        <Field label="Find in the log">
          <TextInput type="search" value={find} onChange={setFind}
            onKeyDown={(event) => { if (event.key === "Enter") search(); }} />
        </Field>
        <Button disabled={busy} onClick={search}>Find</Button>
      </Inline>
      <EntityList label="Log lines" columns={columns} groups={groups} loading={entries === null && problem === null}
        notes={problem === null ? undefined : <Note live>{problem}</Note>}
        empty={problem !== null ? null : <EmptyState>{emptyWords(kept, onOlder !== null)}</EmptyState>} />
      <Inline>
        {onOlder !== null && <Button disabled={busy} onClick={onOlder}>{busy ? "Reading…" : "Show older"}</Button>}
        <Button variant="ghost" disabled={busy} onClick={onReadAgain}>Read again</Button>
        {kept && <Link href={file} alone>Save the whole log</Link>}
      </Inline>
      <Note>Central keeps a week. Times are by the Node’s own clock.</Note>
    </Stack>
  );
}

function emptyWords(kept: boolean, more: boolean): string {
  if (!kept) return "Nothing yet. A Node sends its log once it runs a version that can.";
  return more ? "Nothing found so far. Show older looks further back." : "Nothing found.";
}
