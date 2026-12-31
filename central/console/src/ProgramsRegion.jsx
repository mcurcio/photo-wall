import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { apiWrite } from "./apiWrite.js";
import { useConfirm } from "./ConfirmAction.jsx";
import { UNKNOWN_MESSAGE } from "./sendOutcome.js";
import { useProblems } from "./Field.jsx";
import { FlowFrame } from "./flow/FlowFrame.jsx";
import { editKey, editedId } from "./flow/instance.js";
import { sameValue } from "./flow/draftState.js";
import { inStepOrder } from "./flow/steps.js";
import { useFlowDraft } from "./flow/useFlowDraft.js";
import { useFlowInstance, useFlowRefs } from "./flow/useFlowInstance.js";
import { NOT_CONFIRMED, useFlowWrite } from "./flow/useFlowWrite.js";
import { useSceneHandOver } from "./flow/useSceneHandOver.js";
import {
  buildProgram,
  NEW_PROGRAM_DRAFT,
  programDraftProblems,
  programEditDraft,
  REFUSAL_FIELDS,
  SCHEDULE_ADVANCED_FIELDS,
  SCHEDULE_FIELD_STEP,
  SCHEDULE_KEYS,
  SCHEDULE_STEPS,
  seedSchedule,
} from "./scheduleFlowModel.js";
import { priorityWords, ReviewStep, SceneStep, WhenStep } from "./ScheduleSteps.jsx";
import { programState } from "./showState.js";
import { whenWords } from "./timeWords.js";
import { useCardMutation } from "./useCardMutation.js";
import { PLAYING, SCHEDULE, schedule } from "./showWords.js";
import { useScenePhotos } from "./domain/scene-card.tsx";
import { Note } from "./patterns/fact-row.tsx";
import { MediaCard, MediaCardList, MediaCardListItem } from "./patterns/media-card.tsx";
import { SaveBar } from "./patterns/save-bar.tsx";
import { Button } from "./ui/button.tsx";
import { ActionRow } from "./ui/stack.tsx";
import { HeadingLevel } from "./ui/section.tsx";

const EMPTY = {};
const NONE = new Set();
const NO_SOURCES = [];

// Each step's heading: the one question it asks.
const HEADINGS = {
  scene: "Which Scene?",
  when: "When should it show?",
  review: SCHEDULE.reviewHeading,
};

/**
 * The Schedule section (flow design §7 J6, "Schedule it"; Power and the week): the region
 * "Schedules", with the Schedule cards and the Schedule flow, Scene → When → Review. The
 * console calls a Program a Schedule; every word it shows comes from showWords.js.
 *
 * A Program shows one Scene every week on its days, from its start to its end on the house
 * clock (central/runtime.py `Program`), at a priority. Central works out every window in the
 * house's time zone and serves each Program's current and next window
 * (`runtime.program_windows`); the console shows them and works out no times.
 *
 * THE CONTAINER. This component owns the flow's one draft (`useFlowDraft`) and never
 * unmounts (the shell keeps Show sections mounted, rule 2), so a step change, a section
 * change, a poll or the sign-in overlay cannot lose the draft.
 *
 * THE WRITES (central/program_routes.py). Create: one `POST /v1/operator/programs`; Central
 * names the Program. A create Central did not answer may have been stored: the flow stays on
 * Review and says so. Save: `PUT /v1/operator/programs/{id}` with the Program the editor
 * loaded (`expected`) and the draft (`next`); it applies from the next window (the window
 * playing now keeps its end). A 409 "changed" carries the stored Program: Reload reseeds the
 * draft from it. Save and apply now (`POST …/apply-now`, the same body, through the SaveBar on
 * an edit's Review): the window playing now finishes gracefully and the new rule plays at once.
 * Remove: `DELETE …?revision=N`; a playing window finishes gracefully. A
 * refusal code that names a field (no-days, unknown-scene, needs-place) returns to its step.
 *
 * @param {{snapshot: object|null, route: import("./routes.js").Route|null,
 *          navigate: (route: import("./routes.js").Route, options?: {replace?: boolean}) => void,
 *          recentScene: {sceneId: string, seq: number}|null,
 *          markDraft: (section: string, dirty: boolean) => void}} props
 */
