import { useCallback, useEffect, useRef, useState } from "react";

import { photoWords, refusalWords } from "../domain/everyday-words";
import { NeverShowList, type NeverShowRead, type Toast } from "../domain/never-show-list";
import { CONSTANTS, type NeverShowAdded, type NeverShowEntry, type NeverShowListView } from "../generated/contract";
import { EntityHeader } from "../patterns/entity-header";
import { EntityPage } from "../patterns/entity-page";
import { Note } from "../patterns/fact-row";
import { UndoToast } from "../patterns/undo-toast";
import { instantWords } from "../timeWords.js";

type Answer<K extends string, T> = ({ ok: true } & Record<K, T>) | { ok: false; error: string };

/** The list's reads and writes (homeCommands.js): each the wall actions' own route. */
export interface NeverShowCommands {
  readNeverShow: () => Promise<Answer<"list", NeverShowListView>>;
  showAgain: (entryId: string) => Promise<{ ok: true } | { ok: false; error: string }>;
  /** Undo after Show again: the photo goes back on the list. */
  neverShow: (assetId: string, requestId: string) => Promise<Answer<"added", NeverShowAdded>>;
}

export interface NeverShowPageProps {
  commands: NeverShowCommands;
  /** Central's time of the snapshot's read, for "Added Tue 21:04". */
  now: number | null;
}

/**
 * Show › Never show list (`#/never-show`, T2; UX spec §4, settings catalogue #71): every photo a person chose
 * never to show again, with **Show again**. Read when shown and after each action: the list changes only by a
 * person's press, here or on a Frame, so it has no cadence of its own. Show again is optimistic (Central alone
 * decides the list, design language §5): the card leaves at once with **Undo** for
 * `NEVER_SHOW_UNDO_SECONDS`; refused, it comes back in place and says so. A photo is added from a Frame, never
 * here.
 */
export function NeverShowPage({ commands, now }: NeverShowPageProps) {
  const [read, setRead] = useState<NeverShowRead>({ kind: "loading" });
  const [readAt, setReadAt] = useState<number | null>(null);
  const [gone, setGone] = useState<ReadonlySet<string>>(new Set());
  const [refused, setRefused] = useState<Readonly<Record<string, string>>>({});
  const [toast, setToast] = useState<Toast | null>(null);
  const heading = useRef<HTMLHeadingElement | null>(null);

  const reread = useCallback(async () => {
    const answer = await commands.readNeverShow();
    if (answer.ok) {
      setRead({ kind: "ready", entries: answer.list.entries ?? [], staleSince: null });
      setReadAt(now);
    } else {
      setRead((was) => (was.kind === "ready" ? { ...was, staleSince: was.staleSince ?? readAt ?? now } : { kind: "error" }));
    }
  }, [commands, now, readAt]);
  // Read once when shown (`reread` changes with every snapshot's time, which is no reason to read again).
  const shownOnce = useRef(false);
  useEffect(() => {
    if (shownOnce.current) return;
    shownOnce.current = true;
    void reread();
  }, [reread]);

  const showAgain = async (entry: NeverShowEntry) => {
    const title = photoWords(entry.kind, entry.taken_at);
    setGone((was) => new Set([...was, entry.entry_id]));
    setRefused((was) => Object.fromEntries(Object.entries(was).filter(([id]) => id !== entry.entry_id)));
    const answer = await commands.showAgain(entry.entry_id);
    if (!answer.ok && answer.error !== "not_listed") {
      setGone((was) => new Set([...was].filter((id) => id !== entry.entry_id)));
      setRefused((was) => ({ ...was, [entry.entry_id]: refusalWords(answer.error, { action: "show-again", frame: title }) }));
      setToast(null);
      return;
    }
    const undo = entry.asset_id === null ? undefined : async () => {
      setToast(null);
      await commands.neverShow(entry.asset_id as string, crypto.randomUUID());
      await reread();
      setGone((was) => new Set([...was].filter((id) => id !== entry.entry_id)));
    };
    setToast({
      key: entry.entry_id, message: `${title} can show again.`,
      onUndo: undo === undefined ? undefined : () => void undo(),
      onExpire: () => setToast((shown) => (shown?.key === entry.entry_id ? null : shown)),
      seconds: CONSTANTS.NEVER_SHOW_UNDO_SECONDS,
    });
    void reread();
  };

  const shown: NeverShowRead = read.kind === "ready"
    ? { ...read, entries: read.entries.filter((entry) => !gone.has(entry.entry_id)) } : read;
  const stale = read.kind === "ready" && read.staleSince !== null ? `Can't tell since ${instantWords(read.staleSince, now)}` : null;
  return (
    <EntityPage header={(
      <EntityHeader title="Never show list" level={1} headingRef={heading}>
        <Note>
          {"Photos you chose never to show again. They stay in your photo library; only the wall skips them."}
          {stale !== null && ` · ${stale}`}
        </Note>
      </EntityHeader>
    )}>
      <NeverShowList read={shown} now={now} onShowAgain={(entry) => void showAgain(entry)} refused={refused}
        onRetry={(entry) => void showAgain(entry)} headingRef={heading} />
      {toast !== null && (
        <UndoToast key={toast.key} message={toast.message} onUndo={toast.onUndo} onExpire={toast.onExpire} seconds={toast.seconds} />
      )}
    </EntityPage>
  );
}
