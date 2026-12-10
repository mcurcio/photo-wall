import { useCallback, useEffect, useRef } from "react";
import type * as React from "react";

import { callApi } from "../apiWrite.js";
import { CONSTANTS } from "../generated/contract";
import type { AppRestartsView, AppRestartView, FrameStatus } from "../generated/contract";
import { hostEpoch, useNodeDevice } from "../nodeRead.js";
import { Note } from "../patterns/fact-row";
import { type HistoryDay, HistoryList, type HistoryRow } from "../patterns/history-list";
import { ProblemCard } from "../patterns/problem-card";
import { SaveDialog } from "../patterns/save-dialog";
import { type ProgressStepView, StepProgress } from "../patterns/step-progress";
import { usePolledRead } from "../polledRead.js";
import { dayLabel, timeOfDay } from "../timeWords.js";
import { Button } from "../ui/button";
import { Inline, Stack } from "../ui/stack";
import { ACTION_WORDS, piReports } from "./frame-status";
import { type PiAsk, piAsks } from "./pi-asks";
import { REBOOT_WORDS, rebootBackAt, type RebootRecord, rebootState, rebootSteps } from "./reboot";
import { RESTART_FAILURES, RESTART_ORDER, RESTART_REFUSALS, RESTART_STEPS } from "./restart-words";

export type { PiAsk } from "./pi-asks";

/**
 * The two things the console asks of a Pi, from Home and from the Pi's own page (decision 0036,
 * G3): **Restart app** and **Reboot the Pi**, each acknowledged, never shown as done before the
 * Pi's report, and drawn as `StepProgress` with Central's time for each step. Neither is ever
 * repeated by the console: a step that does not happen says so, with Retry as a new request a
 * person makes. And the reboots Central recorded for a Pi, as a history (`RebootHistory`).
 *
 * Restart app is Central's `app-restarts` route (central/fleet/app_restart.py): one POST with a
 * request id (a double tap is one request), then its progress read from the same address. Reboot
 * goes through the fleet's ONE send path (fleetCommands.js `askReboot`, handed in as `AskReboot`
 * by the routes: homeCommands.js, fleetRoutes.jsx), confirmed first: it blacks every Frame of the
 * Pi for minutes and cannot be taken back. A reboot's words, steps and "back" are
 * domain/reboot.ts's.
 *
 * How far each request got is kept in domain/pi-asks.ts, outside the pages, so leaving a page and
 * coming back, or opening the Pi from Home, shows the same steps and asks nothing again.
 */

/** The Pi's node read as the reboot's send path judges it (nodeRead.js `useNodeDevice`). */
type NodeRead = ReturnType<typeof useNodeDevice>;

/** What Central answered a reboot request: taken, with the host-line start it was frozen with and
 * its command id (an earlier press's, when that press's lost answer was re-sent); or why not, in
 * words. */
export type RebootAnswer = { refused: string } | { taken: true; hostEpoch: string | null; commandId: string };

/** Ask a Pi to reboot through the fleet's one send path (fleetCommands.js `askReboot`). */
export type AskReboot = (request: { deviceId: string; requestId: string; node: NodeRead }) => Promise<RebootAnswer>;

// --- Restart app.

const restartsPath = (deviceId: string) => CONSTANTS.APP_RESTARTS_PATH.replace("{device_id}", encodeURIComponent(deviceId));

type Sent = { ok: true } | { ok: false; error: string };
type RestartRead = { ok: true; view: AppRestartsView } | { ok: false; error: string };

/** Why a request was not taken; a code this console does not know is never shown as it is. */
function refusalWords(error: string): string {
  if (error === "unreachable") return "Central did not answer. Nothing was asked of the Pi.";
  return (RESTART_REFUSALS as Record<string, string | undefined>)[error] ?? "Central did not take the request.";
}

/** A restart's four steps for `StepProgress`: reported ones done with their time, the next one
 * awaited (or failed, where it stopped), the rest not yet. A request Central did not take
 * (`refusedNote`) stopped at its first step: nothing is awaited. */
export function restartSteps(view: AppRestartView | null, failureNote: string | undefined, refusedNote?: string): ProgressStepView[] {
  if (refusedNote !== undefined) {
    return RESTART_ORDER.map((step, index) => (index === 0 ? { label: RESTART_STEPS[step], state: "failed", note: refusedNote }
      : { label: RESTART_STEPS[step], state: "waiting" }));
  }
  const at = new Map((view?.steps ?? []).map((step) => [step.step, step.at]));
  const next = RESTART_ORDER.find((step) => at.get(step) == null) ?? null;
  return RESTART_ORDER.map((step) => {
    const time = at.get(step) ?? null;
    if (time !== null) return { label: RESTART_STEPS[step], state: "done", at: timeOfDay(time) };
    if (step !== next) return { label: RESTART_STEPS[step], state: "waiting" };
    return view?.state === "failed" ? { label: RESTART_STEPS[step], state: "failed", note: failureNote }
      : { label: RESTART_STEPS[step], state: "current" };
  });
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

/** Restart app in progress: the request sent once, then its four steps as Central records them.
 * Coming back to it (domain/pi-asks.ts) sends nothing again: it reads where the restart stands. */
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
    <ProgressCard title={`Restarting the photo app on ${ask.pi}`} ask={ask} onClose={onClose}
      closable={refused !== null || state !== "in_progress"}
      steps={restartSteps(restart, failure, refused ?? undefined)}
      problem={refused !== null || state === "failed" ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "alarm", label: "Not restarted", receipt: null }}
          what={refused ?? failure ?? "The restart did not finish."}
          doing="Photo Wall does not try again by itself."
          action={{ label: "Retry", onAction: () => onRetry(ask) }} />
      ) : undefined} />
  );
}

