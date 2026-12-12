/**
 * The everyday actions in words (decision 0036, As built: slice 3; UX spec §2 to §5): what each is called
 * in a menu or on a button, what each refusal of Central's says, and the words of a request in progress.
 * Central sends codes and the console sends words: `REFUSAL_WORDS` is an exhaustive `Record` over the
 * generated `WallActionRefusal`, so a code Central adds and this module does not word fails the typecheck.
 * Pure: no markup, no request. It runs under Node as it is (domain/frame-status.ts imports it), so it holds
 * only erasable TypeScript and names its imports' files.
 */
import { CONSTANTS, type FramePlace, type WallActionRefusal } from "../generated/contract.ts";
import { zoneName } from "../timeWords.js";

/** What may be asked of a Frame now: Central's `FramePlace.can` (the contract names no type of its own). */
export type WallAsk = NonNullable<FramePlace["can"]>[number];

/** Every press whose refusal these words say: the Frame's actions, Show again on the Never show list, and the
 * banners' ways back (Resume schedule, Back to normal; a pause's is Carry on). */
export type RefusedAction = WallAsk | "show-again" | "resume" | "back-to-normal";

/** What a refusal's words may name: which press it was (required, so a sentence never says another
 * action's "Not …"), the Frame or the photo it was about, and the Scene a photo is kept for. */
export interface RefusalContext {
  action: RefusedAction;
  frame: string;
  scene?: string;
}

/** How long a pause lasts, in a menu's words: "1 hour", "30 min", "2 h". */
export function pauseLength(seconds: number): string {
  if (seconds === 3600) return "1 hour";
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return `${Math.round(seconds / 60)} min`;
}

/** Each action's entry, in a tile's menu and on the Frame page (verb and object, design language §7). */
export function actionLabel(action: WallAsk, pauseSeconds: number): string {
  switch (action) {
    case "skip": return "Skip this photo";
    case "previous": return "Previous photo";
    case "pause": return `Pause for ${pauseLength(pauseSeconds)}`;
    case "carry-on": return "Carry on";
    case "never-show": return "Never show this photo";
  }
}

/** The links every Frame's menu holds, whatever may be asked of it. */
export const LINK_WORDS = { showNow: "Show now here…", why: "Why is this playing?", open: "Open Frame" } as const;

/** What a refused action did not do, as a sentence starts. */
const NOT_DONE: Record<RefusedAction, string> = {
  skip: "Not skipped",
  previous: "Not changed",
  pause: "Not paused",
  "carry-on": "Not changed",
  "never-show": "Not added to the Never show list",
  "show-again": "Not changed",
  resume: "Not resumed",
  "back-to-normal": "Not back to normal",
};

/**
 * Every refusal of a wall action, in words: never "secured", "Run", "layer" or "plan". `{not}` is what the
 * action did not do ("Not skipped"), `{frame}` the Frame's name and `{scene}` the Scene its photo is kept for.
 */
export const REFUSAL_WORDS: Record<WallActionRefusal, string> = {
  unknown_frame: "{not}: {frame} is no longer on the wall.",
  nothing_planned: "{not}: nothing is playing on {frame}.",
  resting: "{not}: {frame}'s display is off now.",
  continuing: "{not}: Central can't reach this Frame right now.",
  secured: "{not}: this photo is kept until {scene} ends.",
  paused: "{not}: {frame} holds its photo for now. Carry on first.",
  no_previous: "No earlier photo to go back to.",
  not_paused: "{frame} is not paused.",
  unknown_photo: "{not}: the photo is no longer in your photo library.",
  not_listed: "That photo is no longer on the Never show list.",
  pause_length: `Not paused: a pause lasts ${pauseLength(CONSTANTS.PAUSE_SECONDS_MIN)} to ${pauseLength(CONSTANTS.PAUSE_SECONDS_MAX)}.`,
  invalid_wall_action: "{not}: Central could not read the request.",
};

const REFUSALS = new Set<string>(Object.keys(REFUSAL_WORDS));

const not = (ctx: RefusalContext) => NOT_DONE[ctx.action];

/** A sentence of `REFUSAL_WORDS` (or another) for one press: its placeholders filled. */
const filled = (words: string, ctx: RefusalContext) => words
  .replaceAll("{not}", not(ctx)).replaceAll("{frame}", ctx.frame).replaceAll("{scene}", ctx.scene ?? "its Scene");

/**
 * Why a press was not done, in words, from what the request came back with: one of Central's refusals,
 * no permission (0035's `forbidden`), a busy lock, or no answer at all.
 */
export function refusalWords(error: string, ctx: RefusalContext): string {
  if (REFUSALS.has(error)) return filled(REFUSAL_WORDS[error as WallActionRefusal], ctx);
  if (error === "forbidden") return "Your account can't change what plays. Ask the house's owner.";
  if (error === "lock_busy") return filled("{not}: Central is busy. Try again.", ctx);
  return `${not(ctx)}: Central did not answer. Try again.`;
}

/** A refusal whose fix is to press again (a new request): Central did not answer, or was busy. */
export function retryable(error: string): boolean {
  return !REFUSALS.has(error) && error !== "forbidden";
}

/** A request the Frame did not confirm in time (design language §5, "No answer by the action's deadline"). */
export function lateWords(action: WallAsk, frame: string): string {
  return action === "pause" ? `${frame} did not confirm the pause.`
    : action === "carry-on" ? `${frame} did not confirm Carry on.`
      : `${frame} did not show the next photo.`;
}

/** The toast after Never show: the Frame it leaves, or that it stays there until its Scene ends. */
export function neverShowToast(frame: string, staysUntil: string | null): string {
  return staysUntil === null ? `${frame}: this photo won't show again.`
    : `This photo won't show again. It stays on ${frame} until ${staysUntil} ends.`;
}

/** The toast's last seconds once Undo was pressed. */
export const NEVER_SHOW_UNDONE = "Back on the wall's photos.";

/**
 * Who did something, from Central's actor (central/actor.py) and the name Central serves beside it (the
 * person's name as their identity provider last stated it): the name as it is; a person Central knows no
 * name for is "someone"; never the raw `person:<id>`.
 */
export function actorWords(by: string, name?: string | null): string {
  if (name != null && name !== "") return name;
  if (by.startsWith("person:")) return "someone";
  if (by.startsWith("client:")) return "a script";
  if (by === "console" || by === "api-token") return "the console";
  if (by === "home-assistant") return "Home Assistant";
  if (by === "scheduler" || by === "central" || by === "library-check" || by === "node") return "Photo Wall";
  return by;
}

/** A photo of the library in words: "Photo from 3 Mar 2025", "Video from …"; "A photo" with no date. */
export function photoWords(kind: "image" | "video" | null, takenAt: number | null): string {
  const noun = kind === "video" ? "Video" : "Photo";
  if (takenAt === null) return kind === "video" ? "A video" : "A photo";
  const day = new Date(takenAt * 1000).toLocaleDateString("en-GB",
    { day: "numeric", month: "short", year: "numeric", timeZone: zoneName() });
  return `${noun} from ${day}`;
}
