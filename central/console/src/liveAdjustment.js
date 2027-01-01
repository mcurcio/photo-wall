import { useCallback, useEffect, useRef, useState } from "react";

import { apiWrite } from "./apiWrite.js";
import { isBound } from "./join.js";
import { LIGHTING_REFUSAL_WORDS } from "./domain/frame-lighting/model";
import { POSITION_RESTORE_WORDS, TRIAL_REFUSAL_WORDS } from "./domain/trial-refusals";
import { beginBody, draftBody } from "./trialBodies";
import { draftKey, fitOf, useDraft } from "./useDraft.js";
import { useMutate } from "./useMutate.js";

/*
 * A Frame's live adjustment (the Frame page's Position tab): the operator's draft of the
 * Frame's position, its fit, and its lighting (its mat, lights and paper; useDraft.js, decision
 * 0028), and the live session that shows both on the Frame's Display while that tab is open. Every
 * request that hands Central a draft carries both, `{calibration, lighting}`, the lighting whole,
 * and Done saves both. Central calls the session a calibration trial
 * (central/fleet/node_calibration.py); none of that wording reaches the page.
 *
 * THE DRAFT IS THE OPERATOR'S, THE SESSION ONLY SHOWS IT. A draft carries its base, the saved
 * revision it was made from (useDraft.js), and every request that hands Central a draft sends
 * that base: `begin` with a changed draft, `edit`, and `renew`. So a draft outlives any number
 * of sessions (a tab revisited, a page hidden and shown again, a handover) and still cannot
 * overwrite a save made elsewhere: Central refuses a draft whose base is no longer the saved
 * revision. A session begun for an unchanged draft starts at the saved calibration, which the
 * draft then adopts (with its revision), so the draft follows saves made elsewhere.
 *
 * THE SESSION RUNS WHILE THE TAB IS OPEN AND SHOWN. `open` true (the Position tab is
 * shown for a bound Frame whose Node serves live adjustment) and the browser tab visible begins a
 * session; the page then sends the draft as it changes, and every TICK_MS asks Central to keep
 * the session (`keepalive`), which also reads whether the Node has shown the latest change.
 * Central ends a session it has not heard from within its idle window, so a closed page ends it
 * within seconds; `open` turning false, the browser tab hidden or the page unmounting ends it
 * at once, and a session still being begun or changed when that happens is ended as its answer
 * arrives. RENEW_BEFORE_S before Central's hard limit the page hands the session over with
 * `renew`, which ends it and begins the next one at the draft in one step: the Display never
 * shows the saved calibration in between and no other window can begin in a gap. The remaining
 * time is the served hard deadline minus the served touch time (both Central's clock, so only
 * their difference is used), less the time since the answer arrived on this browser's own
 * clock (never comparing the two clocks). A session that ends anyway while the tab is open (the
 * Node restarted, a Done) is begun again with the draft.
 *
 * WHAT THE SESSION SHOWS (`heldKey`) is the draft this page last sent and Central took, never Central's
 * answer compared with it: Central may answer the same draft written another way (an absent value
 * spelled out, a paper profile under today's recipe), and a page that read that as a change would send
 * it again at every tick, so the Node would never be asked for one change long enough to confirm it.
 *
 * REFUSALS. Most pass: the page keeps the session and keeps trying, and the words go away once
 * a later answer succeeds (the Node not having shown the latest change goes once it has). A few
 * stop it until the operator answers (STOPPING: someone saved meanwhile; the Frame lost its
 * Node): the session is ended and the page waits for Revert. No value is refused for itself: the
 * Position is a box, which always lies on its screen, and the lighting is checked by its own
 * bounds before it is drafted.
 *
 * RESTORE (`restore`) loads a Position history entry (historyApi.js) into the session: it waits for a
 * loop request in flight like Done, names the session's sequence (tried once more after a
 * `trial_sequence_conflict`, once a keepalive has read the session again), and on success the draft's
 * fit and lighting become the answer's while the draft keeps its own base revision, so a save made
 * elsewhere meanwhile still stops it (a stopping refusal). The operator still presses Done.
 *
 * DONE (`save`) is offered only once the Node has shown the latest change (Central refuses it
 * otherwise). Pressed while a handover is on its way, it waits until the Node shows the next session
 * (`awaitShown`); an edit made meanwhile cancels it, and Done is offered again for the edit. REVERT
 * ends the session and returns the draft to the saved calibration and lighting. Both are the
 * operator's: `busy` is true only while one runs, never for the loop's own requests, and each
 * waits for a loop request in flight rather than being dropped.
 */

