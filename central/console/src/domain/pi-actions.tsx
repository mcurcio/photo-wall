import { useCallback, useEffect, useRef } from "react";
import type * as React from "react";

import { callApi } from "../apiWrite.js";
import { CONSTANTS } from "../generated/contract";
import type { PlayerRestartsView } from "../generated/contract";
import { useNodeDevice } from "../nodeRead.js";
import { Note } from "../patterns/fact-row";
import { ProblemCard } from "../patterns/problem-card";
import { SaveDialog } from "../patterns/save-dialog";
import { type ProgressStepView, StepProgress } from "../patterns/step-progress";
import { usePolledRead } from "../polledRead.js";
import { Button } from "../ui/button";
import { Inline, Stack } from "../ui/stack";
import { ACTION_WORDS } from "./frame-status";
import { ASK_LATE } from "./ask-steps";
import { type PiAsk, piAsks } from "./pi-asks";
import { REBOOT_LATE_WHY, rebootNamed, rebootSteps, rebootWords } from "./reboot";
import { RESTART_FAILURES, RESTART_LATE_WHY, RESTART_REFUSALS, restartSteps } from "./restart-words";

export type { PiAsk } from "./pi-asks";

/**
 * The two things the console asks of a Pi, from Home and from the Pi's own page (decisions 0036, G3,
 * and 0038): **Restart Player** (Home's button says Restart app) and **Reboot the Pi**, each
 * acknowledged, never shown as done before the Node says so, and drawn as `StepProgress` with Central's
 * time for each step. Neither is ever repeated by the console: a step that does not happen says so,
 * with Retry (a restart) as a new request a person makes.
 *
 * Restart Player is Central's `player-restarts` route (central/fleet/player_restart.py): one POST with a
 * request id (a double tap is one request), then its progress read from the same address. Reboot
 * goes through the fleet's ONE send path (fleetCommands.js `askReboot`, handed in as `AskReboot`
 * by the routes: homeCommands.js, fleetRoutes.jsx), confirmed first: it blacks every Frame of the
 * Pi for minutes and cannot be taken back. A reboot's words and steps are
 * domain/reboot.ts's, and how it stands Central's.
 *
 * How far each request got is kept in domain/pi-asks.ts, outside the pages, so leaving a page and
 * coming back, or opening the Pi from Home, shows the same steps and asks nothing again.
 */

/** The Pi's node read as the reboot's send path judges it (nodeRead.js `useNodeDevice`). */
type NodeRead = ReturnType<typeof useNodeDevice>;

/** What Central answered a reboot request: taken, with its command id (an earlier press's,
 * when that press's lost answer was re-sent); or why not, in words. */
export type RebootAnswer = { refused: string } | { taken: true; commandId: string };

/** Ask a Pi to reboot through the fleet's one send path (fleetCommands.js `askReboot`). */
export type AskReboot = (request: { deviceId: string; requestId: string; node: NodeRead }) => Promise<RebootAnswer>;

// --- Restart Player.

const restartsPath = (deviceId: string) => CONSTANTS.PLAYER_RESTARTS_PATH.replace("{device_id}", encodeURIComponent(deviceId));

type Sent = { ok: true } | { ok: false; error: string };
type RestartRead = { ok: true; view: PlayerRestartsView } | { ok: false; error: string };

/** Why a request was not taken; a code this console does not know is never shown as it is. */
function refusalWords(error: string): string {
  if (error === "unreachable") return "Central did not answer. Nothing was asked of the Pi.";
  return (RESTART_REFUSALS as Record<string, string | undefined>)[error] ?? "Central did not take the request.";
}

// How often a request in progress is read again: often enough to see each step as it lands.
const PROGRESS_CADENCE_MS = 2000;
const RESTART_NOT_READ: RestartRead = { ok: true, view: { restart: null } };

export interface PiProgressProps {
  ask: PiAsk;
  /** Read the page again now: something was asked, or a step landed. */
  onChanged: () => void;
  /** Ask again, as a new request. */
  onRetry: (ask: PiAsk) => void;
  /** Put the progress away (finished, failed and read, or cancelled). */
  onClose: (ask: PiAsk) => void;
}