// --- Reboot the Pi.

export interface RebootProgressProps extends PiProgressProps {
  /** The status Central serves for each of the Pi's Frames now (empty: it feeds none). */
  statuses: readonly (FrameStatus | null)[];
  /** The Pi's own page, for a reboot that did not come back; null on that page itself (no link). */
  piHref: string | null;
  askReboot: AskReboot;
}

/** Reboot the Pi: confirmed first, sent through the fleet's one send path, then its steps. */
function RebootProgress({ ask, statuses, piHref, askReboot, onChanged, onClose }: RebootProgressProps) {
  const node = useNodeDevice(ask.deviceId, { cadenceMs: PROGRESS_CADENCE_MS });
  // Nothing is sent before the dialog is answered (domain/pi-asks.ts `confirming`).
  const sent = ask.phase !== "confirming";
  // Set the moment the request is taken, before the dialog's own close: closing it then keeps the ask.
  const taken = useRef(false);
  // A Pi that feeds Frames is back when they report again; one that feeds none, when its host
  // line is on a later start than the one the request was sent on (domain/reboot.ts).
  const feeds = ask.frameIds.length > 0 ? "frames" : "none";
  // Whether the Pi's Frames were seen not reporting since the request: only then does "reporting"
  // mean they came back, never that the reboot has not started yet. Kept with the ask, so it is
  // still known after the page was left and shown again.
  const { seenDown, requestId } = ask;
  const reporting = statuses.length > 0 && statuses.every((status) => piReports(status));
  const listed = (node.read as { reboot_commands?: RebootRecord[] } | null)?.reboot_commands ?? [];
  const record = listed.find((command) => command.command_id === ask.requestId) ?? null;
  const accepted = record !== null && rebootState(record) === "accepted";
  const wentDown = sent && accepted && feeds === "frames" && !reporting && !seenDown;
  useEffect(() => {
    if (wentDown) piAsks.update(requestId, { seenDown: true });
  }, [wentDown, requestId]);
  const back = sent && accepted ? rebootBackAt(feeds === "frames" ? { feeds, seenDown, statuses }
    : { feeds, sentEpoch: ask.hostEpoch, epochNow: hostEpoch(node.read), readAt: node.readAt }) : null;
  const done = back !== null;
  useEffect(() => {
    if (done) onChanged();
  }, [done, onChanged]);

  const send = async (): Promise<string | null> => {
    // Kept through the page going away while the request is on its way (domain/pi-asks.ts `dropUnsent`).
    piAsks.sending(requestId);
    const answer = await askReboot({ deviceId: ask.deviceId, requestId, node });
    piAsks.sent(requestId, !("refused" in answer));
    if ("refused" in answer) return answer.refused;
    taken.current = true;
    // The ask follows the request Central took: its steps are that command's.
    piAsks.update(requestId, { phase: "waiting", hostEpoch: answer.hostEpoch, requestId: answer.commandId });
    void node.refresh();
    onChanged();
    return null;
  };

  if (!sent) {
    return (
      <SaveDialog title={`Reboot ${ask.pi}?`} action={ACTION_WORDS["reboot-pi"]} danger onSave={send}
        onClose={() => { if (!taken.current) onClose(ask); }}>
        {() => (
          <Note>
            {ask.frameNames.length > 0
              ? `Every Frame this Pi feeds goes dark for a few minutes while it restarts: ${ask.frameNames.join(", ")}. It cannot be taken back.`
              : "The Pi restarts, which takes a few minutes. It cannot be taken back."}
          </Note>
        )}
      </SaveDialog>
    );
  }
  const steps = rebootSteps(record, back, node.readAt, feeds);
  const failed = steps.find((step) => step.state === "failed");
  return <RebootSteps ask={ask} steps={steps} failed={failed} done={done} piHref={piHref} onClose={onClose} />;
}