/** How often a live session is kept (`keepalive`): the Position and Picture tabs share it. */
export const TICK_MS = 500;
const EDIT_DELAY_MS = 180;
const RENEW_BEFORE_S = 15;
const RETRY_MS = 2000;
const SHOW_WAIT_MS = 5000; // how long Done asks again for a change the Node has not shown

/**
 * Central's refusals, in the operator's words: the trial's, a Restore's entry's and a draft
 * lighting's, each table over its generated union (domain/trial-refusals.ts, frame-lighting).
 */
const REFUSALS = { ...TRIAL_REFUSAL_WORDS, ...POSITION_RESTORE_WORDS, ...LIGHTING_REFUSAL_WORDS };

/** A refusal's words (REFUSALS); a code outside Central's vocabularies (a lost request, an answer
 * outside its shape) in a general sentence. */
export function refusalWords(code) {
  return code === NO_ANSWER ? NO_ANSWER_WORDS : REFUSALS[code] ?? "Photo Wall refused the change.";
}
const NO_ANSWER = "no_answer";
const NO_ANSWER_WORDS = "Photo Wall's server did not answer.";
// The refusals that stop the live adjustment until the operator presses Revert.
const STOPPING = new Set([
  "trial_baseline_revision_changed", "calibration_revision_conflict", "calibration_trial_baseline_changed",
  "trial_frame_unbound",
]);
const NOT_PRESENTED = "trial_latest_not_presented";
// Begin is refused while another session for this Frame runs (another window, or this page's
// own a moment ago); Central ends an abandoned one within seconds, so it is tried again.
const BUSY = "trial_already_active";

// The pages left with changes not kept, by Frame, and when (this browser's clock, epoch
// seconds, only ever shown): the next visit says the Display went back to the saved values then.
const leftUnsaved = new Map();
// The `end` this browser last sent for each Frame's sessions, until it is answered: a `begin`
// for the same Frame waits for it, so a Revert or a quick return to the tab (or the page) never
// races its own end and reads it as someone else's session.
const ending = new Map();

/** The Node has presented the session's latest change. */
const isPresented = (row) => row.presented_sequence === row.sequence && row.presented_sha256 === row.candidate_sha256;

/** The draft the served session `next` shows, as a `draftKey` (WHAT THE SESSION SHOWS): the one just
 * `sent` for it, the one already held while it is the same change of the same session (a keepalive),
 * else what Central serves (a session begun at the saved values, a Restore). */
function heldBy(next, sent, before) {
  if (next === null) return null;
  if (sent != null) return draftKey(sent.calibration, sent.lighting);
  if (before.row?.trial_id === next.trial_id && before.row.sequence === next.sequence) return before.heldKey;
  return draftKey(next.calibration, next.lighting);
}

