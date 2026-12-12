/**
 * What the console has asked of a Frame and has not put away yet (decision 0036, As built: slice 3; UX spec
 * §2): one small store outside the pages, shaped as `pi-asks.ts` is, so a request in progress outlives the
 * page that started it. One request per Frame and action: its `request_id` is minted once per press, so a
 * double tap, or leaving Home and coming back, sends nothing again (Central keeps a request id once). A
 * reload forgets it, as it forgets every other thing in progress in the console.
 *
 * How far a request got is read from Home's document alone, at each read (`settle`): a Skip, a Previous, or
 * a Never show that took the photo off a Frame is done once the Frame's photo is another one and the Frame
 * presented it; a Pause once the Frame's status carries its pause; Carry on once it no longer does. A
 * request is never shown as done on Central's answer (design language §5: P4). `press` sends a press through
 * the commands port it is handed (homeCommands.js, each its owner's route) and records what came back; the
 * store itself knows no route.
 */
import { useEffect, useSyncExternalStore } from "react";

import type { EverydayDefaults, FramePlace, NeverShowAdded, PauseView, SkipAccepted } from "../generated/contract";
import type { WallAsk } from "./everyday-words";
import { neverShowAsset } from "./frame-actions";

/**
 * How far a request got: `pending` (on its way to Central), `requested` (Central took it; the Frame has
 * not answered), `done` (the Frame answered: said for one read, then put away), `refused` (Central did not
 * take it, or did not answer), `late` (taken, and the Frame did not answer by the deadline).
 */
export type FrameAskState = "pending" | "requested" | "done" | "refused" | "late";

/** One request of a Frame as a page draws it. `refusal`: what came back instead of a yes (a code of
 * Central's, `forbidden`, `lock_busy` or `unreachable`). `at`: when the Frame presented the next photo
 * (Central's clock), once done. */
export interface FrameAsk {
  action: WallAsk;
  state: FrameAskState;
  refusal?: string;
  at?: number;
}

/**
 * How long a taken request may wait for the Frame before it is said to be late: a Skip shows its next photo
 * once the next plan reaches the Frame and it draws it, which Home reads every 5 s. A design choice,
 * worded nowhere else.
 */
export const ACK_SECONDS = 60;

interface Held extends FrameAsk {
  frameId: string;
  requestId: string;
  /** The photo on screen when it was asked (its assignment id): done once another one is presented. */
  from: string | null;
  /** When Central took it, on this browser's clock (only ever compared with itself). */
  takenAt: number | null;
  /** The read that said it done: it is put away at the next one. */
  doneRead: number | null;
}

let held: readonly Held[] = [];
const listeners = new Set<() => void>();

function set(next: readonly Held[]): void {
  held = next;
  listeners.forEach((listener) => listener());
}

const find = (frameId: string, action: WallAsk) =>
  held.find((each) => each.frameId === frameId && each.action === action);
const inFlight = (ask: FrameAsk | undefined) => ask?.state === "pending" || ask?.state === "requested";
const view = ({ action, state, refusal, at }: Held): FrameAsk => ({
  action, state, ...(refusal === undefined ? {} : { refusal }), ...(at === undefined ? {} : { at }),
});

/** What was asked of the Frame with this action, as a page draws it (none: nothing, or put away). */
export function askOf(frameId: string, action: WallAsk): FrameAsk | undefined {
  const ask = find(frameId, action);
  return ask === undefined ? undefined : view(ask);
}

/** The request of the Frame a page draws: the newest one not put away. */
export function askOn(frameId: string): FrameAsk | undefined {
  const ask = held.filter((each) => each.frameId === frameId).at(-1);
  return ask === undefined ? undefined : view(ask);
}

/**
 * Begin a press: the request id it is sent with, or null when the same action is already on its way to
 * that Frame (a double tap is one request). A press after one that ended is a new request with a new id.
 */
export function begin(frameId: string, action: WallAsk, place: FramePlace | undefined): string | null {
  if (inFlight(find(frameId, action))) return null;
  const ask: Held = {
    frameId, action, state: "pending", requestId: crypto.randomUUID(),
    from: place?.photo?.assignment_id ?? null, takenAt: null, doneRead: null,
  };
  set([...held.filter((each) => !(each.frameId === frameId && each.action === action)), ask]);
  return ask.requestId;
}

