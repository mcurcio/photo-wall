/** A Frame's queue in words (decision 0067): what each item is, who put it there, how it stands. Pure. */
import type { FrameQueueRead, QueueItem, QueueRefusal } from "../generated/contract";
import { captureDay } from "../timeWords.js";
import { photoLength } from "./photo-length";

/** Every refusal, in words. Central and the Node send codes, and a code added and not worded here fails the typecheck. */
export const QUEUE_REFUSAL_WORDS: Record<QueueRefusal, string> = {
  "unknown-frame": "this Frame is no longer on the wall.",
  "unknown-source": "that Photo source was changed or removed. Choose again.",
  "unknown-photo": "a photo is no longer in a Photo source. Choose again.",
  "other-library": "that Photo source is of another photo library than this Frame's Node asks.",
  "no-queue": "the Node has no Photo source. Choose one on its page.",
  "not-reached": "No answer from the Node. See below whether it was done.",
  invalid: "too much was asked at once. Ask for fewer photos.",
  "no-source": "the Node has no Photo source. Choose one on its page.",
  "unknown-queue": "what was showing has ended. This is what comes next now.",
  "item-gone": "that photo is no longer in the queue.",
  "never-show": "a photo is on the Never show list.",
  "placed-by-a-person": "a person put that photo there.",
  "queue-full": "the queue is full. Take some photos out first.",
  "changed-since": "the queue changed in the meantime.",
  "nothing-on-screen": "no photo of the queue is showing now.",
  "nothing-next": "the next photo is not ready yet.",
  "already-over": "that time has passed already.",
  unreadable: "this Node runs another release, which reads this differently. Update it.",
};

/** What was not done and why: "Not added: the queue is full. …". Without an answer nobody knows if it was done. */
export function refusedWords(not: string, error: string): string {
  if (error === "unreachable") return "No answer from Central. See below whether it was done.";
  if (error === "not-reached") return QUEUE_REFUSAL_WORDS[error];
  return `${not}: ${QUEUE_REFUSAL_WORDS[error as QueueRefusal] ?? `Central's answer was ${error}.`}`;
}

/** The queue the Frame plays: a Show now's while one runs, else its everyday one. */
export const queueOnTop = (queues: readonly FrameQueueRead[]): FrameQueueRead | null =>
  queues.find((queue) => queue.on_top) ?? null;

export const itemName = (item: QueueItem): string =>
  item.photo === null ? "A photo of no Photo source here" : `Photo dated ${captureDay(item.photo.taken_at)}`;

function addedWords(item: QueueItem): string {
  if (item.added === null) return "Picked by the Node";
  if (item.added === "program") return "Added by a program";
  return item.added_by === null ? "Added by a person" : `Added by ${item.added_by}`;
}

const WHY = { gone: "it is gone from the photo library", "not-a-photo": "it is no photo", unreadable: "the Node can't read it" } as const;

function readyWords(item: QueueItem): string | null {
  switch (item.ready) {
    case "yes": case "waiting": return null;
    case "working": return "Getting ready";
    case "cannot": return `Can't be shown${item.why === null ? "" : `: ${WHY[item.why]}`}`;
  }
}

/** One line on an item: who put it there, its own time if it has one, and what stands in its way. */
export function itemLine(item: QueueItem): string {
  const stays = item.stays === null ? null : `Shows for ${photoLength(item.stays)}`;
  return [addedWords(item), stays, readyWords(item)].filter((part) => part !== null).join(" · ");
}

/** What the queue as a whole says; null: nothing beyond its photos. */
export function picksWords(queue: FrameQueueRead): string | null {
  switch (queue.picks) {
    case "fine": return null;
    case "none-found": return "No more photos of its Photo source suit this Frame, so it goes round the ones it has.";
    case "unreachable": return "The Node can't reach the photo library. It goes round the photos it has.";
    case "refused": return "The photo library refused the Node's key. It goes round the photos it has.";
  }
}
