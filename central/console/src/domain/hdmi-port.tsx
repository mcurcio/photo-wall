import { useCallback, useEffect, useRef, useState } from "react";
import type * as React from "react";

import { playerSerial, portName } from "../health.js";
import { liveRunsFor } from "../join.js";
import { playerName } from "../players.js";
import { SaveDialog } from "../patterns/save-dialog";
import { Stack } from "../ui/stack";
import { dialogOutcome, type PortWrites } from "./equipment";

/**
 * A Pi's HDMI port and what is done to it, written once (one-pi-page S2,
 * .claude/runs/one-pi-page/SPEC.md §1.3): **Bind** (a choice that carries the Frame generation seen
 * when it was chosen, spent by every attempt, announced when a new snapshot drops it, and "Set its
 * position" after a taken bind), **Identify** (the send and its one sentence) and **Disconnect**
 * (everything it says and sends, captured when its dialog opens, on the one confirm). The writes
 * are handed in as `PortWrites` (equipmentApi.js `equipmentWrites`), with the page's `refresh`,
 * which every write is followed by, whatever its answer; the write's answer is independent of it.
 */

export interface BindChoice {
  frameId: string;
  playerId: string;
  outputId: string;
  /** The Frame's generation when chosen; never re-read at send time. */
  generation: number;
  /** The choice in words, for the vanished announcement: "HDMI 1 of Pi 3f2a9c". */
  label: string;
}

export interface UseBindOptions {
  writes: Pick<PortWrites, "bind">;
  refresh: () => Promise<unknown>;
  /** The snapshot the offer is judged on; a new one re-judges the choice. */
  snapshot: object | null;
  /** Whether `snapshot` still offers the choice (the output is still in `bindableOutputs`). */
  offered: (choice: BindChoice, snapshot: object | null) => boolean;
}

export interface Bind {
  choice: BindChoice | null;
  choose(choice: BindChoice | null): void;
  /** Send the choice once; it is spent whatever the answer. Null when taken, else the words. */
  bind(): Promise<string | null>;
  busy: boolean;
  /** The Frame whose bind was taken: its "Set its position" call. Ends at the next `choose` or a
   *  `forget(frameId)` of that Frame. */
  taken: string | null;
  /** The host calls it when a Disconnect of `frameId` is taken (DisconnectDialog `onClose(true)`). */
  forget(frameId: string): void;
  /** "<label> is no longer available. Choose another HDMI port.", when a new snapshot dropped the
   *  choice (never for the choice whose bind is in flight). */
  said: string | null;
}

/** After a taken bind: the note and its call to action (a Button on the Frame page). */
export const BIND_TAKEN = "Connected. Set this Frame's position on its Display.";
export const SET_POSITION = "Set its position";

/** Refresh the page after a write: a failed read is the read's ("last refresh failed"), never the write's. */
async function reread(refresh: () => Promise<unknown>) {
  try {
    await refresh();
  } catch {
    // Shown by the snapshot's own "last refresh failed"; the next poll catches up.
  }
}

/** Bind: one choice at a time, carrying the Frame generation seen when it was chosen. */
export function useBind({ writes, refresh, snapshot, offered }: UseBindOptions): Bind {
  const [choice, setChoice] = useState<BindChoice | null>(null);
  const [busy, setBusy] = useState(false);
  const [taken, setTaken] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  // The choice whose bind is in flight: a snapshot that drops it is the bind's own doing.
  const sending = useRef<BindChoice | null>(null);
  const offeredRef = useRef(offered);
  offeredRef.current = offered;

  // A new snapshot that no longer offers the choice clears it and says so, once.
  useEffect(() => {
    if (choice === null || sending.current === choice) return;
    if (!offeredRef.current(choice, snapshot)) {
      setChoice(null);
      setSaid(`${choice.label} is no longer available. Choose another HDMI port.`);
    }
  }, [snapshot, choice]);

  const choose = useCallback((next: BindChoice | null) => {
    setSaid(null);
    setTaken(null);
    setChoice(next);
  }, []);

  const bind = async (): Promise<string | null> => {
    if (choice === null || sending.current !== null) return null;
    const chosen = choice;
    sending.current = chosen;
    setSaid(null);
    setBusy(true);
    const answer = await writes.bind(chosen.frameId, chosen.playerId, chosen.outputId, chosen.generation);
    // One policy for the bind verb: an attempt spends the choice and its captured generation,
    // whatever the answer; the person chooses again against the fresh snapshot.
    setChoice(null);
    sending.current = null;
    if (answer.outcome === "done") setTaken(chosen.frameId);
    await reread(refresh);
    setBusy(false);
    return answer.outcome === "done" ? null : answer.message;
  };

  const forget = useCallback((frameId: string) => {
    setTaken((current) => (current === frameId ? null : current));
  }, []);

  return { choice, choose, bind, busy, taken, forget, said };
}

export interface Identified { outputId: string; tone: "status" | "alert"; text: string }
export interface Identify {
  identify(playerId: string, outputId: string): Promise<void>;
  busy: boolean;
  said: Identified | null;
}

/** The button's word; the port goes in a visually hidden suffix. */
export const IDENTIFY = "Identify";

/** "Identify requested for HDMI 1. Check the Display; this request expires in 15 seconds." */
export function identifyRequested(outputId: string): string {
  return `Identify requested for ${portName(outputId)}. Check the Display; this request expires in 15 seconds.`;
}

