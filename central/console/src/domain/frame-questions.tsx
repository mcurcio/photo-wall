import type * as React from "react";

import type { HomeView } from "../generated/contract";
import { QuestionRows } from "../patterns/question-rows";
import { playing, PLAYING } from "../showWords.js";
import { frameLabel } from "./fed-frame";
import { frameChip, frameHref, framePlaces, tileLine } from "./frame-status";

interface Held {
  inventory?: { frames?: readonly { id: string }[] };
  home?: HomeView | null;
  readAt?: number;
}

export interface FrameQuestionsProps {
  snapshot: object | null;
  /** Central's precedence on a Frame, and its photo chain: each drawn only while it is open. */
  why: (frameId: string) => React.ReactNode;
  nothingNew: (frameId: string) => React.ReactNode;
}

/**
 * Every Frame on the Now page: its status and what plays there, as Home's tile says them, with "Why?"
 * (Central's precedence there) and "Why nothing new?" (the photo chain) answered under it.
 */
export function FrameQuestions({ snapshot, why, nothingNew }: FrameQuestionsProps) {
  const held = (snapshot ?? {}) as Held;
  const places = framePlaces(held.home);
  const rows = (held.inventory?.frames ?? []).map(({ id }) => {
    const place = places.find((candidate) => candidate.frame_id === id);
    const status = place?.status ?? null;
    const frame = frameLabel(snapshot, id);
    return {
      id,
      name: frame,
      href: frameHref(id, status),
      chip: frameChip(status),
      line: place === undefined ? null : tileLine(place, held.readAt ?? null),
      questions: [
        { key: "why", label: PLAYING.why, name: playing("whyFrame", { frame }), answer: () => why(id) },
        { key: "nothing", label: PLAYING.nothing, name: playing("nothingFrame", { frame }), answer: () => nothingNew(id) },
      ],
    };
  });
  return <QuestionRows title={PLAYING.frames} rows={rows} empty="No Frames yet." />;
}
