import { useState } from "react";

import type { HomeView, Override, OverrideKind } from "../generated/contract";
import { Note } from "../patterns/fact-row";
import { OverrideBanner } from "../patterns/override-banner";
import { ProblemCard } from "../patterns/problem-card";
import { Stack } from "../ui/stack";
import { refusalWords, retryable, type RefusedAction } from "./everyday-words";
import { framePlaces, overrideView } from "./frame-status";

/** What a press came back with. */
export type Sent = { ok: true } | { ok: false; error: string };

/** Each kind's one way back, as its owner's command: Resume schedule, Carry on, Back to normal. */
export type OverrideWays = Readonly<Partial<Record<OverrideKind, (override: Override) => Promise<Sent>>>>;

export interface OverrideBannersProps {
  /** Home's document: its overrides, and its Frames' names and statuses. */
  home: HomeView;
  /** Central's time of the read: every "until" is said from it. */
  now: number | null;
  /** The ways back this page offers; a kind with none is not drawn here. */
  ways: OverrideWays;
  /** A way back was pressed and answered: read Home again (the banner leaves when Central's document drops it). */
  onPressed?: () => void;
  /** Another press on the page is on its way: the ways back wait. */
  busy?: boolean;
}

/** What is said when a way back was not done. */
const NOT_DONE: Record<OverrideKind, string> = {
  "power-hold": "Not resumed",
  pause: "Not carried on",
  takeover: "Not back to normal",
};

/** Each kind's way back, as the press its refusal's words say (domain/everyday-words.ts `RefusedAction`). */
const WAY_BACK: Record<OverrideKind, RefusedAction> = {
  "power-hold": "resume",
  pause: "carry-on",
  takeover: "back-to-normal",
};

/**
 * What a person put over the schedule, one banner each (decision 0036; UX spec §5, §6): a display power hold
 * with **Resume schedule**, a pause with **Carry on**, a Show now with **Back to normal**, from Home's document,
 * in the order Central serves them. Home and the Now page draw the same banners from here. Each names its
 * Frames, who and until when, and has exactly one way back; while it is pressed it waits, and it leaves when
 * Central's document no longer holds it (events, never a timer). A refused way back is said under its banner,
 * with **Try again** where a new press is the fix.
 */
export function OverrideBanners({ home, now, ways, onPressed, busy = false }: OverrideBannersProps) {
  const [pressing, setPressing] = useState<string | null>(null);
  const [problems, setProblems] = useState<Readonly<Record<string, string>>>({});
  const places = framePlaces(home);
  const names = Object.fromEntries(places.map((place) => [place.frame_id, place.name]));
  const shown = home.overrides.filter((override) => ways[override.kind] !== undefined);
  if (shown.length === 0) return null;

  const press = async (override: Override) => {
    const way = ways[override.kind];
    if (way === undefined) return;
    setPressing(override.id);
    setProblems((was) => Object.fromEntries(Object.entries(was).filter(([id]) => id !== override.id)));
    const answer = await way(override);
    // A pause that already ended did what Carry on is for; nothing is said.
    if (!answer.ok && !(override.kind === "pause" && answer.error === "not_paused")) {
      setProblems((was) => ({ ...was, [override.id]: answer.error }));
    }
    setPressing(null);
    onPressed?.();
  };

  return (
    <>
      {shown.map((override) => {
        const view = overrideView(override, names, now, places);
        const error = problems[override.id];
        // Each banner is a region of its own name: its kind's, and with another of its kind beside it, its Frames.
        const alone = shown.filter((each) => each.kind === override.kind).length === 1;
        return (
          <Stack key={`${override.kind}:${override.id}`}>
            <OverrideBanner kind={view.kind} label={alone ? view.label : `${view.label}: ${view.frames}`} title={view.title}
              action={{ label: view.back, onAction: () => void press(override), busy: busy || pressing !== null }}>
              <Note>{view.frames}</Note>
            </OverrideBanner>
            {error !== undefined && (
              <ProblemCard scope="action" variant="inline" verdict={{ severity: "notice", label: NOT_DONE[override.kind], receipt: null }} live
                what={refusalWords(error, { action: WAY_BACK[override.kind], frame: view.frames })} doing={null}
                action={retryable(error) ? { label: "Try again", onAction: () => void press(override) } : undefined} />
            )}
          </Stack>
        );
      })}
    </>
  );
}
