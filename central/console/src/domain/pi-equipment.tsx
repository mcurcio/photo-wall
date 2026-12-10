import { useRef, useState } from "react";
import type * as React from "react";

import { outputStates, playerSerial, portName } from "../health.js";
import { liveRunsFor } from "../join.js";
import { playerName } from "../players.js";
import { SaveDialog } from "../patterns/save-dialog";
import { Field, TextInput } from "../ui/field";
import { Stack } from "../ui/stack";
import { dialogOutcome, type PiWrites } from "./equipment";

/**
 * What the Pi page's danger zone does to the Pi's equipment (one-pi-page S3, §1.4): **Retire** (a
 * typed handle, offered once the Pi feeds no Frame) and **Disconnect every Frame** (the step before
 * Retire or a swap: one fenced Disconnect per Frame, captured when its dialog opens, ending in "K of
 * N disconnected"). Both are the one confirm (`SaveDialog danger`); the writes are handed in as
 * `PiWrites` (equipmentApi.js `equipmentWrites`) with the page's `refresh`, which follows every
 * write whatever its answer.
 */

/** Refresh the page after a write: a failed read is the read's, never the write's. */
async function reread(refresh: () => Promise<unknown>) {
  try {
    await refresh();
  } catch {
    // Shown by the snapshot's own "last refresh failed"; the next poll catches up.
  }
}

/** The danger zone's opener and the confirm: "Retire Pi…", "Retire Pi 3f2a9c". */
export const RETIRE = "Retire Pi…";
export function retireAction(pi: string): string {
  return `Retire ${pi}`;
}

export interface RetireDialogProps {
  pi: string;
  /** What the person types (health.js `playerHandle`). */
  handle: string;
  playerId: string;
  /** Its ports in words, which leave the set a Frame can be connected to. */
  ports: readonly string[];
  writes: Pick<PiWrites, "retire">;
  refresh: () => Promise<unknown>;
  onClose: (taken: boolean) => void;
  /** After a taken Retire: the page heading (the Retire button is gone). */
  finalFocus: () => HTMLElement | null;
}

/**
 * "Retire <pi>?", a field "Type <handle> to confirm" (case-insensitive), confirm `retireAction(pi)`
 * (danger, `ready` when typed); "No undo, even after re-imaging: its id comes from its serial. To
 * replace a Pi, disconnect its Frames instead."; outcomes by `dialogOutcome`.
 */
export function RetireDialog({
  pi, handle, playerId, ports, writes, refresh, onClose, finalFocus,
}: RetireDialogProps): React.JSX.Element {
  const [typed, setTyped] = useState("");
  const taken = useRef(false);
  const send = async () => {
    const answer = await writes.retire(playerId);
    taken.current = answer.outcome === "done";
    await reread(refresh);
    return dialogOutcome(answer);
  };
  return (
    <SaveDialog title={`Retire ${pi}?`} action={retireAction(pi)} danger
      ready={typed.trim().toLowerCase() === handle.toLowerCase()}
      onSave={send} onClose={() => onClose(taken.current)} finalFocus={() => (taken.current ? finalFocus() : null)}>
      {({ busy, edited }) => (
        <Stack>
          {ports.length === 0 ? (
            <p>The photo app has reported no HDMI port on it.</p>
          ) : (
            <>
              <p>Its HDMI ports leave the set a Frame can be connected to:</p>
              <ul aria-label="Its HDMI ports">
                {ports.map((port) => <li key={port}>{port}</li>)}
              </ul>
            </>
          )}
          <p>No undo, even after re-imaging: its id comes from its serial. To replace a Pi, disconnect its Frames instead.</p>
          <Field label={`Type ${handle} to confirm`}>
            <TextInput value={typed} disabled={busy} onChange={(value) => { setTyped(value); edited(); }} />
          </Field>
        </Stack>
      )}
    </SaveDialog>
  );
}

/** The danger zone's opener: "Disconnect every Frame…"; its confirm: "Disconnect 1 Frame",
 *  "Disconnect 2 Frames". */
export const DISCONNECT_ALL = "Disconnect every Frame…";
export function disconnectAllAction(count: number): string {
  return `Disconnect ${count} ${count === 1 ? "Frame" : "Frames"}`;
}

