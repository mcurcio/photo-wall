import { useCallback, useEffect, useState } from "react";

import { OwnShow, type OwnShowSaving, type SourceChoice } from "../domain/own-show";
import { readOwnShow, saveOwnShow } from "../domain/own-show-api";
import type { OwnShowChoice, OwnShowView } from "../generated/contract";
import { Note } from "../patterns/fact-row";
import { usePolledRead } from "../polledRead.js";
import { sourceName } from "../sourceNames.js";
import { Section } from "../ui/section";

const CADENCE_MS = 5000;

const REFUSED: Readonly<Record<string, string>> = {
  unreachable: "Central did not answer.",
  "unknown-node": "Central does not know this Node any more.",
  "unknown-source": "that Photo source was changed or removed. Choose again.",
};

/** The saved Photo sources of the shell's snapshot, those with a query a Node can ask. */
function sourcesOf(snapshot: object | null): SourceChoice[] {
  const rows = (snapshot as { media?: { sources?: { source_ref: string; query?: object | null }[] } } | null)?.media?.sources ?? [];
  return rows.filter((row) => row.query != null).map((row) => ({ ref: row.source_ref, name: sourceName(row) }));
}

const same = (a: OwnShowChoice | null, b: OwnShowChoice | null): boolean =>
  a?.source_ref === b?.source_ref && a?.seconds === b?.seconds;

type Read = { view: OwnShowView | null; failed: boolean };

/** The Node's own show (decision 0063), read while its page is shown and saved on change. */
export function OwnShowSection({ deviceId, snapshot, feeding }: { deviceId: string; snapshot: object | null; feeding: boolean }) {
  const load = useCallback(async (previous: Read): Promise<Read> => {
    const answer = await readOwnShow(deviceId);
    return answer.ok ? { view: answer.view, failed: false } : { view: previous.view, failed: true };
  }, [deviceId]);
  const { value: { view, failed }, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, initial: { view: null, failed: false } as Read });
  const [saving, setSaving] = useState<OwnShowSaving>(null);
  // The change on its way, shown at once and until a read carries it: undefined while there is none.
  const [sent, setSent] = useState<OwnShowChoice | null | undefined>(undefined);
  useEffect(() => {
    if (view !== null && sent !== undefined && same(view.choice, sent)) setSent(undefined);
  }, [view, sent]);
  const change = async (choice: OwnShowChoice | null, label: string) => {
    setSent(choice);
    setSaving({ label, state: "saving" });
    const answer = await saveOwnShow(deviceId, choice);
    if (!answer.ok) setSent(undefined);
    setSaving(answer.ok ? { label, state: "saved" }
      : { label, state: "error", error: REFUSED[answer.error] ?? `Central's answer: ${answer.error}` });
    void refresh();
  };
  return (
    <Section title="Own show" frame="plain">
      {failed && <Note>{view === null ? "Central did not answer." : "Central did not answer: this is as last read."}</Note>}
      {view !== null && (
        <OwnShow view={sent === undefined ? view : { ...view, choice: sent }} sources={sourcesOf(snapshot)} feeding={feeding}
          saving={saving} onChange={(choice, label) => void change(choice, label)} />
      )}
    </Section>
  );
}