/** The request id the press of this action on this Frame was sent with (minted once per press, by `begin`). */
export function requestIdOf(frameId: string, action: WallAsk): string {
  const ask = find(frameId, action);
  if (ask === undefined) throw new Error(`nothing was asked of ${frameId}: ${action}`);
  return ask.requestId;
}

/**
 * Central took the request. `leaves`: whether the photo leaves the Frame by it (a Skip and a Previous do;
 * a Never show does where Central skipped it there), so the Frame is waited on; `skipped`: the photo
 * Central withdrew (its assignment id), when it says. A request that waits on nothing is put away at once.
 */
export function taken(requestId: string, { leaves, skipped }: { leaves: boolean; skipped?: string }): void {
  const ask = held.find((each) => each.requestId === requestId);
  if (ask === undefined) return;
  if (!leaves && ask.action !== "pause" && ask.action !== "carry-on") {
    set(held.filter((each) => each !== ask));
    return;
  }
  set(held.map((each) => (each === ask
    ? { ...each, state: "requested" as const, takenAt: Date.now(), from: skipped ?? each.from } : each)));
}

/** Central did not take it: why (its code, `forbidden`, `lock_busy` or `unreachable`). A Carry on of a pause
 * that already ended did what it was for: it is put away, never said as an error. */
export function refused(requestId: string, error: string): void {
  const ask = held.find((each) => each.requestId === requestId);
  if (ask === undefined) return;
  if (ask.action === "carry-on" && error === "not_paused") {
    set(held.filter((each) => each !== ask));
    return;
  }
  set(held.map((each) => (each === ask ? { ...each, state: "refused" as const, refusal: error } : each)));
}

/** Put a request away (its problem was read, or the page that showed it is gone for good). */
export function close(frameId: string, action: WallAsk): void {
  if (find(frameId, action) !== undefined) set(held.filter((each) => !(each.frameId === frameId && each.action === action)));
}

/** Whether the Frame has answered the request, by Home's document alone. */
function answered(ask: Held, place: FramePlace): boolean {
  const pause = place.status.override?.kind === "pause";
  if (ask.action === "pause") return pause;
  if (ask.action === "carry-on") return !pause;
  const photo = place.photo ?? null;
  return photo !== null && photo.presented && photo.assignment_id !== ask.from;
}

/**
 * One read of Home's document for the Frame (`read`: the read's own time, so a second look at the same read
 * changes nothing). A taken request the Frame answered is done, said for this read; one done at an earlier
 * read is put away; one taken longer than `ACK_SECONDS` ago (this browser's clock) is late. A Frame the
 * document no longer has puts its requests away.
 */
export function settle(frameId: string, place: FramePlace | undefined, read: number = Date.now()): void {
  let changed = false;
  const next = held.flatMap((ask): Held[] => {
    if (ask.frameId !== frameId) return [ask];
    if (place === undefined) { changed = true; return []; }
    if (ask.state === "done") {
      if (ask.doneRead === read) return [ask];
      changed = true;
      return [];
    }
    if (ask.state !== "requested") return [ask];
    if (answered(ask, place)) {
      changed = true;
      if (ask.action === "pause" || ask.action === "carry-on") return [];
      return [{ ...ask, state: "done", at: place.photo?.since, doneRead: read }];
    }
    if (ask.takenAt !== null && Date.now() - ask.takenAt > ACK_SECONDS * 1000) {
      changed = true;
      return [{ ...ask, state: "late" }];
    }
    return [ask];
  });
  if (changed) set(next);
}

/** Settle every Frame of one read of Home's document (`places`), and the Frames it no longer has. */
export function settleAll(places: readonly FramePlace[], read: number): void {
  const byId = new Map(places.map((place) => [place.frame_id, place]));
  new Set(held.map((ask) => ask.frameId)).forEach((frameId) => settle(frameId, byId.get(frameId), read));
}

const store = {
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  },
  get: (): readonly Held[] => held,
};

/**
 * The console's requests of the Frames, read as the store changes (a page draws them through `askOn`); each
 * read of Home's document (`places`, `read`: the read's time; null: none yet) says how far each got.
 */
export function useFrameAsks(places: readonly FramePlace[] | null, read: number | null): readonly FrameAsk[] {
  const asks = useSyncExternalStore(store.subscribe, store.get);
  useEffect(() => { if (places !== null) settleAll(places, read ?? Date.now()); }, [places, read]);
  return asks;
}