export function ProgramsRegion({ snapshot, route, navigate, recentScene, markDraft }) {
  const definitions = snapshot?.runtime?.definitions ?? EMPTY;
  // Stored Programs are the runtime programs map, keyed by program_id
  // (central/operator_snapshot.py `runtime_document`).
  const programsMap = snapshot?.runtime?.programs ?? EMPTY;
  const programs = useMemo(
    () => Object.values(programsMap).sort((a, b) => a.name.localeCompare(b.name) || a.program_id.localeCompare(b.program_id)),
    [programsMap],
  );
  const programIds = useMemo(() => new Set(Object.keys(programsMap)), [programsMap]);
  const removal = useCardMutation();
  // Forget a removed Program's card receipt once a snapshot has shown it absent.
  useEffect(() => removal.retain(programIds), [programIds, removal.feedback, removal.retain]);

  const [current, setCurrent] = useState(null);       // the stored Program a 409 answered with
  const seed = useMemo(
    () => seedSchedule(recentScene?.sceneId ?? null, definitions,
      current === null ? programsMap : { ...programsMap, [current.program_id]: current }),
    [recentScene, definitions, programsMap, current],
  );
  const draft = useFlowDraft(seed);
  const value = draft.value ?? NEW_PROGRAM_DRAFT;
  const editingId = editedId(draft.key);
  const [reloaded, setReloaded] = useState(null);
  const [serverProblem, setServerProblem] = useState(null);

  const regionRef = useRef(/** @type {HTMLElement|null} */ (null));
  const saveRef = useRef(/** @type {HTMLButtonElement|null} */ (null));
  const refs = useFlowRefs();

  // PREFILL: a Scene handed over after the draft opened (a new draft is seeded with it).
  const handOver = useSceneHandOver({
    recentScene,
    draft,
    sceneId: value.sceneId,
    accepts: (sceneId) => definitions[sceneId] !== undefined,
    choose: (sceneId) => draft.patch({ sceneId }),
  });

  const focusRegion = () => regionRef.current?.focus();
  const confirm = useConfirm(focusRegion, (_result, request) =>
    request.after !== undefined ? request.after() : focusRegion(),
  );

  const write = useFlowWrite({ draft, confirm, failure: SCHEDULE.failure });
  // A refusal Central routed to a field stands until the draft changes.
  const refusedFor = useRef(null);
  useEffect(() => {
    if (refusedFor.current !== null && !sameValue(refusedFor.current, value)) {
      refusedFor.current = null;
      setServerProblem(null);
    }
  }, [value]);
  const problemList = useMemo(
    () =>
      inStepOrder(
        [...programDraftProblems(value), ...(serverProblem === null ? [] : [serverProblem])],
        SCHEDULE_FIELD_STEP,
        SCHEDULE_STEPS,
      ),
    [value, serverProblem],
  );
  const problems = useProblems(problemList);

  const flow = useFlowInstance({
    section: "schedule",
    draft,
    route,
    navigate,
    markDraft,
    keys: SCHEDULE_KEYS,
    refs,
    availability: (key) => {
      const id = editedId(key);
      if (id === null) return "ok";
      if (programsMap[id] === undefined) return "missing";
      return programEditDraft(programsMap[id]) === null ? "unavailable" : "ok";
    },
    steps: SCHEDULE_STEPS,
    fieldStep: SCHEDULE_FIELD_STEP,
    advancedFields: SCHEDULE_ADVANCED_FIELDS,
    problemList,
    problems,
    confirm,
    onOpened: () => { handOver.clear(); setReloaded(null); setCurrent(null); setServerProblem(null); },
  });
  const { step } = flow;

  // A refusal routed to a field opens its step once the write is over (a held draft stays put).
  const [routeTo, setRouteTo] = useState(null);
  useEffect(() => {
    if (routeTo !== null && !write.busy) {
      setRouteTo(null);
      flow.openField(routeTo);
    }
  }, [routeTo, write.busy, flow]);

  /** A refusal: a field's code returns to its step; "changed" offers Reload; else the code. */
  const refused = (sent, result) => {
    const routed = REFUSAL_FIELDS[result.error];
    if (routed !== undefined) {
      refusedFor.current = value;
      setServerProblem(routed);
      setRouteTo(routed.field);      // once the write has let go of the draft
      sent.say(`Not saved: ${routed.message}`);
    } else if (result.error === "changed" && result.data?.current) {
      setCurrent(result.data.current);
      sent.say(schedule("changedReload", { name: value.name }));
    } else if (result.error === "missing") {
      sent.say(schedule("missing", { name: value.name }));
    } else {
      sent.refused(result);
    }
  };

  const storedProgram = editingId === null ? null : programsMap[editingId];
  const stale = editingId !== null && (
    storedProgram === undefined || !sameValue(storedProgram, value.expected) || current !== null
  );
  // Reload: reseed from the Program Central answered a 409 with (else the snapshot's).
  const reload = () => {
    draft.reseed();
    problems.reset();
    setCurrent(null);
    setReloaded(schedule("reloaded", { name: value.name }));
  };

  // An edit saves from the next window (PUT), or saves and applies now (POST …/apply-now): the
  // window playing now finishes gracefully and the new rule's window covering now plays at once.
  const saveEdit = (applyNow) => {
    if (stale || !flow.checkAll()) return;
    write.send(flow, async (sent) => {
      const path = `/v1/operator/programs/${encodeURIComponent(editingId)}${applyNow ? "/apply-now" : ""}`;
      const result = await sent.request(() => apiWrite(path, {
        method: applyNow ? "POST" : "PUT", body: { expected: value.expected, next: buildProgram(value) },
      }));
      if (result?.ok) {
        sent.say(schedule(applyNow ? "savedNow" : "saved", { name: result.data.name }));
        sent.finish();
      } else if (result === null || result.status >= 500) {
        sent.attempted([editingId]);
        sent.say(schedule("editUnconfirmed", { name: value.name, unconfirmed: NOT_CONFIRMED }));
      } else refused(sent, result);
    });
  };

  const onSave = () => {
    if (editingId !== null) {
      saveEdit(false);
      return;
    }
    write.send(flow, async (sent) => {
      const result = await sent.request(() => apiWrite("/v1/operator/programs", {
        method: "POST",
        body: buildProgram(value),
      }));
      if (result?.ok) {
        sent.say(schedule("created", { name: result.data.name }));
        handOver.clear();
        sent.finish();
      } else if (result === null || result.status >= 500) {
        sent.say(schedule("createUnconfirmed", { name: value.name, unconfirmed: NOT_CONFIRMED }));
      } else refused(sent, result);
    });
  };

  // --- Removing a Program.
  const removeProgram = useCallback(
    (program) => removal.run(
      program.program_id,
      () => apiWrite(
        `/v1/operator/programs/${encodeURIComponent(program.program_id)}?revision=${program.revision}`,
        { method: "DELETE" },
      ),
      (result) => {
        if (result.ok) {
          return { kind: "accepted", message: schedule("removeAccepted", { name: program.name }) };
        }
        if (result.status === 0 || result.status >= 500) {
          return {
            kind: "unknown",
            message: schedule("removeUnknown", { name: program.name }),
          };
        }
        return {
          kind: "refused",
          message: schedule("removeRefused", {
            name: program.name,
            reason: result.error === "changed" ? "it changed since this card was loaded" : result.error ?? `HTTP ${result.status}`,
          }),
        };
      },
    ),
    [removal],
  );

  // Removing a Program whose window is playing finishes its Run (central/runtime.py
  // `remove_program`), so it is confirmed (§9).
  const onRemove = (event, program) => {
    if (programState(snapshot, program.program_id)?.state === "running") {
      confirm.open(event, removeRunningRequest(program));
    } else {
      removeProgram(program);
    }
  };

  // --- Views.
  const stepProps = { value, patch: draft.patch, problems };
  const { advanced } = flow;
  const views = {
    scene: () => (
      <SceneStep
        {...stepProps}
        snapshot={snapshot}
        offered={handOver.offered}
        onUseOffered={handOver.take}
      />
    ),
    when: () => <WhenStep {...stepProps} />,
    review: () => <>
      {stale && <div className="notice notice--warn" role="status">
        <p>{schedule(storedProgram === undefined ? "missing" : "changed", { name: value.name })}</p>
        <p>{SCHEDULE.staleNote}</p>
        {storedProgram !== undefined && <button type="button" onClick={reload}>Reload</button>}
      </div>}
      {reloaded !== null && <p role="status">{reloaded}</p>}
      <ReviewStep {...stepProps} advanced={advanced("review")} onChange={flow.openField}
        windows={editingId === null ? null : snapshot?.runtime?.program_windows?.[editingId] ?? {}} />
      {editingId !== null && (
        <SaveBar label="Apply now" pending={false} message={SCHEDULE.applyNowNote}>
          <button type="button" disabled={write.busy || stale} onClick={() => saveEdit(true)}>Save and apply now</button>
        </SaveBar>
      )}
    </>,
  };

  return (
    <section
      ref={regionRef}
      tabIndex={-1}
      className="showrunner__region"
      role="region"
      aria-label={SCHEDULE.region}
    >
      <h2 className="showrunner__region-title">{SCHEDULE.region}</h2>
      <HeadingLevel level={3}>
      <FlowFrame
        flow={flow}
        draft={draft}
        keys={SCHEDULE_KEYS}
        noun={SCHEDULE.one}
        sectionLabel="Schedule"
        confirm={confirm}
        problems={problems}
        writeRef={saveRef}
        newLabel={SCHEDULE.newButton}
        cards={
          <>
            <p className="field__hint program-flow__intro">{SCHEDULE.intro}</p>
            {programs.length === 0 ? (
              <p className="program-scheduling__empty">{SCHEDULE.empty}</p>
            ) : (
              <ProgramCards programs={programs} snapshot={snapshot} onRemove={onRemove}
                onEdit={(id, event) => flow.start(editKey(id), event)}
                removing={removal.pending} removalFeedback={removal.feedback} />
            )}
          </>
        }
        unavailableReason={SCHEDULE.unavailable}
        title={editingId === null ? SCHEDULE.createForm : schedule("editForm", { name: storedProgram?.name ?? editingId })}
        steps={SCHEDULE_STEPS}
        formLabel={editingId === null ? SCHEDULE.createForm : schedule("editForm", { name: storedProgram?.name ?? editingId })}
        heading={HEADINGS[step]}
        busy={write.busy}
        onWrite={onSave}
        writeLabel={SCHEDULE.save}
        writeDisabled={write.busy || stale}
        problemsLabel={SCHEDULE.problems}
      >
        {step !== null && views[step]()}
      </FlowFrame>
      </HeadingLevel>
    </section>
  );
}

