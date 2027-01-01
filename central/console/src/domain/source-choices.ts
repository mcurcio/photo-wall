import { sourceName } from "../sourceNames.js";

export interface SourceChoice {
  ref: string;
  name: string;
  /** The library connection its photos are of. */
  library: string;
}

/** The saved Photo sources of the shell's snapshot a Node can ask for itself: those with a query. */
export function sourceChoices(snapshot: object | null): SourceChoice[] {
  const rows = (snapshot as { media?: { sources?: { source_ref: string; query?: { connection_ref: string } | null }[] } } | null)?.media?.sources ?? [];
  return rows.flatMap((row) => (row.query == null ? []
    : [{ ref: row.source_ref, name: sourceName(row), library: row.query.connection_ref }]));
}