/** A sent reboot's steps; once it is back or stopped, the request has ended. */
function RebootSteps({ ask, steps, failed, done, piHref, onClose }: {
  ask: PiAsk; steps: ProgressStepView[]; failed: ProgressStepView | undefined; done: boolean; piHref: string | null;
  onClose: (ask: PiAsk) => void;
}) {
  const ended = done || failed !== undefined;
  const { requestId } = ask;
  useEffect(() => {
    if (ended) piAsks.update(requestId, { phase: "ended" });
  }, [ended, requestId]);
  return (
    <ProgressCard title={`Rebooting ${ask.pi}`} ask={ask} onClose={onClose} closable={done || failed !== undefined}
      steps={steps}
      problem={failed !== undefined ? (
        <ProblemCard scope="action" variant="inline" subject={ask.pi} live
          verdict={{ severity: "alarm", label: "Not back", receipt: null }}
          what={`The reboot stopped at “${failed.label}”: ${failed.note ?? ""}`}
          doing="Photo Wall does not try again by itself."
          action={piHref === null ? undefined : { label: "Open the Pi", href: piHref }} />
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
export function PiProgress(props: RebootProgressProps) {
  const { ask, statuses, piHref, askReboot, onChanged, onRetry, onClose } = props;
  return ask.kind === "restart-app"
    ? <RestartProgress ask={ask} onChanged={onChanged} onRetry={onRetry} onClose={onClose} />
    : <RebootProgress ask={ask} statuses={statuses} piHref={piHref} askReboot={askReboot}
      onChanged={onChanged} onRetry={onRetry} onClose={onClose} />;
}

/** What a tile says while its Pi has a request Central took and the Pi has not finished: "Restart requested". */
export const REQUESTED_WORDS: Record<PiAsk["kind"], string> = {
  "restart-app": "Restart requested",
  "reboot-pi": "Reboot requested",
};

// --- The reboots Central recorded.

export interface RebootHistoryProps {
  /** The node read's `reboot_commands`, newest first; null while not read. */
  records: readonly RebootRecord[] | null;
  /** Why there is no read (nodeRead.js `nodeUnknown`), shown while `records` is null. */
  unread: string | null;
  /** A read in flight with nothing read yet: the list's skeleton. */
  busy: boolean;
}

export const REBOOTS_TITLE = "Reboots";
export const NO_REBOOT = "No reboot recorded for this Pi.";

/** One record as a history row: its state in REBOOT_WORDS, who asked and when it was answered,
 * and every value Central served under Details. No Restore: a record of requests. */
function rebootRow(record: RebootRecord): HistoryRow {
  const answered = record.answered_at === null ? null : timeOfDay(record.answered_at);
  const by = typeof record.by === "string" ? record.by : null;
  const summary = [by === null ? null : `asked by ${by}`, answered === null ? null : `answered ${answered}`]
    .filter((part) => part !== null).join(" · ");
  return {
    id: record.command_id,
    time: timeOfDay(record.requested_at),
    what: REBOOT_WORDS[rebootState(record)],
    notKept: false,
    summary: summary === "" ? "Not answered yet" : summary,
    details: [
      { label: "Requested", value: `${dayLabel(record.requested_at)} ${timeOfDay(record.requested_at)}` },
      { label: "Answered", value: record.answered_at === null ? "Not yet"
        : `${dayLabel(record.answered_at)} ${timeOfDay(record.answered_at)}` },
      ...(by === null ? [] : [{ label: "Asked by", value: by }]),
      ...(typeof record.reason === "string" ? [{ label: "Reason", value: record.reason }] : []),
      { label: "Command", value: record.command_id },
    ],
  };
}

/** The records as the list's days, newest first, by the house's day. */
function rebootDays(records: readonly RebootRecord[]): HistoryDay[] {
  const days: { label: string; rows: HistoryRow[] }[] = [];
  for (const record of records) {
    const label = dayLabel(record.requested_at);
    const row = rebootRow(record);
    if (days.at(-1)?.label === label) days.at(-1)!.rows.push(row);
    else days.push({ label, rows: [row] });
  }
  return days;
}

/**
 * Every reboot Central recorded for this Pi, as a `HistoryList` titled "Reboots" (its own Section),
 * grouped by day, newest first. Each row: time requested; `what` = REBOOT_WORDS[rebootState(r)];
 * summary "asked by <by>" and "answered <time>" when served; Details: Requested, Answered,
 * Asked by, Reason (when served), Command (the id). No Restore. Empty: "No reboot recorded for
 * this Pi."; unread: its words as the list's problem.
 */
export function RebootHistory({ records, unread, busy }: RebootHistoryProps) {
  // A served list of the wrong shape (a payload that drifted) throws inside the list's own Section,
  // so its boundary says so and the rest of the page stands, as every section's does.
  let days: HistoryDay[] = [];
  let drifted: unknown = null;
  try {
    days = records === null ? [] : rebootDays(records);
  } catch (error) {
    drifted = error;
  }
  const problem = drifted !== null ? <Drifted error={drifted} />
    : records === null && unread !== null && !busy ? <Note>{`Not read: ${unread}.`}</Note> : undefined;
  return (
    <HistoryList title={REBOOTS_TITLE} intro="Every reboot asked of this Pi, newest first, as Central recorded it."
      days={days} empty={records === null ? "" : NO_REBOOT} busy={busy} problem={problem} />
  );
}

/** Throws its error while rendering, inside the Section's error boundary (ui/section.tsx). */
function Drifted({ error }: { error: unknown }): never {
  throw error;
}
