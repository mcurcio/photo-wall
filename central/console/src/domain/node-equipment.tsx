import { useRef, useState } from "react";
import type * as React from "react";

import { outputStates, portName } from "../health.js";
import { liveRunsFor } from "../join.js";
import { SaveDialog } from "../patterns/save-dialog";
import { Field, TextInput } from "../ui/field";
import { Stack } from "../ui/stack";
import { dialogOutcome, type PiWrites, reread } from "./equipment";
import { nodeSaid, UNKNOWN_FRAME } from "./fed-frame";

/**
 * What a Node's page's danger zone does to its equipment: **Retire** (a
 * typed name, offered once the Node feeds no Frame) and **Disconnect every Frame** (the step before
 * Retire or a swap: one fenced Disconnect per Frame, captured when its dialog opens, ending in "K of
 * N disconnected"). Both are the one confirm (`SaveDialog danger`); the writes are handed in as
 * `PiWrites` (equipmentApi.js `equipmentWrites`) with the page's `refresh`, which follows every
 * write whatever its answer.
 */

/** The danger zone's opener and the confirm: "Retire Node…", "Retire Node 3f2a9c". */
export const RETIRE = "Retire Node…";
export function retireAction(node: string): string {
  return `Retire ${node}`;
}

export interface RetireDialogProps {
  /** What it is called, and what the person types. */
  node: string;
  deviceId: string;
  /** Its ports in words, which leave the set a Frame can be connected to. */
  ports: readonly string[];
  writes: Pick<PiWrites, "retire">;
  refresh: () => Promise<unknown>;
  onClose: (taken: boolean) => void;
  /** After a taken Retire: the page heading (the Retire button is gone). */
  finalFocus: () => HTMLElement | null;
}

/**
 * "Retire <node>?", a field "Type <node> to confirm" (case-insensitive), confirm `retireAction(node)`
 * (danger, `ready` when typed); "No undo, even after re-imaging: its id comes from its serial. To
 * replace a Node, disconnect its Frames instead."; outcomes by `dialogOutcome`.
 */
export function RetireDialog({
  node: now, deviceId, ports, writes, refresh, onClose, finalFocus,
}: RetireDialogProps): React.JSX.Element {
  // Its name as it was asked: a Frame connected meanwhile renames a Node, never what is being typed.
  const [node] = useState(now);
  const [typed, setTyped] = useState("");
  const taken = useRef(false);
  const send = async () => {
    const answer = await writes.retire(deviceId);
    taken.current = answer.outcome === "done";
    await reread(refresh);
    return dialogOutcome(answer);
  };
  return (
    <SaveDialog title={`Retire ${nodeSaid(node)}?`} action={retireAction(node)} danger
      ready={typed.trim().toLowerCase() === node.trim().toLowerCase()}
      onSave={send} onClose={() => onClose(taken.current)} finalFocus={() => (taken.current ? finalFocus() : null)}>
      {({ busy, edited }) => (
        <Stack>
          {ports.length === 0 ? (
            <p>It has reported no HDMI port.</p>
          ) : (
            <>
              <p>Its HDMI ports leave the set a Frame can be connected to:</p>
              <ul aria-label="Its HDMI ports">
                {ports.map((port) => <li key={port}>{port}</li>)}
              </ul>
            </>
          )}
          <p>No undo, even after re-imaging: its id comes from its serial. To replace a Node, disconnect its Frames instead.</p>
          <Field label={`Type ${node} to confirm`}>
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

/** Ended, and not every Frame was: this dialog resends nothing, so it says how to go on. */
export const SOME_LEFT = "Close this, see which Frames the Node still feeds, and disconnect those again.";

/** Under DISCONNECT_ALL while the Node feeds a Frame. */
export const RETIRE_LATER = "Retire is offered once this Node feeds no Frame.";

export interface DisconnectAllRequest {
  /** "Node 3f2a9c" */
  node: string;
  deviceId: string;
  targets: readonly { frameId: string; name: string; generation: number; port: string; scenes: readonly string[] }[];
}

interface EquipmentSnapshot {
  inventory?: {
    frames?: { id: string; name?: string | null; generation: number }[];
  };
  runtime?: unknown;
}

/** Captured when the dialog opens: each bound port's Frame with its generation and live Scenes. */
export function disconnectAllRequest(snapshot: object | null, node: string, deviceId: string): DisconnectAllRequest {
  const read = snapshot as EquipmentSnapshot | null;
  const frames = read?.inventory?.frames ?? [];
  const targets = (outputStates(snapshot, deviceId) as { outputId: string; state: string; frameId: string | null }[])
    .filter((entry) => entry.state === "bound" && entry.frameId !== null)
    .flatMap((entry) => {
      const frame = frames.find((candidate) => candidate.id === entry.frameId);
      if (frame === undefined) return [];
      const runs = liveRunsFor(read?.runtime as Parameters<typeof liveRunsFor>[0], frame.id) as { scene_id: string }[];
      return [Object.freeze({
        frameId: frame.id,
        name: frame.name || UNKNOWN_FRAME,
        generation: frame.generation,
        port: portName(entry.outputId),
        scenes: Object.freeze([...new Set(runs.map((run) => run.scene_id))]),
      })];
    });
  return Object.freeze({ node, deviceId, targets: Object.freeze(targets) });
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
 * "Disconnect every Frame from <node>?", lists each Frame (port, live Scenes), confirm
 * `disconnectAllAction(n)` (danger); always ends, the dialog then its outcome: `{ title:
 * "Disconnected K of N Frames from <node>", each: { label: "Result for each Frame", lines: ["<name>:
 * <label>", …] }, ended: what to do about those it still feeds, if any }`. A conflict is never resent; an
 * unknown stops the rest.
 */
export function DisconnectAllDialog({ request, writes, refresh, onClose, finalFocus }: DisconnectAllDialogProps): React.JSX.Element {
  const send = async () => {
    const results = await writes.unbindAll(request.targets.map(({ frameId, generation }) => ({ frameId, generation })));
    await reread(refresh);
    const named = new Map(request.targets.map((target) => [target.frameId, target.name]));
    const done = results.filter((result) => result.outcome === "done").length;
    return {
      title: `Disconnected ${done} of ${results.length} ${results.length === 1 ? "Frame" : "Frames"} from ${nodeSaid(request.node)}`,
      each: { label: "Result for each Frame",
        lines: results.map((result) => `${named.get(result.frameId) ?? UNKNOWN_FRAME}: ${result.label}`) },
      ended: results.some((result) => result.outcome !== "done" && result.outcome !== "already") ? SOME_LEFT : undefined,
    };
  };
  const count = request.targets.length;
  return (
    <SaveDialog title={`Disconnect every Frame from ${nodeSaid(request.node)}?`} action={disconnectAllAction(count)} danger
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