/** Restart Player in progress: the request sent once, then its four steps as Central records them. Past
 * Central's limit it has not come back: the Pi can be asked again, and this one goes on being read,
 * since a late answer still ends it. Coming back to it (domain/pi-asks.ts) sends nothing again: it reads where the restart stands. */
function RestartProgress({ ask, onChanged, onRetry, onClose }: PiProgressProps) {
  const { deviceId, requestId, phase } = ask;
  useEffect(() => {
    if (phase !== "sending") return;
    // Not undone when the page goes away: the answer is the store's to keep. The same request id
    // sent twice is one request at Central.
    void (callApi("answer", restartsPath(deviceId), { method: "POST", body: { request_id: requestId } }) as Promise<Sent>)
      .then((answer) => {
        piAsks.update(requestId, answer.ok ? { phase: "waiting" } : { phase: "ended", refused: answer.error });
        onChanged();
      });
  }, [deviceId, requestId, phase, onChanged]);
  const load = useCallback(
    () => callApi("view", restartsPath(deviceId), { method: "GET" }) as Promise<RestartRead>, [deviceId]);
  const taken = phase !== "sending" && ask.refused === null;
  const read = usePolledRead(load, { cadenceMs: PROGRESS_CADENCE_MS, skip: !taken, initial: RESTART_NOT_READ }).value;
  // Only this request's own restart: another one of this Pi is never read as this one's. Central
  // answers the Pi's newest only, so what it last said of this one is kept with the ask.
  const served = read.ok && read.view.restart?.request_id === requestId ? read.view.restart : null;
  useEffect(() => {
    if (served !== null) piAsks.update(requestId, { restart: served });
  }, [served, requestId]);
  const restart = served ?? ask.restart;
  const state = restart?.state ?? "in_progress";
  useEffect(() => {
    if (state === "in_progress") return;
    piAsks.update(requestId, { phase: "ended" });
    onChanged();
  }, [state, requestId, onChanged]);
  const failure = restart?.failure != null ? RESTART_FAILURES[restart.failure] : undefined;
  const refused = ask.refused !== null ? refusalWords(ask.refused) : null;
  return (
    <ProgressCard title={`Restarting the Player on ${ask.pi}`} ask={ask} onClose={onClose}
      closable={refused !== null || state !== "in_progress"}
      steps={restartSteps(restart, refused ?? undefined)}
      problem={refused !== null || state === "failed" ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "alarm", label: "Not restarted", receipt: null }}
          what={refused ?? failure ?? "The restart did not finish."}
          doing="Photo Wall does not try again by itself."
          action={{ label: "Retry", onAction: () => onRetry(ask) }} />
      ) : state === "late" ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "notice", label: ASK_LATE, receipt: null }}
          what={RESTART_LATE_WHY}
          doing="If it does, it still shows here. Photo Wall does not try again by itself."
          action={{ label: "Retry", onAction: () => onRetry(ask) }} />
      ) : undefined} />
  );
}

// --- Reboot the Pi.

/** What the dialog says where the hardware is called otherwise than on Home. */
export interface RebootWords {
  /** The confirm: "Reboot the Pi". */
  action: string;
  /** What it costs the Frames it feeds (none: empty). */
  cost: (frames: readonly string[]) => string;
}

const HOME_WORDS: RebootWords = {
  action: ACTION_WORDS["reboot-pi"],
  cost: (frames) => (frames.length > 0
    ? `Every Frame this Pi feeds goes dark for a few minutes while it restarts: ${frames.join(", ")}. It cannot be taken back.`
    : "The Pi restarts, which takes a few minutes. It cannot be taken back."),
};

export interface RebootProgressProps extends PiProgressProps {
  /** The Pi's own page, for a reboot that did not come back; null on that page itself (no link). */
  piHref: string | null;
  askReboot: AskReboot;
  /** Absent: Home's. */
  words?: RebootWords;
}

/** Reboot the Pi: confirmed first, sent through the fleet's one send path, then its steps as Central
 * judges them from what the Node itself says (domain/reboot.ts): the same whatever it feeds. Past
 * Central's limit it has not come back, and goes on being read, since a late answer still ends it. */