/** The browser tab is shown (the Page Visibility API). */
export function useVisible() {
  const [visible, setVisible] = useState(() => document.visibilityState !== "hidden");
  useEffect(() => {
    const update = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  return visible;
}

/**
 * @typedef {import("./useDraft.js").Trying} Draft   `{fit, lighting}`: the Frame fit (its box) and lighting being tried
 * @typedef {import("./useDraft.js").Fit} Fit
 * @typedef {import("./useDraft.js").Box} Box
 * @typedef {import("./useDraft.js").Lighting} Lighting
 * @typedef {"checking"|"not_admitted"|"unavailable"|"unbound"|"idle"|"connecting"|"waiting"
 *           |"stopped"|"sending"|"shown"} Phase
 *   `not_admitted`: the Node did not start from Photo Wall, so Central offers it no live
 *   adjustment (Central's capability `not_admitted`); `waiting`: another session for
 *   this Frame is running; `stopped`: a refusal stopped it until Revert; `sending`: the latest
 *   change is not shown yet; `shown`: the Node has presented it.
 * @typedef {{words: string, code: string, stops: boolean}} Problem
 *   `code` is Central's, for a Details disclosure only.
 */

/**
 * @param {{frameId: string, frame: object|undefined, open: boolean}} props
 * @returns {{draft: Draft, change: (box: Box) => {valid: boolean, reason?: string},
 *            changeLighting: (lighting: Lighting) => void, dirty: boolean, phase: Phase, error: Problem|null, busy: boolean,
 *            ack: {revision: number, at: number}|null, latest: number|null,
 *            done: () => Promise<boolean>, revert: () => Promise<void>, retry: () => void,
 *            restore: (entryId: string) => Promise<{ok: true}|{ok: false, error: string}>,
 *            savedAt: number|null, leftAt: number|null}}
 *   `change` takes the Position editor's whole box (useDraft.js `changeFit`).
 *   `latest` is the number of the change last made (null with no session); `ack` the newest
 *   one the Node presented and when (Central's clock, seconds), so Done is offered only when
 *   they match. `savedAt` and `leftAt` are this browser's clock (epoch seconds, shown only,
 *   never compared with a served time): the last Done Central accepted, and when a previous
 *   visit left this Frame with changes not kept.
 */
export function useFrameAdjustment({ frameId, frame, open }) {
  const committed = frame?.calibration ?? null;
  const { trying: draft, dirty, readDraft, changeFit, changeLighting, clearDraft, adopt } =
    useDraft(frameId, committed, frame?.lighting ?? null);
  const bound = isBound(frame);
  const generation = frame?.generation ?? null;
  const path = `/v1/operator/frames/${encodeURIComponent(frameId)}/calibration-trials`;
  const mutate = useMutate();
  const visible = useVisible();

  const [capability, setCapability] = useState(/** @type {string|null} */ (null));
  const [retries, setRetries] = useState(0);
  useEffect(() => {
    let current = true;
    setCapability(null);
    if (!bound) return undefined;
    apiWrite(`/v1/operator/frames/${encodeURIComponent(frameId)}/calibration-capability`, { method: "GET" })
      .then((result) => { if (current) setCapability(result.ok ? result.data?.mode ?? "unavailable" : "unavailable"); })
      .catch(() => { if (current) setCapability("unavailable"); });
    return () => { current = false; };
  }, [frameId, generation, bound, retries]);

  const live = open && visible && bound && capability === "native_trial";
  const [row, setRow] = useState(/** @type {object|null} */ (null));
  const [heldKey, setHeldKey] = useState(/** @type {string|null} */ (null));
  const [error, setError] = useState(/** @type {Problem|null} */ (null));
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [savedAt, setSavedAt] = useState(/** @type {number|null} */ (null));
  const [leftAt, setLeftAt] = useState(/** @type {number|null} */ (null));
  // Read by the loop between renders. `flight` is the request in flight (one at a time);
  // `acting` holds the loop while an operator's Done or Revert runs. `row` and `error` are written
  // here as they change, never from a render, and the draft is read with `readDraft`: a render may
  // come after the loop's next step.
  const state = useRef({ row: null, heldKey: null, received: 0, flight: null, acting: false, error: null, waitUntil: 0,
    editAt: 0, resync: false, live, mounted: true });
  state.current.live = live;

  /** The session as served; `sent` is the draft Central took with this answer, if the request carried one. */
  const keep = useCallback((next, sent = null) => {
    const held = heldBy(next, sent, state.current);
    state.current.row = next;
    state.current.heldKey = held;
    state.current.received = performance.now();
    setRow(next);
    setHeldKey(held);
  }, []);
  const fail = useCallback((code) => {
    const problem = { words: refusalWords(code), code, stops: STOPPING.has(code) };
    state.current.error = problem;
    setError(problem);
  }, []);
  const end = useCallback((session) => {
    const done = apiWrite(`${path}/${session.trial_id}`, {
      method: "POST", body: { operation: "end", expected_sequence: session.sequence },
    }).catch(() => {}).finally(() => {
      if (ending.get(path) === done) ending.delete(path);
    });
    ending.set(path, done);
    return done;
  }, [path]);

  /** The draft as Central takes it: its fit with its base, the saved revision it was made from,
   * and its whole lighting. */
  const payload = useCallback(() => {
    const { trying, base } = readDraft();
    return draftBody({ revision: base, fit: trying.fit }, trying.lighting);
  }, [readDraft]);

  /** One request; null when it failed (the problem is set) or the page went away. `candidate`
   * is the draft (`payload()`), or none for the saved values (begin) or none to send (keepalive, save). */
  const send = useCallback(async (operation, candidate) => {
    const current = state.current;
    const before = current.row;
    const begin = operation === "begin";
    const body = begin ? beginBody(candidate) : {
      operation, expected_sequence: before.sequence, ...(candidate ?? {}),
    };
    const request = () => apiWrite(begin ? path : `${path}/${before.trial_id}`, { method: "POST", body });
    let result;
    try {
      result = operation === "save" ? await mutate(request) : await request();
    } catch {
      if (current.mounted && current.live) fail(NO_ANSWER);
      current.resync = !begin;
      if (begin) current.waitUntil = performance.now() + RETRY_MS;
      return null;
    }
    if (!current.mounted || !current.live) {
      // The tab or the page was left while this was in flight: a session it began or kept is
      // ended now, with the sequence it answered.
      if (result.ok && result.data?.state === "active") end(result.data);
      return null;
    }
    if (!result.ok) {
      if (begin && result.error === BUSY) {
        current.waitUntil = performance.now() + RETRY_MS;
        setWaiting(true);
        return null;
      }
      const code = result.error ?? `http_${result.status}`;
      fail(code);
      if (begin) current.waitUntil = performance.now() + RETRY_MS;
      if (STOPPING.has(code) && current.row?.state === "active") {
        end(current.row);
        keep(null);
      }
      // After a refusal the session as served may have moved on: read it before editing again.
      current.resync = !begin;
      return null;
    }
    setWaiting(false);
    keep(result.data, result.data.state === "active" ? candidate : null);
    const passing = current.error;
    const shown = isPresented(result.data);
    if (passing !== null && !passing.stops && (passing.code !== NOT_PRESENTED || shown)) {
      current.error = null;
      setError(null);
    }
    return result.data;
  }, [path, keep, fail, end, mutate]);

  /** Runs `work` as the one request in flight. */
  const fly = useCallback(async (work) => {
    const flight = work();
    state.current.flight = flight;
    try {
      await flight;
    } finally {
      if (state.current.flight === flight) state.current.flight = null;
    }
  }, []);

  // The loop: one step decides the next request from the session as last served.
  const step = useCallback(() => {
    const current = state.current;
    if (!current.live || current.flight !== null || current.acting || current.error?.stops) return;
    fly(async () => {
      const session = current.row;
      if (session === null || session.state !== "active") {
        if (performance.now() < current.waitUntil) return;
        while (ending.has(path)) await ending.get(path);
        if (!state.current.live) return;
        const changed = readDraft().dirty;
        const begun = await send("begin", changed ? payload() : undefined);
        // A session begun for an unchanged draft is at the saved calibration and lighting: adopt them.
        if (begun !== null && !changed && !readDraft().dirty) adopt(begun.calibration, begun.lighting);
        return;
      }
      if (current.resync) {
        current.resync = false;
        await send("keepalive");
        return;
      }
      const left = session.hard_expires_at - session.touched_at - (performance.now() - current.received) / 1000;
      if (left < RENEW_BEFORE_S) {
        await send("renew", payload());
        return;
      }
      if (draftKey(readDraft().trying) !== state.current.heldKey) {
        if (performance.now() < current.editAt) return;
        await send("edit", payload());
        return;
      }
      await send("keepalive");
    });
  }, [fly, send, adopt, path, payload, readDraft]);

  useEffect(() => {
    if (!live) return undefined;
    step();
    const timer = setInterval(step, TICK_MS);
    return () => clearInterval(timer);
  }, [live, step]);

  // A draft change is sent shortly after the operator stops changing it.
  const changeKey = draftKey(draft);
  useEffect(() => {
    if (!live) return undefined;
    state.current.editAt = performance.now() + EDIT_DELAY_MS;
    const timer = setTimeout(step, EDIT_DELAY_MS + 10);
    return () => clearTimeout(timer);
  }, [changeKey, live, step]);

  // Leaving the tab, hiding the browser tab or leaving the page ends the session now
  // (Central's idle window is the net).
  useEffect(() => {
    if (live) return undefined;
    const session = state.current.row;
    if (session?.state === "active") end(session);
    keep(null);
    setWaiting(false);
    return undefined;
  }, [live, end, keep]);
  useEffect(() => {
    const current = state.current;
    current.mounted = true;
    if (leftUnsaved.has(frameId)) {
      setLeftAt(leftUnsaved.get(frameId));
      leftUnsaved.delete(frameId);
    }
    return () => {
      current.mounted = false;
      if (current.row?.state === "active") end(current.row);
      if (readDraft().dirty) leftUnsaved.set(frameId, Date.now() / 1000);
    };
  }, [frameId, end, readDraft]);

  /** An operator's action: waits for the loop's request in flight, holds the loop meanwhile. */
  const act = useCallback(async (work) => {
    const current = state.current;
    if (current.acting) return undefined;
    current.acting = true;
    setBusy(true);
    try {
      while (current.flight !== null) await current.flight.catch(() => {});
      let outcome;
      await fly(async () => { outcome = await work(); });
      return outcome;
    } finally {
      current.acting = false;
      if (current.mounted) setBusy(false);
    }
  }, [fly]);

  const active = row?.state === "active";
  const changed = active && changeKey !== heldKey;
  const presented = active && row.presented_sequence != null && row.presented_sha256 === row.candidate_sha256;
  const latest = active ? row.sequence + (changed ? 1 : 0) : null;
  const ack = presented ? { revision: row.presented_sequence, at: row.presented_at ?? null } : null;
  const shown = latest !== null && ack?.revision === latest;

  /** @type {Phase} */
  let phase;
  if (!bound) phase = "unbound";
  else if (capability === null) phase = "checking";
  else if (capability === "not_admitted") phase = "not_admitted";
  else if (capability !== "native_trial") phase = "unavailable";
  else if (!open || !visible) phase = "idle";
  else if (error?.stops) phase = "stopped";
  else if (waiting) phase = "waiting";
  else if (!active) phase = "connecting";
  else phase = shown ? "shown" : "sending";

  /**
   * Keeps the session until the Node shows it; true when Done may save. It asks again after a request
   * that failed in passing, and starts no new one after SHOW_WAIT_MS: Central's refusal then says why
   * nothing was kept. An edit made after the press cancels this Done (the loop sends the edit, and Done
   * is offered for it): Done keeps only what it was pressed on.
   */
  const awaitShown = useCallback(async () => {
    const current = state.current;
    const until = performance.now() + SHOW_WAIT_MS;
    while (current.mounted && current.live && current.row !== null) {
      const session = current.row;
      if (session.state !== "active") {
        fail(NOT_PRESENTED); // it ended unseen; the loop begins another with the draft
        return false;
      }
      if (draftKey(readDraft().trying) !== state.current.heldKey) return false;
      if (isPresented(session) || performance.now() >= until) return true;
      const kept = await send("keepalive");
      if (kept === null || !isPresented(kept)) await new Promise((resolve) => { setTimeout(resolve, TICK_MS); });
    }
    return false;
  }, [send, fail, readDraft]);

  const done = useCallback(() => act(async () => {
    if (!await awaitShown()) return false;
    const result = await send("save");
    if (result?.state !== "saved") return false;
    setSavedAt(Date.now() / 1000);
    adopt(result.saved_calibration, result.saved_lighting);
    return true;
  }), [act, awaitShown, send, adopt]);
  // Revert also clears a refusal: the next session begins at the saved calibration, which the
  // draft adopts.
  const revert = useCallback(() => act(async () => {
    const session = state.current.row;
    keep(null);
    if (session?.state === "active") await end(session);
    clearDraft();
    state.current.error = null;
    setError(null);
    state.current.waitUntil = 0;
  }), [act, end, keep, clearDraft]);
  /**
   * Restore a Position history entry into the draft (see RESTORE above). `trial_ended` while no
   * session runs; a refusal's code otherwise (`refusalWords`).
   * @param {string} entryId
   * @returns {Promise<{ok: true}|{ok: false, error: string}>}
   */
  const restore = useCallback(async (entryId) => (await act(async () => {
    const current = state.current;
    for (let attempt = 0; ; attempt += 1) {
      const session = current.row;
      if (session === null || session.state !== "active") return { ok: false, error: "trial_ended" };
      let result;
      try {
        result = await apiWrite(`${path}/${session.trial_id}/restores`, {
          method: "POST", body: { entry_id: entryId, expected_sequence: session.sequence },
        });
      } catch {
        return { ok: false, error: NO_ANSWER };
      }
      if (!current.mounted || !current.live) return { ok: false, error: "trial_ended" };
      if (result.ok) {
        keep(result.data);
        // The draft becomes the answer's fit and lighting; its base (the saved revision it was made
        // from) stays the draft's own.
        changeFit(fitOf(result.data.calibration));
        changeLighting(result.data.lighting);
        return { ok: true };
      }
      const code = result.error ?? `http_${result.status}`;
      if (code === "trial_sequence_conflict" && attempt === 0 && await send("keepalive") !== null) continue;
      // The session as served may have moved on: read it before editing again.
      current.resync = true;
      return { ok: false, error: code };
    }
  })) ?? { ok: false, error: "busy" }, [act, path, keep, changeFit, changeLighting, send]);
  const retry = useCallback(() => {
    state.current.error = null;
    setError(null);
    state.current.waitUntil = 0;
    if (capability !== "native_trial") setRetries((count) => count + 1);
  }, [capability]);

  return {
    draft, change: changeFit, changeLighting, dirty, phase, error, busy, ack, latest, savedAt, leftAt,
    done, revert, retry, restore,
  };
}
