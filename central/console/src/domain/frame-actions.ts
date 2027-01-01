/**
 * What may be pressed on a Frame, in one list for a tile's menu on Home and the Frame page's header (decision
 * 0036, As built: slice 3; UX spec §1). Central says what it accepts of the Frame now (`FramePlace.can`); this
 * module puts it in the one order and words, adds the links every Frame has, and draws nothing Central did not
 * offer: an action that is not offered is absent, never disabled (design language §4, `Menu`). While Home's
 * read is not current, only the links: what may be asked is Central's to say now, and an old document does not
 * say it. Pure.
 */
import type { FramePlace } from "../generated/contract";
import { formatRoute } from "../routes.js";
import { actionLabel, LINK_WORDS, type WallAsk } from "./everyday-words";
import type { FrameAsk } from "./frame-asks";
import { frameHref } from "./frame-status";

export type { FrameAsk } from "./frame-asks";

/** One entry: an action asked of Central (`busy` while the same action is on its way), or a link. */
export type FrameActionEntry =
  | { kind: "action"; action: WallAsk; label: string; busy?: boolean }
  | { kind: "link"; href: string; label: string };

/** The actions in the order every list draws them (UX §1): Pause and Carry on share one place. */
const ORDER: readonly WallAsk[] = ["skip", "previous", "pause", "carry-on", "never-show"];

/** Show now on this Frame alone: the Show now flow, with the Frame chosen. */
export function showNowHere(frameId: string): string {
  return formatRoute({ section: "now", flow: "show", step: "scene", initialTarget: frameId });
}

/**
 * The entries of a Frame's list, in order: Skip this photo · Previous photo · Pause for … or Carry on · Never
 * show this photo, each only when `place.can` holds it; then Show now here…, Why is this playing? and Open
 * Frame. `ask`: the request in progress on the Frame (its action's entry is busy). `stale`: Home's read is not
 * current, so links only. `pauseSeconds`: how long a pause lasts (setting #86), for its words.
 */
export function frameActions(place: FramePlace, ask: FrameAsk | undefined,
  { stale, pauseSeconds }: { stale: boolean; pauseSeconds: number }): FrameActionEntry[] {
  const can = new Set(place.can ?? []);
  const waiting = ask !== undefined && (ask.state === "pending" || ask.state === "requested") ? ask.action : null;
  const actions: FrameActionEntry[] = stale ? [] : ORDER.filter((action) => can.has(action)).map((action) => ({
    kind: "action", action, label: actionLabel(action, pauseSeconds), ...(waiting === action ? { busy: true } : {}),
  }));
  return [
    ...actions,
    { kind: "link", href: showNowHere(place.frame_id), label: LINK_WORDS.showNow },
    { kind: "link", href: formatRoute({ section: "wall", id: place.frame_id, tab: "overview" }), label: LINK_WORDS.why },
    { kind: "link", href: frameHref(place.frame_id, place.status), label: LINK_WORDS.open },
  ];
}

/**
 * The photo **Never show this photo** names: the one the person sees, the photo the Frame's Node states it
 * presents when Home serves one, else the plan's photo on the Frame (decision 0039; the seconds after a Skip are
 * when the two differ). None: nothing to name, and a photo of the Node's own queue, which Home's read does
 * not name (decision 0067).
 */
export function neverShowAsset(place: Pick<FramePlace, "presenting" | "photo">): string | null {
  if (place.presenting?.own) return null;
  return place.presenting?.asset_id ?? place.photo?.asset_id ?? null;
}

/** What the Frame page's header stands as buttons: Skip, and Pause or Carry on (T3's two or three header actions). */
const HEADER_BUTTONS: ReadonlySet<WallAsk> = new Set(["skip", "pause", "carry-on"]);

/**
 * The same list as the Frame page's header draws it (UX spec §2, §5): **Skip this photo** and **Pause for …**
 * (or **Carry on**) as buttons, the rest in its More menu, leaving out the links to the page it is on.
 */
export function headerActions(entries: readonly FrameActionEntry[], frameId: string):
{ buttons: FrameActionEntry[]; menu: FrameActionEntry[] } {
  const here = formatRoute({ section: "wall", id: frameId, tab: "overview" }).split("/").slice(0, 4).join("/");
  const elsewhere = entries.filter((entry) => entry.kind === "action" || !entry.href.startsWith(`${here}/`));
  return {
    buttons: elsewhere.filter((entry) => entry.kind === "action" && HEADER_BUTTONS.has(entry.action)),
    menu: elsewhere.filter((entry) => entry.kind === "link" || !HEADER_BUTTONS.has(entry.action)),
  };
}