function RebootProgress({ ask, piHref, askReboot, words = HOME_WORDS, onChanged, onClose }: RebootProgressProps) {
  const node = useNodeDevice(ask.deviceId, { cadenceMs: PROGRESS_CADENCE_MS });
  const { requestId } = ask;
  // Set the moment the request is taken, before the dialog's own close: closing it then keeps the ask.
  const taken = useRef(false);
  // Only this request's own reboot; what Central last said of it is kept with the ask, since Central
  // answers the Node's newest only.
  const served = rebootNamed(node.read, requestId);
  useEffect(() => {
    if (served !== null) piAsks.update(requestId, { reboot: served });
  }, [served, requestId]);
  const reboot = served ?? ask.reboot;
  const state = reboot?.state ?? "in_progress";
  useEffect(() => {
    if (state === "in_progress") return;
    piAsks.update(requestId, { phase: "ended" });
    onChanged();
  }, [state, requestId, onChanged]);

  const send = async (): Promise<string | null> => {
    // Kept through the page going away while the request is on its way (domain/pi-asks.ts `dropUnsent`).
    piAsks.sending(requestId);
    const answer = await askReboot({ deviceId: ask.deviceId, requestId, node });
    piAsks.sent(requestId, !("refused" in answer));
    if ("refused" in answer) return answer.refused;
    taken.current = true;
    // The ask follows the request Central took: its steps are that command's.
    piAsks.update(requestId, { phase: "waiting", requestId: answer.commandId });
    void node.refresh();
    onChanged();
    return null;
  };

  // Nothing is sent before the dialog is answered (domain/pi-asks.ts `confirming`).
  if (ask.phase === "confirming") {
    return (
      <SaveDialog title={`Reboot ${ask.pi}?`} action={words.action} danger onSave={send}
        onClose={() => { if (!taken.current) onClose(ask); }}>
        {() => (
          <Note>{words.cost(ask.frameNames)}</Note>
        )}
      </SaveDialog>
    );
  }
  const action = piHref === null ? undefined : { label: "Open the Pi", href: piHref };
  return (
    <ProgressCard title={`Rebooting ${ask.pi}`} ask={ask} onClose={onClose} closable={state !== "in_progress"}
      steps={rebootSteps(reboot)}
      problem={reboot !== null && state === "failed" ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "alarm", label: "Not back", receipt: null }}
          what={`${rebootWords(reboot)}.`}
          doing="Photo Wall does not try again by itself."
          action={action} />
      ) : state === "late" ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "notice", label: ASK_LATE, receipt: null }}
          what={REBOOT_LATE_WHY}
          doing="If it does, it still shows here. Photo Wall does not try again by itself."
          action={action} />
      ) : undefined} />
  );
}

// --- Both.

interface ProgressCardProps {
  title: string;
  ask: PiAsk;
  steps: readonly ProgressStepView[];
  problem?: React.ReactNode;
  closable: boolean;
  onClose: (ask: PiAsk) => void;
}

/** One request's progress: its steps, its problem if it stopped, and Close once it has ended. */
function ProgressCard({ title, ask, steps, problem, closable, onClose }: ProgressCardProps) {
  return (
    <Stack label={title}>
      <Note>{title}</Note>
      <StepProgress label={title} steps={steps} />
      {problem}
      {closable && <Inline><Button variant="ghost" onClick={() => onClose(ask)}>Close</Button></Inline>}
    </Stack>
  );
}

/** One thing asked of a Pi, in progress. */
export function PiProgress({ ask, piHref, askReboot, words, onChanged, onRetry, onClose }: RebootProgressProps) {
  return ask.kind === "restart-app"
    ? <RestartProgress ask={ask} onChanged={onChanged} onRetry={onRetry} onClose={onClose} />
    : <RebootProgress ask={ask} piHref={piHref} askReboot={askReboot} words={words}
      onChanged={onChanged} onRetry={onRetry} onClose={onClose} />;
}

/** What a tile says while its Pi has a request Central took and the Pi has not finished: "Restart requested". */
export const REQUESTED_WORDS: Record<PiAsk["kind"], string> = {
  "restart-app": "Restart requested",
  "reboot-pi": "Reboot requested",
};
