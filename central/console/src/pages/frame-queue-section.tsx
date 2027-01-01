import { useCallback, useEffect, useRef, useState } from "react";

import { FrameQueue, type FrameQueueProps, type PhotosRead, type QueueAsks } from "../domain/frame-queue";
import { backToNormal, editQueue, type QueueAnswer, readFrameQueues, showSource, skipInQueue } from "../domain/frame-queue-api";
import { refusedWords, unanswered } from "../domain/frame-queue-words";
import { sourceChoices } from "../domain/source-choices";
import type { PoolItem, SourcePoolViewData } from "../domain/source-pool-view";
import { sourcePool } from "../photoSourcesApi.js";
import { usePolledRead } from "../polledRead.js";

const CADENCE_MS = 5000;

type Read = Pick<FrameQueueProps, "view" | "failed">;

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
    if (!answer.ok) return { view: previous.view, failed: "central" };
    // A Node that misses one question keeps what it last said on the page, and what is open over it.
    if (answer.data.state === "not-reached" && previous.view?.state === "answered") return { view: previous.view, failed: "node" };
    return { view: answer.data, failed: null };
  }, [frameId]);
  const { value: { view, failed }, refresh } = usePolledRead(load, { cadenceMs: CADENCE_MS, initial: { view: null, failed: null } as Read });
  // The last request nobody answered. Asked again, it goes under the same name, which the Node takes once.
  const open = useRef<{ asked: string; request: string } | null>(null);
  const ask = async (not: string, body: object, send: (request: string) => Promise<QueueAnswer<unknown>>): Promise<string | null> => {
    const asked = JSON.stringify([not, body]);
    const request = open.current?.asked === asked ? open.current.request : crypto.randomUUID();
    const came = await send(request);
    open.current = !came.ok && unanswered(came.error) ? { asked, request } : null;
    await refresh();
    return came.ok ? null : refusedWords(not, came.error);
  };
  const asks: QueueAsks = {
    skip: () => ask("Not skipped", {}, (request) => skipInQueue(frameId, { request })),
    backToNormal: () => ask("Not back to normal", {}, (request) => backToNormal(frameId, { request })),
    edit: (queue, changes, not) => ask(not, { queue: queue.id, changes },
      (request) => editQueue(frameId, { request, queue: queue.id, changes })),
    show: (source_ref, seconds, lasts) => ask("Not shown", { source_ref, seconds, lasts },
      (request) => showSource(frameId, { request, source_ref, seconds, lasts })),
  };
  return (
    <FrameQueue frameName={frameName} view={view} failed={failed} now={(snapshot as { readAt?: number } | null)?.readAt ?? null}
      sources={sourceChoices(snapshot).filter((source) => source.library === view?.library)} asks={asks} usePhotos={useSourcePhotos} />
  );
}
