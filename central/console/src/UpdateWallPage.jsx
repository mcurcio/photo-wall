import React, { useCallback, useEffect, useRef, useState } from "react";

import { useConfirm } from "./ConfirmAction.jsx";
import { FactLine } from "./domain/fact-line.tsx";
import { frameLabel, frameSaid } from "./domain/fed-frame.ts";
import { readinessWords, wallOn, wallPrevious } from "./domain/releases/model";
import { newestReboot, rebootNamed } from "./domain/reboot.ts";
import { fact, words } from "./facts.js";
import { heldReboot, rebootRequest, rebootTarget, sendReboot } from "./fleetCommands.js";
import { Stepper } from "./flow/Stepper.jsx";
import { useNodeDevice } from "./nodeRead.js";
import { EntityHeader } from "./patterns/entity-header.tsx";
import { Note } from "./patterns/fact-row.tsx";
import { RecordRow, RecordRows } from "./patterns/record-rows.tsx";
import { piHref } from "./players.js";
import { sendWallVersion, useReleaseRead, WALL_SCOPE, wallSettled, wallVersionWords } from "./releases.js";
import { formatRoute } from "./routes.js";
import {
  availableFrames,
  downloadWait,
  freezeRollout,
  journeyStep,
  journeyTarget,
  keepCount,
  keepPause,
  keepPlan,
  keepRow,
  nextReboot,
  putConfirmation,
  rolloutMembers,
  rowSettled,
  SELECT_ALONE,
  statedLayers,
  wentBackFrom,
} from "./updateWall.js";
import { Button } from "./ui/button.tsx";
import { Link } from "./ui/link.tsx";
import { Section } from "./ui/section.tsx";
import { Inline, Stack } from "./ui/stack.tsx";

// The verbs' homes (Part E §25): this page is their client, never their replacement.
const RELEASES = formatRoute({ section: "releases" });
const KEEP_ACTIVE_MS = 5000;
const KEEP_IDLE_MS = 15000;
const HOSTS_COMING_BACK_MS = 5000;
const NOT_READ = Object.freeze({ read: null, readAt: null, error: null });

/** The steps in the order the operator meets them (§25a). */
const STEP_LABELS = Object.freeze([{ id: "choose", label: "Choose" }, { id: "keeping", label: "Put on the wall" }, { id: "done", label: "Done" }]);
const STEP_OF = Object.freeze({ paused: "keeping" });

const pausedWords = (version) => "Paused means this page sends no more reboots. Every Node already starts "
  + `${version} from its next start on: any Node that restarts for any reason, a power cut included, starts it then.`;
// The Put confirmation carries WALL_SCOPE; Choose and Paused, which do not render it, carry `KEEP_SCOPE`.
const KEEP_SCOPE = `These are the Nodes this console knows. ${WALL_SCOPE}`;
const PUT_UNKNOWN = "Outcome unknown: Central did not answer. The next read of the Nodes' versions decides; "
  + "rebooting starts only if it shows every Node on this release.";
const HIDDEN = "the tab was hidden; this page sends no reboots while it is not shown";
const KEEP_THEN = "When you confirm, this page reboots these Nodes one at a time, each after the "
  + "previous one is back:";
const COUNT_FACT = fact({ kind: "set", value: "each Node that states this release's version, on another start if this page "
  + "rebooted it, and its Player running, with its Frames as available as before" });

/** The step strip: where the journey is, re-derived from the reads on every render. */
function Steps({ step }) {
  const current = STEP_OF[step] ?? step;
  return <Stepper steps={STEP_LABELS} current={current} />;
}

/**
 * One Keep row's node read: mounted per planned Node while the target is selected, each its
 * own polled read (5 s for the active row, 15 s otherwise), reported up to the page.
 */
