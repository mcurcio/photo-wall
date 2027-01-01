import { useCallback, useEffect, useState } from "react";

import { FrameQueue, type PhotosRead, type QueueAsks } from "../domain/frame-queue";
import { backToNormal, editQueue, type QueueAnswer, readFrameQueues, showSource, skipInQueue } from "../domain/frame-queue-api";
import { refusedWords } from "../domain/frame-queue-words";
import { sourceChoices } from "../domain/source-choices";
import type { PoolItem, SourcePoolViewData } from "../domain/source-pool-view";
import type { FrameQueues } from "../generated/contract";
import { sourcePool } from "../photoSourcesApi.js";
import { usePolledRead } from "../polledRead.js";

const CADENCE_MS = 5000;

type Read = { view: FrameQueues | null; failed: boolean };

/** One Photo source's photos, a page at a time, for the sheet they are picked from. A video is not offered: a queue
 * holds photos only. */
function useSourcePhotos(sourceRef: string | null): PhotosRead {
  const [read, setRead] = useState<{ ref: string | null; photos: PoolItem[] | null; next: string | null; failed: boolean }>(
    { ref: null, photos: null, next: null, failed: false });
  const [busy, setBusy] = useState(false);
  const more = useCallback(async (ref: string, after: string | null) => {
    setBusy(true);
    const answer = (await sourcePool(ref, after as never)) as { ok: boolean; pool?: SourcePoolViewData };
    setBusy(false);
    setRead((before) => {
      if (before.ref !== ref) return before;                     // another Photo source was chosen meanwhile
      if (!answer.ok || answer.pool === undefined) return { ...before, failed: true };
      const known = new Set((before.photos ?? []).map((photo) => photo.asset_id));
      const found = answer.pool.items.filter((photo) => photo.kind === "image" && !known.has(photo.asset_id));
      return { ref, photos: [...(before.photos ?? []), ...found], next: answer.pool.next, failed: false };
    });
  }, []);
  useEffect(() => {
    setRead({ ref: sourceRef, photos: null, next: null, failed: false });
    if (sourceRef !== null) void more(sourceRef, null);
  }, [sourceRef, more]);
  const { photos, next, failed } = read;
  return { photos, failed, busy, onMore: sourceRef === null || next === null ? undefined : () => void more(sourceRef, next) };
}

/** A Frame's queue (decision 0067), asked of its Node while the tab is shown, and read again after each change. */
export function FrameQueueSection({ frameId, frameName, snapshot }: { frameId: string; frameName: string; snapshot: object | null }) {
  const load = useCallback(async (previous: Read): Promise<Read> => {
    const answer = await readFrameQueues(frameId);
    return answer.ok ? { view: answer.data, failed: false } : { view: previous.view, failed: true };
  }, [frameId]);
  const { value: { view, failed }, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, initial: { view: null, failed: false } as Read });
  const done = async (answer: Promise<QueueAnswer<unknown>>, not: string): Promise<string | null> => {
    const came = await answer;
    await refresh();
    return came.ok ? null : refusedWords(not, came.error);
  };
  const asks: QueueAsks = {
    skip: () => done(skipInQueue(frameId), "Not skipped"),
    backToNormal: () => done(backToNormal(frameId), "Not back to normal"),
    edit: (queue, changes, not) => done(editQueue(frameId, { queue: queue.id, changes }), not),
    show: (source_ref, seconds, lasts) => done(showSource(frameId, { source_ref, seconds, lasts }), "Not shown"),
  };
  return (
    <FrameQueue frameName={frameName} view={view} failed={failed} now={(snapshot as { readAt?: number } | null)?.readAt ?? null}
      sources={sourceChoices(snapshot)} asks={asks} usePhotos={useSourcePhotos} />
  );
}