type Answer<K extends string, T> = ({ ok: true } & Record<K, T>) | { ok: false; error: string };

/** The everyday commands a press is sent through (homeCommands.js): each its owner's route. */
export interface EverydayCommands {
  skip: (frameId: string, requestId: string) => Promise<Answer<"skip", SkipAccepted>>;
  previous: (frameId: string, requestId: string) => Promise<Answer<"skip", SkipAccepted>>;
  pause: (frameIds: string[], requestId: string, seconds: number) => Promise<Answer<"pause", PauseView>>;
  carryOn: (pauseId: string) => Promise<Answer<"pause", PauseView>>;
  neverShow: (assetId: string, requestId: string) => Promise<Answer<"added", NeverShowAdded>>;
}

/** The commands a page with a Frame's actions is handed (homeCommands.js): the presses, Undo after Never show,
 * and the read of how long a pause lasts. */
export interface FrameCommands extends EverydayCommands {
  undoNeverShow: (entryId: string) => Promise<{ ok: true } | { ok: false; error: string }>;
  readEverydayDefaults: () => Promise<{ ok: true; defaults: EverydayDefaults } | { ok: false; error: string }>;
}

/** What a press came to, for the page: nothing more to say, or the photo just put on the Never show list. */
export type Pressed = { kind: "asked" } | { kind: "ignored" } | { kind: "never-show"; added: NeverShowAdded };

/**
 * Press an action on a Frame: begin its request (nothing when the same one is on its way), send it, and
 * record what came back. `pauseSeconds`: how long a pause lasts (setting #86).
 */
export async function press(place: FramePlace, action: WallAsk, commands: EverydayCommands,
  { pauseSeconds }: { pauseSeconds: number }): Promise<Pressed> {
  const frameId = place.frame_id;
  const requestId = begin(frameId, action, place);
  if (requestId === null) return { kind: "ignored" };
  const fail = (error: string): Pressed => { refused(requestId, error); return { kind: "asked" }; };
  try {
    switch (action) {
      case "skip":
      case "previous": {
        const answer = await commands[action](frameId, requestId);
        if (!answer.ok) return fail(answer.error);
        taken(requestId, { leaves: true, skipped: answer.skip.skipped });
        return { kind: "asked" };
      }
      case "pause": {
        const answer = await commands.pause([frameId], requestId, pauseSeconds);
        if (!answer.ok) return fail(answer.error);
        taken(requestId, { leaves: false });
        return { kind: "asked" };
      }
      case "carry-on": {
        const pause = place.status.override?.kind === "pause" ? place.status.override.id : null;
        if (pause === null) return fail("not_paused");
        const answer = await commands.carryOn(pause);
        if (!answer.ok) return fail(answer.error);
        taken(requestId, { leaves: false });
        return { kind: "asked" };
      }
      case "never-show": {
        const assetId = neverShowAsset(place);
        if (assetId === null) return fail("nothing_planned");
        const answer = await commands.neverShow(assetId, requestId);
        if (!answer.ok) return fail(answer.error);
        taken(requestId, { leaves: (answer.added.skipped_on ?? []).includes(frameId) });
        return { kind: "never-show", added: answer.added };
      }
    }
  } catch {
    return fail("unreachable");
  }
}

/** Forget every request (the catalogue's stories start from none). */
export function resetFrameAsks(): void {
  set([]);
}

/**
 * How long a pause pressed now lasts (setting #86), as Central said it; before it has said, or when it did
 * not answer, an hour: Central's own default (central/wall_actions/model.py `PAUSE_SECONDS_DEFAULT`), which
 * the contract does not carry. Read once per load of the console.
 */
export const PAUSE_SECONDS_UNREAD = 3600;
let pauseLasts: number | null = null;
let asked = false;

/** The pause's length as read (`read`: the everyday defaults' read, homeCommands.js). */
export function usePauseSeconds(read: () => Promise<{ ok: true; defaults: EverydayDefaults } | { ok: false; error: string }>): number {
  const seconds = useSyncExternalStore(store.subscribe, () => pauseLasts);
  useEffect(() => {
    if (asked) return;
    asked = true;
    read().then((answer) => {
      if (answer.ok && answer.defaults.pause_seconds != null) {
        pauseLasts = answer.defaults.pause_seconds;
        listeners.forEach((listener) => listener());
      }
    }, () => {});
  }, [read]);
  return seconds ?? PAUSE_SECONDS_UNREAD;
}