/** Under DISCONNECT_ALL while the Pi feeds a Frame. */
export const RETIRE_LATER = "Retire is offered once this Pi feeds no Frame.";

export interface DisconnectAllRequest {
  pi: string;
  playerId: string;
  targets: readonly { frameId: string; name: string; generation: number; port: string; scenes: readonly string[] }[];
}

interface EquipmentSnapshot {
  inventory?: {
    frames?: { id: string; name?: string | null; generation: number }[];
    players?: { id: string; device_id?: string | null }[];
  };
  runtime?: unknown;
}

/** Captured when the dialog opens: each bound port's Frame with its generation and live Scenes. */
export function disconnectAllRequest(snapshot: object | null, bootFacts: object | null, playerId: string): DisconnectAllRequest {
  const read = snapshot as EquipmentSnapshot | null;
  const frames = read?.inventory?.frames ?? [];
  const player = (read?.inventory?.players ?? []).find((candidate) => candidate.id === playerId);
  const pi = typeof player?.device_id === "string"
    ? playerName(player.device_id, playerSerial(snapshot, bootFacts as never, playerId)) : playerId;
  const targets = (outputStates(snapshot, playerId) as { outputId: string; state: string; frameId: string | null }[])
    .filter((entry) => entry.state === "bound" && entry.frameId !== null)
    .flatMap((entry) => {
      const frame = frames.find((candidate) => candidate.id === entry.frameId);
      if (frame === undefined) return [];
      const runs = liveRunsFor(read?.runtime as Parameters<typeof liveRunsFor>[0], frame.id) as { scene_id: string }[];
      return [Object.freeze({
        frameId: frame.id,
        name: frame.name || `Frame ${frame.id}`,
        generation: frame.generation,
        port: portName(entry.outputId),
        scenes: Object.freeze([...new Set(runs.map((run) => run.scene_id))]),
      })];
    });
  return Object.freeze({ pi, playerId, targets: Object.freeze(targets) });
}

export interface DisconnectAllDialogProps {
  request: DisconnectAllRequest;
  writes: Pick<PiWrites, "unbindAll">;
  refresh: () => Promise<unknown>;
  onClose: () => void;
  /** At Close: the Retire button when the page now offers it, else the DISCONNECT_ALL button. */
  finalFocus: () => HTMLElement | null;
}

/**
 * "Disconnect every Frame from <pi>?", lists each Frame (port, live Scenes), confirm
 * `disconnectAllAction(n)` (danger); always ends: `{ ended: "K of N disconnected", each: { label:
 * "Result for each Frame", lines: ["<name>: <label>", …] } }`. A conflict is never resent; an
 * unknown stops the rest.
 */
export function DisconnectAllDialog({ request, writes, refresh, onClose, finalFocus }: DisconnectAllDialogProps): React.JSX.Element {
  const send = async () => {
    const results = await writes.unbindAll(request.targets.map(({ frameId, generation }) => ({ frameId, generation })));
    await reread(refresh);
    const named = new Map(request.targets.map((target) => [target.frameId, target.name]));
    const done = results.filter((result) => result.outcome === "done").length;
    return {
      ended: `${done} of ${results.length} disconnected`,
      each: { label: "Result for each Frame",
        lines: results.map((result) => `${named.get(result.frameId) ?? result.frameId}: ${result.label}`) },
    };
  };
  const count = request.targets.length;
  return (
    <SaveDialog title={`Disconnect every Frame from ${request.pi}?`} action={disconnectAllAction(count)} danger
      onSave={send} onClose={onClose} finalFocus={finalFocus}>
      {() => (
        <Stack>
          <p>Each goes dark now. Its position is kept, but it must be checked again once it is connected.</p>
          <ul aria-label="Frames to disconnect">
            {request.targets.map((target) => (
              <li key={target.frameId}>
                {`${target.name} on ${target.port}`}
                {target.scenes.length > 0 && ` · Scenes on it now: ${target.scenes.join(", ")}`}
              </li>
            ))}
          </ul>
          <p>Its Scenes are planned again without it, and do not resume where they were if it is connected again.</p>
          <p>Central disconnects them one at a time. One that changed since you opened this is skipped; if an outcome is unknown, the rest are not attempted.</p>
        </Stack>
      )}
    </SaveDialog>
  );
}
