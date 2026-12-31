import React, { useEffect, useState } from "react";

import { frameLabel } from "./domain/fed-frame.ts";
import { readCandidates } from "./candidatesApi.js";
import { rankedContributions } from "./join.js";
import { sourceName } from "./sourceNames.js";
import {
  checkCounts,
  mediaNow,
  sourceState,
  whyNothingNew,
  workerLoad,
  workerState,
} from "./mediaHealth.js";
import { FactRow, Note } from "./patterns/fact-row.tsx";
import { sourcePool } from "./photoSourcesApi.js";
import { playing } from "./showWords.js";
import { lastCompleteWords } from "./sourceWords.js";
import { Disclosure } from "./ui/disclosure.tsx";

/**
 * Where the photos come from (pass 2 slice 3 §14; roadmap 4), at the end of the Now page: Central's
 * background service and each Photo source's check, one line each, from the media read Plane A already
 * fetches. Closed, since Home and Hardware say a trouble; its line says when there is one.
 *
 * @param {{snapshot: object|null}} props
 */
export function MediaPipeline({ snapshot }) {
  const now = mediaNow(snapshot);
  const health = snapshot?.media?.health ?? null;
  const worker = workerState(health);
  const sources = (snapshot?.media?.sources ?? []).map((source) => ({ source, state: sourceState(source, now) }));
  // A check that is running is not a trouble; a state Central did not serve is.
  const trouble = snapshot?.media != null
    && (worker?.state !== "ok" || sources.some(({ state }) => ["failed", "incomplete", "unknown"].includes(state.state)));
  return (
    <section role="region" aria-label="Media pipeline">
      <Disclosure summary={trouble ? "Where the photos come from: something needs a look" : "Where the photos come from"}>
        <p className="showrunner__region-note">
          Central fetches photos from the photo library and prepares them; the Frames get them only from Central.
        </p>
        <FactRow label="Central's background service" tone={worker === null ? "unknown" : "reported"}
          band={worker !== null && worker.severity !== "ok" ? worker.severity : null}>
          <span aria-label="Media worker">{worker === null ? "Its state was not served." : worker.label}</span>
        </FactRow>
        {worker !== null && worker.state !== "ok" && <FactRow label="Jobs and cache" tone="reported">{workerLoad(health)}</FactRow>}
        {sources.length === 0 ? <Note>No Photo sources yet.</Note> : (
          <ul className="media-pipeline__sources" aria-label="Source checks">
            {sources.map(({ source, state }) => (
              <li key={source.source_ref} aria-label={`Check of ${sourceName(source)}`}>
                <FactRow label={sourceName(source)} tone="reported" band={state.severity === "ok" ? null : state.severity}>
                  {checkLine(source.check ?? null, state, now)}
                </FactRow>
              </li>
            ))}
          </ul>
        )}
      </Disclosure>
    </section>
  );
}

/** One Source's check in one line: its state, which says how far a running check has read, and, after one that
 * did not end well, its last complete one. */
function checkLine(check, state, now) {
  const ended = ["failed", "incomplete"].includes(state.state);
  return [state.label, ended ? lastCompleteWords(check, now) : null].filter(Boolean).join(" · ");
}

/**
 * Each of `refs`' pools as "Why nothing new?" judges them: its photos and whether its check is
 * running, read once per ref list and again when a served check moves on.
 */
function usePools(refs, sources) {
  const [pools, setPools] = useState({});
  const key = JSON.stringify(refs.map((ref) => [ref,
    sources.find((source) => source.source_ref === ref)?.check ?? null]));
  useEffect(() => {
    let current = true;
    const wanted = JSON.parse(key).map(([ref]) => ref);
    Promise.all(wanted.map(async (ref) => [ref, await sourcePool(ref)])).then((answers) => {
      if (!current) return;
      setPools(Object.fromEntries(answers.filter(([, answer]) => answer.ok).map(([ref, { pool }]) => [ref, {
        photos: pool.in_pool.photos + pool.in_pool.videos,
        checking: pool.check?.state === "checking" || pool.check?.state === "never_checked",
      }])));
    });
    return () => { current = false; };
  }, [key]);
  return pools;
}

/**
 * "Why nothing new on <frame>?" (§14): its own group, beside the ranked Why
 * list and never inside it. Each step is a served fact; the first one that is
 * not ok is marked "Stops here". "Check this frame" reads the frame's
 * candidates on demand and tallies the standing Central serves for each.
 *
 * @param {{snapshot: object|null, frameId: string}} props
 */
export function WhyNothingNew({ snapshot, frameId }) {
  const [check, setCheck] = useState(/** @type {object|null} */ (null));
  const [checking, setChecking] = useState(false);
  const [winner] = rankedContributions(snapshot?.runtime, frameId);
  const pools = usePools(winner?.source_refs ?? [], snapshot?.media?.sources ?? []);
  const steps = whyNothingNew(snapshot, frameId, check, pools);
  const title = playing("nothingTitle", { frame: frameLabel(snapshot, frameId) });

  const runCheck = async () => {
    const [winner] = rankedContributions(snapshot?.runtime, frameId);
    setChecking(true);
    try {
      const reads = await Promise.all(
        // At the winning Scene's crop limit (roadmap 5a), as the Planner judges its photos.
        (winner?.source_refs ?? []).map((ref) => readCandidates(ref, frameId, winner?.selection?.crop_limit)),
      );
      setCheck({ counts: checkCounts(reads) });
    } catch (error) {
      setCheck({ error: error instanceof Error ? error.message : "the request did not complete" });
    } finally {
      setChecking(false);
    }
  };

  return (
    <div className="why-chain" role="group" aria-label={title}>
      <h3 className="why-chain__title">{title}</h3>
      <ol className="why-chain__steps" aria-label="Steps">
        {steps.map((step) => (
          <li
            key={step.title}
            className={`why-chain__step why-chain__step--${step.state}`}
            aria-current={step.stops ? "step" : undefined}
          >
            {step.stops && <strong className="why-chain__stop">Stops here. </strong>}
            <span className="why-chain__step-title">{`${step.title} `}</span>
            {step.text}
            {step.title === "Check this frame" && step.state !== "skip" && (
              <button type="button" disabled={checking} onClick={runCheck}>
                {check === null ? "Check this frame" : "Check again"}
              </button>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}