// A Program state's chip: the states that ask for a look, and playing.
const STATE_CHIPS = { running: PLAYING.playing, refused: SCHEDULE.didNotStart, none: SCHEDULE.noWindow };

/**
 * Stored Programs as cards of what they show: named by the Program's name, with its Scene's photos, its
 * When ("Mon–Fri, 17:00–23:00"), its Scene, the window playing now or the next one (Central's, on the
 * house clock) and its priority when it is not the usual one; Edit and Remove.
 */
function ProgramCards({ programs, snapshot, onRemove, onEdit, removing = NONE, removalFeedback = EMPTY }) {
  const definitions = snapshot?.runtime?.definitions ?? EMPTY;
  const scenes = programs.map((program) => definitions[program.scene_id]).filter((scene) => scene !== undefined);
  const photos = useScenePhotos(scenes, snapshot?.media?.sources ?? NO_SOURCES);
  return (
    <MediaCardList label={SCHEDULE.many} rows>
      {programs.map((program) => {
        const id = program.program_id;
        const { name } = program;
        const state = programState(snapshot, id);
        const feedback = Object.hasOwn(removalFeedback, id) ? removalFeedback[id] : null;
        const chip = STATE_CHIPS[state.state];
        return (
          <MediaCardListItem key={id}>
            <MediaCard
              title={name}
              name={schedule("card", { name })}
              layout="row"
              mosaic={photos(definitions[program.scene_id]) ?? []}
              emptyText=""
              line={whenWords(program.when)}
              detail={[
                `Scene ${program.scene_id}`,
                [state.label, state.hint].filter(Boolean).join(" "),
                ...(program.priority === NEW_PROGRAM_DRAFT.priority ? [] : [`Priority: ${priorityWords(program.priority)}`]),
              ]}
              verdict={chip === undefined ? null : { severity: state.severity, label: chip, receipt: null }}
              note={feedback?.message}
              footer={<>
                {programEditDraft(program) === null && <Note>{SCHEDULE.editUnavailable}</Note>}
                <ActionRow>
                  {programEditDraft(program) !== null && (
                    <Button aria-label={schedule("editButton", { name })} onClick={(event) => onEdit(id, event)}>Edit</Button>
                  )}
                  <Button variant="ghost" aria-label={schedule("removeButton", { name })} aria-busy={removing.has(id)}
                    disabled={removing.has(id) || feedback?.kind === "accepted"} onClick={(event) => onRemove(event, program)}>
                    {removing.has(id) ? "Removing…" : "Remove"}
                  </Button>
                </ActionRow>
              </>}
            />
          </MediaCardListItem>
        );
      })}
    </MediaCardList>
  );
}

/** Remove a Program whose window is playing: its Run is asked to finish now. */
function removeRunningRequest(program) {
  return {
    key: `remove-program:${program.program_id}`,
    title: schedule("removeDialog", { name: program.name }),
    confirmLabel: "Confirm remove",
    body: (
      <p>
        {`It is playing now. Scene “${program.scene_id}” finishes at the end of its current cycle, ` +
          "after any outro. No later window plays."}
      </p>
    ),
    run: async () => {
      const result = await apiWrite(
        `/v1/operator/programs/${encodeURIComponent(program.program_id)}?revision=${program.revision}`,
        { method: "DELETE" },
      );
      if (result.ok) {
        return { state: "done", message: schedule("removed", { name: program.name }) };
      }
      if (result.status >= 500) {
        return { state: "unknown", message: UNKNOWN_MESSAGE };
      }
      return { state: "refused", message: `Not removed: ${result.error ?? result.status}.` };
    },
  };
}
