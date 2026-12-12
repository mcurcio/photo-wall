/**
 * What the console has asked of the Nodes and has not put away yet (decision 0036; design language
 * §5, Feedback timing: "the person may leave and come back"): one small store outside the pages, so
 * a request in progress outlives the Node's page that started it (one at a time per Node). It holds what was asked and how far
 * the console knows it got; Central holds the request itself, and nothing here asks a Node anything.
 *
 * Pure but for its one list; `usePiAsks` is a page's read of it. A reload of the page forgets
 * it, as it forgets every other thing in progress in the console.
 */
import { useSyncExternalStore } from "react";

import type { NodeRebootView, PlayerRestartView } from "../generated/contract";

/**
 * How far a request got: `confirming` (a reboot, before its dialog is answered: nothing is sent),
 * `sending` (on its way to Central), `waiting` (Central took it; the Node has not finished), `ended`
 * (finished, failed, refused, or one that has not come back in time: it stays listed, with its
 * steps, until it is closed).
 */
export type AskPhase = "confirming" | "sending" | "waiting" | "ended";

/** One thing asked of a Node: which, of which Node, for which Frames (by name). */
export interface PiAsk {
  kind: "restart-player" | "reboot-node";
  deviceId: string;
  /** The Node by its name when it was asked ("Node 3f2a9c"); the page shows it by the name it reads now. */
  pi: string;
  /** Its Frames: their ids, and their names for the words. */
  frameIds: readonly string[];
  frameNames: readonly string[];
  /** This request's id: fresh per press, the same on its own retries of the send; once taken, the
   * command Central took (an earlier press's, when its lost answer was re-sent). */
  requestId: string;
  phase: AskPhase;
  /** Why Central did not take it (its code), when it did not. */
  refused: string | null;
  /** This request's own restart, or reboot, as Central last served it (null: not served yet).
   * Central's reads answer a Node's newest only, so once another request follows, this is
   * what is still known of this one. */
  restart: PlayerRestartView | null;
  reboot: NodeRebootView | null;
}

/** What a press names; the store adds the request id and where it stands. */
export type NewAsk = Omit<PiAsk, "requestId" | "phase" | "refused" | "restart" | "reboot">;

let held: readonly PiAsk[] = [];
const listeners = new Set<() => void>();
/** Reboots whose confirm was pressed and whose answer has not come back: never dropped as unsent. */
const inFlight = new Set<string>();
/** Of those, the ones whose page went away meanwhile: forgotten if Central did not take them. */
const orphaned = new Set<string>();

function set(next: readonly PiAsk[]): void {
  held = next;
  listeners.forEach((listener) => listener());
}

/** A reboot is confirmed first; a restart is sent at once. */
const begun = (ask: NewAsk): PiAsk => ({
  ...ask, requestId: crypto.randomUUID(), phase: ask.kind === "reboot-node" ? "confirming" : "sending", refused: null,
  restart: null, reboot: null,
});

export const piAsks = {
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  },
  get: (): readonly PiAsk[] => held,
  /** Begin a request of a Node. One at a time per Node: nothing while it has one that has not ended;
   * one that ended is replaced. */
  begin(ask: NewAsk): void {
    if (held.some((each) => each.deviceId === ask.deviceId && each.phase !== "ended")) return;
    set([...held.filter((each) => each.deviceId !== ask.deviceId), begun(ask)]);
  },
  /** Say how far a request got; nothing for a request that is gone, or when nothing changes. A
   * taken reboot may change its `requestId` to the command Central took (fleetCommands.js
   * `askReboot` re-sends an earlier press whose answer was lost). */
  update(requestId: string,
    change: Partial<Pick<PiAsk, "phase" | "refused" | "restart" | "reboot" | "requestId">>): void {
    const ask = held.find((each) => each.requestId === requestId);
    if (ask === undefined) return;
    const next = { ...ask, ...change };
    if (JSON.stringify(next) === JSON.stringify(ask)) return;
    set(held.map((each) => (each === ask ? next : each)));
  },
  /** Ask again, as a new request a person makes. */
  retry(requestId: string): void {
    set(held.map((each) => (each.requestId === requestId ? begun(each) : each)));
  },
  close(requestId: string): void {
    set(held.filter((each) => each.requestId !== requestId));
  },
  /** A reboot's confirm was pressed: its request is on its way to Central (`dropUnsent` keeps it). */
  sending(requestId: string): void {
    inFlight.add(requestId);
  },
  /** Its answer came back. One whose page went away meanwhile and that Central did not take is
   * forgotten, as an unanswered dialog is; one taken stays, and its steps show wherever it is opened. */
  sent(requestId: string, taken: boolean): void {
    inFlight.delete(requestId);
    if (orphaned.delete(requestId) && !taken) piAsks.close(requestId);
  },
  /** Forget what was never sent (a reboot's dialog left open when its page went away), never one
   * whose confirm was pressed and whose answer has not come back. */
  dropUnsent(): void {
    const unsent = (each: PiAsk) => each.phase === "confirming" && !inFlight.has(each.requestId);
    held.filter((each) => each.phase === "confirming" && inFlight.has(each.requestId))
      .forEach((each) => orphaned.add(each.requestId));
    if (held.some(unsent)) set(held.filter((each) => !unsent(each)));
  },
};

/** The console's asks of the Nodes, read as the store changes. The page that reads them drops, when
 * it goes, a reboot whose dialog was never answered (`dropUnsent`). */
export function usePiAsks(): readonly PiAsk[] {
  return useSyncExternalStore(piAsks.subscribe, piAsks.get);
}
