import React, { useCallback, useRef } from "react";

import { apiWrite } from "./apiWrite.js";
import { useConfirm } from "./ConfirmAction.jsx";
import { frameLabel, frameList } from "./domain/fed-frame.ts";
import { FrameQuestions } from "./domain/frame-questions.tsx";
import { OverrideBanners } from "./domain/override-banners.tsx";
import { EndedLines, PlayingCard } from "./domain/playing-card.tsx";
import { useScenePhotos } from "./domain/scene-card.tsx";
import { backToNormal } from "./homeCommands.js";
import { explainPrecedence } from "./join.js";
import { WhyNothingNew } from "./MediaPipeline.jsx";
import { MediaCardList, MediaCardListItem } from "./patterns/media-card.tsx";
import { PrecedenceExplanation } from "./PrecedenceExplanation.jsx";
import { UNKNOWN_MESSAGE } from "./sendOutcome.js";
import { SHOW_KEYS } from "./showNowModel.js";
import { ShowNowFlow } from "./ShowNowFlow.jsx";
import { runRows } from "./showState.js";
import { playing, PLAYING } from "./showWords.js";
import { zoneNote } from "./timeWords.js";
import { useMutate } from "./useMutate.js";
import { HeadingLevel } from "./ui/section.tsx";

const EMPTY = [];

/**
 * What plays now (Bead 16; pass 2 slice 3 §9–§11; flow design §7 J7 and "See what is showing and why"),
 * on the Now page:
 *
 *  1. SHOW NOW — the Show-now flow (ShowNowFlow.jsx), Scene → Review → "Show for 1 hour". It is always
 *     mounted, so its draft and activation key outlive every step and section change; while its route
 *     shows a step, the rest is hidden.
 *  2. PLAYING — the served Runs (runtime.current.runs; showState.js `runRows`), a card each
 *     (domain/playing-card.tsx), then what ended in the last day. Finish asks for a natural end; Stop now
 *     cancels and goes through ConfirmAction. The page never says "Run": that is Central's word.
 *  3. FRAMES — every Frame with its status, what plays there and why (domain/frame-questions.tsx).
 *
 * The cards are Central's intent, never a readback of what a panel shows (R2): each Frame's chip says that.
 * Every write wraps the shared `useMutate()` hook (primitive #7), so Plane A refreshes exactly once after it.
 *
 * @param {{snapshot: object|null, route: import("./routes.js").Route|null,
 *          navigate: (route: import("./routes.js").Route, options?: {replace?: boolean}) => void,
 *          recentScene: {sceneId: string, seq: number}|null,
 *          markDraft: (section: string, dirty: boolean) => void}} props
 */
export function RunsRegion({ snapshot, route, navigate, recentScene, markDraft }) {
  const regionRef = useRef(/** @type {HTMLElement|null} */ (null));
  // After a stop, or when its opener is gone, the region takes focus.
  const focusRegion = () => regionRef.current?.focus();
  const { open, confirmation } = useConfirm(focusRegion, focusRegion);
  const mutate = useMutate();
  const rows = runRows(snapshot);
  const definitions = snapshot?.runtime?.definitions;
  const photos = useScenePhotos(
    rows.live.map(({ run }) => definitions?.[run.scene_id]).filter(Boolean),
    snapshot?.media?.sources ?? EMPTY,
  );
  const inFlow = SHOW_KEYS.fromRoute(route) !== null;

  const finishRun = useCallback(
    (runId) => mutate(() => apiWrite(`/v1/operator/runs/${encodeURIComponent(runId)}/finish`, { method: "POST" })),
    [mutate],
  );

  // Each Show now's banner, as Home draws it, with Back to normal (the same finish: natural completion).
  const ways = { takeover: (override) => mutate(() => backToNormal(override.id)) };

  return (
    <section ref={regionRef} tabIndex={-1} className="showrunner__flat" role="region" aria-label={PLAYING.region}>
      {/* While Show now runs, its own title is the heading (follow-ups D1). */}
      <h2 className="showrunner__region-title" hidden={inFlow}>{PLAYING.region}</h2>
      <HeadingLevel level={3}>
      <ShowNowFlow snapshot={snapshot} route={route} navigate={navigate} recentScene={recentScene} markDraft={markDraft} />

      <div className="showrunner__flat" hidden={inFlow}>
        {snapshot?.home != null && <OverrideBanners home={snapshot.home} now={snapshot.readAt ?? null} ways={ways} />}
        {rows.live.length === 0 ? (
          <p className="run-control__empty">{PLAYING.none}</p>
        ) : (
          <MediaCardList label={PLAYING.region} rows>
            {rows.live.map((row) => (
              <MediaCardListItem key={row.run.run_id}>
                <PlayingCard row={row} snapshot={snapshot} photos={photos(definitions?.[row.run.scene_id])}
                  onFinish={() => finishRun(row.run.run_id)} onStop={(event) => open(event, stopRequest(snapshot, row))} />
              </MediaCardListItem>
            ))}
          </MediaCardList>
        )}
        <EndedLines rows={[...rows.completed, ...rows.cancelled].sort((a, b) => b.run.ended_at - a.run.ended_at)}
          snapshot={snapshot} />
        <FrameQuestions snapshot={snapshot}
          why={(id) => (
            <PrecedenceExplanation listLabel="Contribution precedence"
              explanation={explainPrecedence(snapshot?.runtime, id, frameLabel(snapshot, id))} />
          )}
          nothingNew={(id) => <WhyNothingNew snapshot={snapshot} frameId={id} />} />
        <p className="program-scheduling__zone">{zoneNote()}</p>
      </div>
      {confirmation("run-control__status-line")}
      </HeadingLevel>
    </section>
  );
}

/**
 * Stop one Scene (§9): captured when the dialog opens. It cancels its Run now, skipping the outro, and the
 * child Runs stop too (central/runtime.py `_cancel`).
 */
function stopRequest(snapshot, { run, frames }) {
  const said = {
    scene: run.scene_id,
    frames: frames.length > 0 ? frameList(snapshot, frames) : "its Frames",
  };
  return {
    key: `cancel:${run.run_id}`,
    title: playing("stopTitle", said),
    confirmLabel: PLAYING.stopConfirm,
    body: <p>{playing("stopBody", said)}</p>,
    run: async () => {
      const result = await apiWrite(`/v1/operator/runs/${encodeURIComponent(run.run_id)}/cancel`, { method: "POST" });
      if (result.ok) return { state: "done", message: playing("stopped", said) };
      if (result.status >= 500) return { state: "unknown", message: UNKNOWN_MESSAGE };
      return { state: "refused", message: playing("notStopped", { reason: result.error ?? result.status }) };
    },
  };
}