function KeepProbe({ entry, active, register, onRead }) {
  const node = useNodeDevice(entry.deviceId, { cadenceMs: active ? KEEP_ACTIVE_MS : KEEP_IDLE_MS });
  useEffect(() => {
    register(entry.deviceId, node);
  });
  useEffect(() => {
    onRead(entry.deviceId, { read: node.read, readAt: node.readAt, error: node.error });
  }, [entry.deviceId, node.read, node.readAt, node.error, onRead]);
  return null;
}

/**
 * The journey for one target release. Its memory is only what Central cannot serve
 * (updateWall.js); everything else is derived on each render.
 */
function Journey({ tag, skippedIds, snapshot, bootFacts, hosts, navigate, say, message }) {
  const releases = useReleaseRead();
  const { open, confirmation } = useConfirm(null);
  const read = releases.read;
  const target = read == null ? null : journeyTarget(read, tag);
  const selected = target !== null && target.deployable && wallOn(read, tag);
  const plan = keepPlan(snapshot, bootFacts);

  // Keep: rolling, the reboots this page sent, the operator's skips, each row's read.
  const [rolling, setRolling] = useState(false);
  const rollingRef = useRef(false);
  rollingRef.current = rolling;
  const rollingSince = useRef(/** @type {number|null} */ (null));
  const [pause, setPause] = useState(/** @type {{reason: string, deviceId?: string}|null} */ (null));
  // Skips are the operator's choices, so they live in the URL (§25a); the rollout a
  // confirmation named is frozen here, and rolling reboots only its Nodes.
  const skipped = new Set(skippedIds);
  const [frozen, setFrozen] = useState(/** @type {ReadonlyArray<import("./updateWall.js").PlanEntry>|null} */ (null));
  const frozenRef = useRef(frozen);
  frozenRef.current = frozen;
  const routeOf = (change = {}) => ({ section: "releases", flow: "update", id: tag, skipped: [...skipped], ...change });
  const sentRef = useRef(/** @type {Map<string, import("./updateWall.js").SentReboot>} */ (new Map()));
  const [, setSentVersion] = useState(0);
  const sendingRef = useRef(false);
  const hooksRef = useRef(new Map());
  const [probeReads, setProbeReads] = useState(/** @type {Record<string, object>} */ ({}));
  // A Put whose answer was lost: the first read started after it settles whether rolling
  // starts (only on that read showing every Node on the target, §6.5).
  const [pendingPut, setPendingPut] = useState(
    /** @type {{named: ReadonlyArray<import("./updateWall.js").PlanEntry>, after: number}|null} */ (null));
  const register = useCallback((deviceId, node) => hooksRef.current.set(deviceId, node), []);
  const onRead = useCallback((deviceId, value) => {
    // What Central last said of this page's own reboot: a later one of the same Node replaces it in the read.
    const sent = sentRef.current.get(deviceId);
    const own = sent === undefined ? null : rebootNamed(value.read, sent.request.body.command_id);
    if (own !== null) sentRef.current.set(deviceId, { ...sent, reboot: own });
    setProbeReads((previous) => ({ ...previous, [deviceId]: value }));
  }, []);

  const nowMs = performance.now();
  // No rows until the snapshot the plan comes from is read: no completion is claimed from no reads.
  const members = rolloutMembers(plan, frozen, skipped);
  const rows = selected && snapshot != null ? members.map(({ entry, member }) => {
    const sent = sentRef.current.get(entry.deviceId) ?? null;
    return keepRow({ node: probeReads[entry.deviceId] ?? NOT_READ, layers: statedLayers(hosts, entry.deviceId), snapshot,
      deviceId: entry.deviceId, target, sent, skipped: member === "skipped", outside: member === "outside",
      wentBack: wentBackFrom(read, entry.deviceId, tag),
      waitedMs: sent !== null ? nowMs - sent.atMs : rolling && rollingSince.current !== null ? nowMs - rollingSince.current : 0 });
  }) : null;
  const step = journeyStep({ releases: read, rows }, { tag }, { rolling });

  // A Node coming back is known by the shell's fleet host read: it is read now and then every 5 s until
  // the Node is back, rather than at its own pace.
  const comingBack = rows !== null && rows.some((entry) => entry.state === "coming_back");
  const refreshHosts = hosts?.refresh;
  useEffect(() => {
    if (!comingBack || refreshHosts === undefined) return undefined;
    void refreshHosts();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refreshHosts();
    }, HOSTS_COMING_BACK_MS);
    return () => clearInterval(timer);
  }, [comingBack, refreshHosts]);

  const stop = useCallback((reason, extra = {}) => {
    setRolling(false);
    setPause({ reason, ...extra });
  }, []);

  // Rolling advances only while the tab is visible: hiding it pauses the rollout.
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState !== "visible" && rollingRef.current) stop(HIDDEN);
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, [stop]);

  // The one reboot this page sends next (updateWall.js `nextReboot`), through `sendReboot`.
  const rebootNext = async (deviceId) => {
    // Only a Node of the frozen rollout: nothing else is ever rebooted by this page.
    const entry = frozenRef.current?.find((candidate) => candidate.deviceId === deviceId);
    const node = hooksRef.current.get(deviceId);
    if (entry === undefined || node === undefined) return;
    sendingRef.current = true;
    try {
      const latest = node.latest();
      const request = rebootRequest(rebootTarget(latest), newestReboot(latest.read),
        latest.readAt, { commandId: crypto.randomUUID(), reason: "update-wall" });
      if ("refused" in request) {
        stop(`${entry.name}: ${request.refused}`, { deviceId });
        return;
      }
      // What it states and which of its Frames are available now: what it is held to when it is back.
      const boot = statedLayers(hosts, deviceId)?.node.boot ?? null;
      const available = Object.freeze(availableFrames(snapshot, deviceId));
      const result = await sendReboot(entry.deviceId, request, node);
      if (heldReboot(request, result) !== null) {
        sentRef.current.set(deviceId, { request, atMs: performance.now(), boot, available, reboot: null });
        setSentVersion((version) => version + 1);
      }
      if (result.outcome !== "done" && result.outcome !== "already") stop(`${entry.name}: ${result.message}`, { deviceId });
      void node.refresh();
    } finally {
      sendingRef.current = false;
    }
  };

  const waiting = target === null || !target.deployable ? null : downloadWait(target);
  const rowsKey = rows === null ? "" : rows.map((entry) => `${entry.deviceId}:${entry.state}:${entry.pause ?? ""}`).join("|");
  useEffect(() => {
    if (step.step !== "keeping" || rows === null) return;
    if (frozenRef.current === null) {
      stop("no confirmation has named the Nodes to reboot");
      return;
    }
    const why = keepPause(rows);
    if (why !== null) {
      stop(`${members.find(({ entry }) => entry.deviceId === why.deviceId)?.entry.name ?? "A Node"}: ${why.reason}`,
        { deviceId: why.deviceId });
      return;
    }
    // The first reboot waits for Central's download (§6.5); the rows stay Waiting meanwhile.
    if (waiting !== null) return;
    const next = nextReboot(rows);
    if (next === null || sendingRef.current || sentRef.current.has(next)) return;
    void rebootNext(next);
    // The rows are compared by their key: a read that changes no row sends nothing new.
  }, [step.step, rowsKey, waiting]);

  const start = () => {
    setPause(null);
    rollingSince.current = performance.now();
    setRolling(true);
  };
  // Rolling starts only over a frozen rollout. Without one (a reload, or a target put on
  // elsewhere), Resume first confirms, naming the Nodes it will reboot, in order.
  const resume = (event) => {
    if (frozenRef.current !== null) {
      start();
      return;
    }
    const named = freezeRollout(plan, skipped);
    open(event ?? null, {
      key: `journey-resume-${named.map((entry) => entry.deviceId).join(",")}`,
      title: "Reboot these Nodes one at a time?",
      body: (
        <>
          <p>{KEEP_THEN}</p>
          <PlanNames snapshot={snapshot} plan={plan} skipped={skipped} />
          <p>A Node not named here is never rebooted by this page.</p>
        </>
      ),
      confirmLabel: "Reboot one at a time",
      run: async () => {
        setFrozen(named);
        frozenRef.current = named;
        start();
        return { state: "done", message: "Rebooting one at a time" };
      },
    });
  };
  const retry = (deviceId) => {
    sentRef.current.delete(deviceId); // re-derived from Central's reads; its outstanding fence still holds
    setSentVersion((version) => version + 1);
    resume();
  };
  // A skip replaces the URL (no history step); its hashchange is dispatched synchronously, so
  // the new route lands in the same render as a resume below.
  const skip = (deviceId) => {
    if (!skipped.has(deviceId)) navigate(routeOf({ skipped: [...skipped, deviceId] }), { replace: true });
    if (pause?.deviceId === deviceId) resume();
  };
  // Choose: the operator may skip any Node before Keep sends anything, and take it back.
  const toggleSkip = (deviceId) => navigate(routeOf({
    skipped: skipped.has(deviceId) ? [...skipped].filter((id) => id !== deviceId) : [...skipped, deviceId],
  }), { replace: true });

  // A lost Put answer settles on the first read started after it: rolling starts only when
  // that read shows every Node on the target; anything else forgets it.
  useEffect(() => {
    if (pendingPut === null || releases.seq <= pendingPut.after || releases.read === null) return;
    if (wallSettled(tag, releases.read).outcome === "done") {
      setFrozen(pendingPut.named);
      frozenRef.current = pendingPut.named;
      start();
    }
    setPendingPut(null);
  }, [pendingPut, releases.seq, releases.read]);

  // Put vX on the wall (§6.5, R7): ONE confirmation naming the reboot cost, then every Node's
  // version through its one send function. Rolling starts on a done outcome, holds on unknown
  // until the next read settles it, and never starts on changed or refused.
  const onPut = (event) => {
    // The rollout this confirmation names, frozen as named: a Node that appears later is
    // never rebooted.
    const named = freezeRollout(plan, skipped);
    const dialog = putConfirmation(target);
    open(event, {
      key: `journey-put-${tag}`,
      title: dialog.title,
      body: (
        <>
          {dialog.lines.map((line) => <p key={line}>{line}</p>)}
          <PlanNames snapshot={snapshot} plan={plan} skipped={skipped} />
          {dialog.after.map((line) => <p key={line}>{line}</p>)}
        </>
      ),
      confirmLabel: dialog.confirmLabel,
      run: async () => {
        setPendingPut(null);
        const outcome = await sendWallVersion(tag, releases);
        if (outcome.outcome === "done") {
          setFrozen(named);
          frozenRef.current = named;
          start();
        } else if (outcome.outcome === "unknown") {
          setPendingPut({ named, after: releases.startedReads() });
        }
        void releases.refresh();
        return { state: outcome.outcome, message: outcome.outcome === "unknown" ? PUT_UNKNOWN : outcome.message };
      },
    });
  };

  // Undo (§6.5): every Node back on the version they all started before, no reboot. Its own
  // Update the wall then offers the reboots.
  const onUndo = (event) => {
    const previous = wallPrevious(read);
    if (previous === null) {
      say("Undo unavailable: the Nodes did not all start one release before.");
      return;
    }
    open(event, {
      key: `journey-undo-${previous}`,
      title: `Put release ${previous} back on every Node?`,
      body: (
        <>
          <p>{WALL_SCOPE}</p>
          <p>{SELECT_ALONE}</p>
        </>
      ),
      confirmLabel: `Put ${previous} back`,
      run: async () => {
        const outcome = await sendWallVersion(previous, releases);
        void releases.refresh();
        if (outcome.outcome === "done") navigate({ section: "releases", flow: "update", id: previous });
        return { state: outcome.outcome, message: outcome.message };
      },
    });
  };

  if (read === null) {
    return releases.error === null ? <p className="player__read-time">Release read: not read yet</p>
      : <FactLine label="Release read" fact={fact({ kind: "unknown", why: `Central did not answer (${releases.error.code})` })} />;
  }
  const putButton = target?.deployable === true && !selected && (
    <Inline><Button variant="primary" onClick={onPut}>{`Put ${tag} on the wall…`}</Button></Inline>
  );

  return (
    <>
      <Steps step={step.step} />
      {message !== null && <p className="roster__status-line" role="alert">{message}</p>}
      {confirmation("roster__status-line")}
      {step.step === "no_release" && (
        <p>{`Central's release catalog does not list release ${tag}. `}<Link href={RELEASES}>Releases</Link></p>
      )}
      {step.step === "rejected" && (
        <p>{`Central cannot put release ${tag} on the wall: Rejected: `
          + `${words(step.target.release.problem)}. `}<Link href={RELEASES}>Releases</Link></p>
      )}
      {step.step === "choose" && (
        <Section title="Choose" resetKey={releases.readAt}><Stack>
          {(() => {
            const value = readinessWords(step.target.release);
            return <FactLine label="Download" fact={value === null
              ? fact({ kind: "unknown", why: "Central did not serve whether it is downloaded" }) : fact({ kind: "set", value })} />;
          })()}
          <Note>{KEEP_SCOPE}</Note>
          <PlanChoice snapshot={snapshot} plan={plan} skipped={skipped} onToggle={toggleSkip} />
          {putButton}
        </Stack></Section>
      )}
      {(step.step === "keeping" || step.step === "paused") && (
        <Section title="Put on the wall" resetKey={null}><Stack>
          <p>{wallVersionWords(tag)}</p>
          <Note>{KEEP_SCOPE}</Note>
          {step.step === "paused" && (
            <>
              <p role="status">{`Paused · ${keepCount(rows)}`}</p>
              <FactLine label="On this release" fact={COUNT_FACT} />
              {pause !== null && <Note>{`Why: ${pause.reason}.`}</Note>}
              <Note>{pausedWords(tag)}</Note>
              {pendingPut !== null && <Note live>{PUT_UNKNOWN}</Note>}
              <Button onClick={(event) => resume(event)} disabled={pendingPut !== null}>Resume</Button>
            </>
          )}
          {step.step === "keeping" && (
            <>
              <p role="status">{`Rebooting one at a time · ${keepCount(rows)}`}</p>
              {waiting !== null && <Note>{waiting}</Note>}
              <FactLine label="On this release" fact={COUNT_FACT} />
              <Button onClick={() => stop("you stopped it")}>Stop</Button>
            </>
          )}
          <KeepRows members={members} rows={rows} snapshot={snapshot} pause={pause} sent={sentRef.current}
            onSkip={skip} onRetry={retry} />
        </Stack></Section>
      )}
      {step.step === "done" && (
        <Section title="Done" resetKey={null}><Stack>
          <p>{`Done · ${keepCount(rows)}`}</p>
          <FactLine label="On this release" fact={COUNT_FACT} />
          <KeepRows members={members} rows={rows} snapshot={snapshot} pause={null} sent={sentRef.current} />
          {wallPrevious(read) !== null && wallPrevious(read) !== tag && (
            <Button onClick={onUndo}>{`Undo: put release ${wallPrevious(read)} back…`}</Button>
          )}
        </Stack></Section>
      )}
      {selected && members.map(({ entry }, index) => (
        <KeepProbe key={entry.deviceId} entry={entry} register={register} onRead={onRead}
          active={rows !== null && rows.findIndex((candidate) => !rowSettled(candidate)) === index} />
      ))}
    </>
  );
}