/**
 * Identify: ask the Pi to show which Display is on one HDMI port. Acceptance means Central queued
 * the request, never that it was seen: the request's sentence is the whole feedback (§2 D25).
 */
export function useIdentify({ writes, refresh }: {
  writes: Pick<PortWrites, "identify">; refresh: () => Promise<unknown>;
}): Identify {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Identified | null>(null);
  const sending = useRef(false);

  const identify = async (playerId: string, outputId: string) => {
    if (sending.current) return;
    sending.current = true;
    setBusy(true);
    setSaid(null);
    const answer = await writes.identify(playerId, outputId);
    await reread(refresh);
    sending.current = false;
    setBusy(false);
    setSaid(answer.outcome === "done"
      ? { outputId, tone: "status", text: identifyRequested(outputId) }
      : { outputId, tone: "alert", text: answer.message });
  };

  return { identify, busy, said };
}

/** Everything a Disconnect says and sends, captured when its dialog opens (never re-read). */
export interface DisconnectRequest {
  frameId: string;
  /** The Frame's name, or "Frame <id>" when it has none. */
  name: string;
  generation: number;
  /** players.js `playerName` ("Pi 3f2a9c" once S3 rewords it). */
  pi: string;
  /** "HDMI 1" (health.js `portName`). */
  port: string;
  /** Scenes live on it now (join.js `liveRunsFor`). */
  scenes: readonly string[];
  /** The Pi's other Frames, planned again too. */
  others: readonly string[];
}

interface InventoryFrame {
  id: string;
  name?: string | null;
  generation: number;
  player_id: string | null;
  output_id: string | null;
}

interface InventoryPlayer { id: string; device_id?: string | null }

interface Inventory { inventory?: { frames?: InventoryFrame[]; players?: InventoryPlayer[] }; runtime?: unknown }

const frameName = (frame: InventoryFrame) => frame.name || `Frame ${frame.id}`;

/** A Disconnect of one bound Frame as it reads now; null when the snapshot shows it unbound. */
export function disconnectRequest(snapshot: object | null, bootFacts: object | null, frameId: string): DisconnectRequest | null {
  const read = snapshot as Inventory | null;
  const frames = read?.inventory?.frames ?? [];
  const frame = frames.find((candidate) => candidate.id === frameId);
  if (frame == null || frame.player_id == null || frame.output_id == null) return null;
  const playerId = frame.player_id;
  const player = (read?.inventory?.players ?? []).find((candidate) => candidate.id === playerId);
  const pi = typeof player?.device_id === "string"
    ? playerName(player.device_id, playerSerial(snapshot, bootFacts, playerId))
    : playerId;
  const runs = liveRunsFor(read?.runtime as Parameters<typeof liveRunsFor>[0], frameId) as { scene_id: string }[];
  return Object.freeze({
    frameId,
    name: frameName(frame),
    generation: frame.generation,
    pi,
    port: portName(frame.output_id),
    scenes: Object.freeze([...new Set(runs.map((run) => run.scene_id))]),
    others: Object.freeze(frames
      .filter((candidate) => candidate.id !== frameId && candidate.player_id === playerId)
      .map(frameName)),
  });
}

/** "<name> is disconnected from its Pi." — the host's status line after a taken Disconnect. */
export function disconnected(request: DisconnectRequest): string {
  return `${request.name} is disconnected from its Pi.`;
}

export interface DisconnectDialogProps {
  request: DisconnectRequest;
  writes: Pick<PortWrites, "unbind">;
  refresh: () => Promise<unknown>;
  /** taken: the write was done (the host says `disconnected(request)`, calls `bind.forget`). */
  onClose: (taken: boolean) => void;
  finalFocus?: () => HTMLElement | null;
}

/**
 * "Disconnect <name> from <pi>?", confirm "Disconnect <name>": a plain confirm (§2 D20), since what
 * it loses is not put back by connecting again. It says the Frame goes dark now, its Scenes are
 * planned again without it and do not resume where they were, and the Pi's other Frames are
 * planned again too. Its answers fold by `dialogOutcome`: refused stays open, already, changed and
 * unknown end it, and nothing is ever resent.
 */
export function DisconnectDialog({ request, writes, refresh, onClose, finalFocus }: DisconnectDialogProps): React.JSX.Element {
  const taken = useRef(false);
  const send = async () => {
    const answer = await writes.unbind(request.frameId, request.generation);
    taken.current = answer.outcome === "done";
    await reread(refresh);
    return dialogOutcome(answer);
  };
  return (
    <SaveDialog title={`Disconnect ${request.name} from ${request.pi}?`} action={`Disconnect ${request.name}`}
      onSave={send} onClose={() => onClose(taken.current)} finalFocus={finalFocus}>
      {() => (
        <Stack>
          <p>{`${request.name} goes dark now on ${request.port}. Its position is kept, but it must be checked again once it is connected.`}</p>
          {request.scenes.length > 0 && (
            <>
              <p>These Scenes are planned again without it, and do not resume where they were if it is connected again:</p>
              <ul aria-label="Scenes on it now">
                {request.scenes.map((scene) => <li key={scene}>{scene}</li>)}
              </ul>
            </>
          )}
          {request.others.length > 0 && (
            <p>{`The Pi's other Frames are planned again too: ${request.others.join(", ")}.`}</p>
          )}
        </Stack>
      )}
    </SaveDialog>
  );
}
