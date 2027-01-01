import { sourceName } from "../sourceNames.js";

export interface SourceChoice {
  ref: string;
  name: string;
}

/** The saved Photo sources of the shell's snapshot a Node can ask for itself: those with a query. */
export function sourceChoices(snapshot: object | null): SourceChoice[] {
  const rows = (snapshot as { media?: { sources?: { source_ref: string; query?: object | null }[] } } | null)?.media?.sources ?? [];
  return rows.filter((row) => row.query != null).map((row) => ({ ref: row.source_ref, name: sourceName(row) }));
}
