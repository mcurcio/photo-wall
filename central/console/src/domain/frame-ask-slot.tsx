import type { FramePlace } from "../generated/contract";
import { AckBadge } from "../patterns/ack-badge";
import { ProblemCard } from "../patterns/problem-card";
import { timeOfDay } from "../timeWords.js";
import { lateWords, refusalWords, retryable } from "./everyday-words";
import type { FrameAsk } from "./frame-asks";

/**
 * A request asked of a Frame, under its tile or the Frame page's header (UX spec §2): "Sent, waiting for the
 * Frame" until the Frame presents the next photo, then "Presented · 21:04:07" for one read; a refusal or no
 * answer by the deadline in words, with **Try again** only where a new request is the fix (else pressing the
 * action again is, and the card stays until then).
 */
export function FrameAskSlot({ ask, place, onRetry }: { ask: FrameAsk | undefined; place: FramePlace; onRetry: () => void }) {
  if (ask === undefined) return null;
  if (ask.state === "pending" || ask.state === "requested") return <AckBadge state="requested" />;
  if (ask.state === "done") return <AckBadge state="acknowledged" at={ask.at === undefined ? null : timeOfDay(ask.at)} />;
  const frame = place.name;
  const late = ask.state === "late";
  const error = ask.refusal ?? "unreachable";
  const again = late || retryable(error);
  return (
    <ProblemCard scope="action" variant="inline" live
      verdict={{ severity: "notice", label: late ? "No answer" : "Not done", receipt: null }}
      what={late ? lateWords(ask.action, frame) : refusalWords(error, { frame, scene: place.playing?.name, action: ask.action })}
      doing={null}
      action={again ? { label: "Try again", onAction: onRetry } : undefined} />
  );
}

