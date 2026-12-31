import { useCallback, useEffect, useRef, useState } from "react";

import { logFile, type LogFilter, readNodeLog } from "../domain/node-log/api";
import { NodeLog } from "../domain/node-log/node-log";
import type { LogEntryView } from "../generated/contract";
import { dateTime } from "../timeWords.js";
import { Disclosure } from "../ui/disclosure";
import { Section } from "../ui/section";

/** A Node's log on its page, closed until asked for: nothing is read before it is opened. */
export function NodeLogSection({ deviceId }: { deviceId: string }) {
  return (
    <Section title="Log" frame="plain">
      <Disclosure summary="What this Node logged"><OpenLog deviceId={deviceId} /></Disclosure>
    </Section>
  );
}

interface Shown {
  entries: LogEntryView[] | null;
  older: number | null;
  kept: boolean;
}

const NOTHING: Shown = { entries: null, older: null, kept: false };

function OpenLog({ deviceId }: { deviceId: string }) {
  const [filter, setFilter] = useState<LogFilter>({ problems: false, find: "" });
  const [shown, setShown] = useState<Shown>(NOTHING);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The newest read wins: an answer to an earlier filter is dropped.
  const asked = useRef(0);
  const read = useCallback(async (wanted: LogFilter, before: number | null) => {
    const mine = ++asked.current;
    setBusy(true);
    const answer = await readNodeLog(deviceId, wanted, before);
    if (mine !== asked.current) return;
    setBusy(false);
    setProblem(answer.ok ? null : "The log could not be read. Try Read again.");
    if (!answer.ok) return;
    const { entries, older, kept } = answer.log;
    setShown((last) => ({ entries: before === null ? entries : [...(last.entries ?? []), ...entries], older, kept }));
  }, [deviceId]);
  useEffect(() => {
    void read({ problems: false, find: "" }, null);
    return () => { asked.current += 1; };
  }, [read]);
  const { entries, older, kept } = shown;
  return (
    <NodeLog entries={entries} kept={kept} filter={filter} problem={problem} busy={busy} file={logFile(deviceId)}
      when={(at) => dateTime(at)}
      onFilter={(next) => {
        setFilter(next);
        setShown((last) => ({ ...last, entries: null }));
        void read(next, null);
      }}
      onReadAgain={() => void read(filter, null)} onOlder={older === null ? null : () => void read(filter, older)} />
  );
}