/** The Frames a planned Node feeds: "Feeds Frame Fireplace, Frame Hall" (the Node may have the same name). */
const feeds = (entry, snapshot) => (entry.frames.length === 0 ? "Feeds no Frame"
  : `Feeds ${entry.frames.map(({ frameId }) => frameSaid(frameLabel(snapshot, frameId))).join(", ")}`);

/** The Keep plan named in the Keep confirmation, in reboot order, the skipped ones apart. */
function PlanNames({ plan, skipped, snapshot }) {
  const kept = plan.filter((entry) => !skipped.has(entry.deviceId));
  const left = plan.filter((entry) => skipped.has(entry.deviceId));
  return (
    <>
      <ol aria-label="Nodes this page reboots">
        {kept.map((entry) => <li key={entry.deviceId}>{`${entry.name} · ${feeds(entry, snapshot)}`}</li>)}
      </ol>
      {left.length > 0 && <p>{`Skipped: ${left.map((entry) => entry.name).join(", ")}.`}</p>}
    </>
  );
}

/** Choose: the Keep plan before anything is sent, each Node with Skip (or Include again). */
function PlanChoice({ plan, skipped, onToggle, snapshot }) {
  if (plan.length === 0) return <Note>This console knows no Node to reboot.</Note>;
  return (
    <RecordRows label="Nodes this page reboots, in order" ordered>
      {plan.map((entry) => {
        const out = skipped.has(entry.deviceId);
        return (
          <RecordRow key={entry.deviceId} name={entry.name} state={out ? "Skipped" : undefined} lines={[feeds(entry, snapshot)]}>
            <Inline>
              <Button onClick={() => onToggle(entry.deviceId)}>{out ? `Include ${entry.name}` : `Skip ${entry.name}`}</Button>
            </Inline>
          </RecordRow>
        );
      })}
    </RecordRows>
  );
}

