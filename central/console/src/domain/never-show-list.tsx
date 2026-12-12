import { useRef, useState } from "react";
import type * as React from "react";

import { CONSTANTS, type FramePlace, type NeverShowAdded, type NeverShowEntry } from "../generated/contract";
import { EmptyState } from "../patterns/entity-page";
import { MediaCard, MediaCardList, MediaCardListItem } from "../patterns/media-card";
import { ProblemCard } from "../patterns/problem-card";
import { sinceTime } from "../timeWords.js";
import { Button } from "../ui/button";
import { HeadingLevel } from "../ui/section";
import { Skeleton } from "../ui/skeleton";
import { Buttons, Stack } from "../ui/stack";
import { actorWords, NEVER_SHOW_UNDONE, neverShowToast, photoWords } from "./everyday-words";

/** A toast over a page: a key per toast (a new one replaces the one before), its words and its Undo. */
export interface Toast {
  key: string;
  message: string;
  onUndo?: () => void;
  onExpire: () => void;
  seconds: number;
}

/** How long "Back on the wall's photos." stays once Undo was pressed: the toast's last seconds. */
const UNDONE_SECONDS = 3;

/**
 * The toast after Never show (UX spec §3), for Home and the Frame page alike: "Hall: this photo won't show
 * again." with **Undo** for `NEVER_SHOW_UNDO_SECONDS`, or, where the photo is kept until its Scene ends there,
 * that it stays; Undo takes the entry off the list (the photo returns to the pool, not to the Frame) and the
 * toast says so for its last seconds. One toast at a time: a second Never show ends the first one's time.
 */
export function useNeverShowToast({ undo, places, onChanged }: {
  undo: (entryId: string) => Promise<{ ok: true } | { ok: false; error: string }>;
  places: readonly FramePlace[];
  onChanged: () => void;
}): { toast: Toast | null; shown: (added: NeverShowAdded, frame: string) => void } {
  const [toast, setToast] = useState<Toast | null>(null);
  const ended = (key: string) => () => setToast((current) => (current?.key === key ? null : current));
  const shown = (added: NeverShowAdded, frame: string) => {
    const key = added.entry.entry_id;
    const kept = places.find((place) => (added.stays_on ?? []).includes(place.frame_id));
    const undone = async () => {
      const answer = await undo(key);
      setToast(answer.ok || answer.error === "not_listed"
        ? { key: `${key}:undone`, message: NEVER_SHOW_UNDONE, onExpire: ended(`${key}:undone`), seconds: UNDONE_SECONDS }
        : null);
      onChanged();
    };
    setToast({
      key, message: neverShowToast(kept?.name ?? frame, kept === undefined ? null : (kept.playing?.name ?? "its Scene")),
      onUndo: () => void undone(), onExpire: ended(key), seconds: CONSTANTS.NEVER_SHOW_UNDO_SECONDS,
    });
  };
  return { toast, shown };
}

/** The Never show list as the page has it: being read, not read, or read (with since when it is not current). */
export type NeverShowRead =
  | { kind: "loading" }
  | { kind: "error" }
  | { kind: "ready"; entries: readonly NeverShowEntry[]; staleSince: number | null };

export interface NeverShowListProps {
  read: NeverShowRead;
  /** Central's time of the read, for "Added Tue 21:04". */
  now: number | null;
  /** Show again on one entry (optimistic: the page takes it out of `read` at once). */
  onShowAgain: (entry: NeverShowEntry) => void;
  /** An entry whose Show again Central refused, back in place, and why in words. */
  refused?: Readonly<Record<string, string>>;
  /** Show again on an entry whose first press was refused. */
  onRetry?: (entry: NeverShowEntry) => void;
  /** A photo's thumbnail address: Central's own (the default); the catalogue draws its own. */
  thumbnail?: (assetId: string) => string;
  /** The page's heading: the focus goes there when the last card leaves. */
  headingRef?: React.RefObject<HTMLHeadingElement | null>;
}

/** Central's same-origin thumbnail of a photo of the library (central/library_routes.py): never Immich's. */
const centralThumbnail = (assetId: string) => `/v1/operator/library/thumbnails/${encodeURIComponent(assetId)}`;

/**
 * The Never show list (UX spec §4, settings catalogue #71): every photo a person chose never to show again,
 * newest first, each a card with the photo drawn whole, who added it and when, and **Show again**. A photo
 * the library no longer has keeps its card, its well saying so. When a card leaves, the focus goes to the next
 * card's Show again, or with the last one to the list's heading.
 */
export function NeverShowList({
  read, now, onShowAgain, refused = {}, onRetry, thumbnail = centralThumbnail, headingRef,
}: NeverShowListProps) {
  const buttons = useRef(new Map<string, HTMLElement | null>());
  if (read.kind === "loading") {
    return (
      <Stack label="Reading the Never show list">
        <Skeleton shape="block" />
        <Skeleton shape="block" />
        <Skeleton shape="block" />
      </Stack>
    );
  }
  if (read.kind === "error") {
    return (
      <ProblemCard scope="central" verdict={{ severity: "unknown", label: "Can't tell", receipt: null }}
        what="Central did not answer, so the list can't be read." doing="Photo Wall keeps trying." />
    );
  }
  if (read.entries.length === 0) {
    return (
      <EmptyState>{"No photo is on the Never show list. Choose Never show this photo in a Frame's menu on Home."}</EmptyState>
    );
  }
  const press = (entry: NeverShowEntry, index: number) => {
    const next = read.entries[index + 1] ?? null;
    onShowAgain(entry);
    if (next !== null) buttons.current.get(next.entry_id)?.focus();
    else headingRef?.current?.focus();
  };
  return (
    // Each card's title is the level under the page's own heading.
    <HeadingLevel level={2}>
      <MediaCardList label="Photos on the Never show list">
        {read.entries.map((entry, index) => {
          const title = photoWords(entry.kind, entry.taken_at);
          const problem = refused[entry.entry_id];
          return (
            <MediaCardListItem key={entry.entry_id}>
              <MediaCard title={title}
                mosaic={entry.asset_id === null ? [] : [{ key: entry.asset_id, src: thumbnail(entry.asset_id), alt: title }]}
                emptyText="Deleted in Immich"
                line={`Added ${sinceTime(entry.listed_at, now ?? undefined)} by ${actorWords(entry.by, entry.by_name)}`}
                footer={(
                  <Stack>
                    {problem !== undefined && (
                      <ProblemCard scope="action" variant="inline" live
                        verdict={{ severity: "notice", label: "Not changed", receipt: null }} what={problem} doing={null}
                        action={onRetry === undefined ? undefined : { label: "Try again", onAction: () => onRetry(entry) }} />
                    )}
                    <Buttons>
                      <Button ref={(element) => { buttons.current.set(entry.entry_id, element); }}
                        aria-label={`Show again: ${title.charAt(0).toLowerCase()}${title.slice(1)}`}
                        onClick={() => press(entry, index)}>
                        Show again
                      </Button>
                    </Buttons>
                  </Stack>
                )} />
            </MediaCardListItem>
          );
        })}
      </MediaCardList>
    </HeadingLevel>
  );
}
