import { useEffect, useSyncExternalStore } from "react";

import type { MosaicPhoto } from "../patterns/media-card";
import { sourcePool } from "../photoSourcesApi.js";
import { mosaicOf, type ServedSource } from "./source-card";
import type { SourcePoolViewData } from "./source-pool-view";

/** One Photo source's first photos: what was read, and the check it was read at. */
interface Held { photos: readonly MosaicPhoto[] | null; readAt: number | null | undefined; reading: boolean }

export type SourcePhotos = (sourceRef: string) => readonly MosaicPhoto[] | null;

// One home for the lists of Scenes: Now, Scenes and Schedule stay mounted together and show the same Sources.
// A Source's own card reads its counts as well, at its own pace (source-card.tsx `useSourceSummary`).
let held: ReadonlyMap<string, Held> = new Map();
const listeners = new Set<() => void>();

function hold(ref: string, change: Partial<Held>) {
  const before = held.get(ref) ?? { photos: null, readAt: undefined, reading: false };
  held = new Map(held).set(ref, { ...before, ...change });
  for (const listener of listeners) listener();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

/** A check's moment: it moves when a check ends, never while one reads on. */
function checkedAt(source: ServedSource | undefined): number | null {
  const check = source?.check;
  if (check == null || check.state === "never_checked") return null;
  return check.state === "complete" ? check.at : check.last_complete_at;
}

/** Read `ref` unless what is held was read at this check, or a read of it is under way. */
async function ensure(ref: string, moment: number | null) {
  const now = held.get(ref);
  if (now?.reading || (now !== undefined && now.readAt === moment)) return;
  hold(ref, { reading: true });
  // A read that failed keeps the photos held and leaves its check unread, so the next snapshot asks again.
  let change: Partial<Held> = {};
  try {
    const read = (await sourcePool(ref)) as { ok: boolean; pool?: SourcePoolViewData };
    if (read.ok && read.pool) change = { photos: mosaicOf(read.pool.items), readAt: moment };
  } finally {
    hold(ref, { ...change, reading: false });
  }
}

/**
 * The first photos of each of `refs`, read once for every list that shows them, again when a check of the
 * Source completes, and after a read that failed with the next snapshot (`sources` is new with each): no timer.
 * Null while a Source's photos are not read, which is not the same as none.
 */
export function useSourcePhotos(refs: readonly string[], sources: readonly ServedSource[]): SourcePhotos {
  const photos = useSyncExternalStore(subscribe, () => held);
  const key = JSON.stringify(refs);
  useEffect(() => {
    for (const ref of JSON.parse(key) as string[]) {
      void ensure(ref, checkedAt(sources.find((source) => source.source_ref === ref)));
    }
  }, [key, sources]);
  return (ref) => photos.get(ref)?.photos ?? null;
}