/** The Keep plan, one row per Node: its state, a link to its home, and Skip or Retry. */
function KeepRows({ members, rows, snapshot, pause, sent, onSkip, onRetry }) {
  return (
    <RecordRows label="Nodes to keep it on">
      {members.map(({ entry }, index) => {
        const row = rows[index];
        const retry = onRetry && pause?.deviceId === entry.deviceId;
        const skip = onSkip && ((row.state === "waiting" && !sent.has(entry.deviceId)) || (retry && row.state !== "skipped"));
        return (
          <RecordRow key={entry.deviceId} name={entry.name} href={piHref(snapshot, entry.deviceId)} state={row.label}>
            {row.evidence !== undefined && <FactLine label="Evidence" fact={row.evidence} />}
            {(skip || retry) && (
              <Inline>
                {retry && <Button onClick={() => onRetry(entry.deviceId)}>{`Retry ${entry.name}`}</Button>}
                {skip && <Button onClick={() => onSkip(entry.deviceId)}>{`Skip ${entry.name}`}</Button>}
              </Inline>
            )}
          </RecordRow>
        );
      })}
    </RecordRows>
  );
}

/**
 * Fleet › Releases › Update the wall (Part E §25a, bead NU1):
 * `#/releases/update/<tag>[/skip/<device>…]`.
 * A client of the verbs' homes that adds no Central state and no verb.
 *
 * @param {{tag: string, skipped: string[], snapshot: object|null,
 *          bootFacts: object|null, hosts: import("./domain/hosts-read.ts").HostsRead|null, navigate: (route: import("./routes.js").Route) => void}} props
 */
export function UpdateWallPage({ tag, skipped, snapshot, bootFacts, hosts, navigate }) {
  const [message, setMessage] = useState(/** @type {string|null} */ (null));
  return (
    <Stack>
      <EntityHeader title={`Update the wall with release ${tag}`} back={{ text: "Releases", href: RELEASES }} />
      <Journey tag={tag} skippedIds={skipped} snapshot={snapshot} bootFacts={bootFacts} hosts={hosts} navigate={navigate}
        say={setMessage} message={message} />
    </Stack>
  );
}
