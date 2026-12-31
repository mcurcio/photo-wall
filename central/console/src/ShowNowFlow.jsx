import React, { useEffect, useId, useMemo, useRef, useState } from "react";

import { apiWrite, callApi } from "./apiWrite.js";
import { activationProblems } from "./authoring.js";
import { useConfirm } from "./ConfirmAction.jsx";
import { PriorityField, useProblems } from "./Field.jsx";
import { frameLabel } from "./domain/fed-frame.ts";
import { SceneChoice } from "./domain/scene-card.tsx";
import { SourceCheckProblem } from "./domain/source-check-problem.tsx";
import { CHECK_FAILED } from "./sourceWords.js";
import { Advanced } from "./flow/Advanced.jsx";
import { CheckAnswers, NotChosen } from "./flow/CheckAnswers.jsx";
import { FlowFrame } from "./flow/FlowFrame.jsx";
import { OfferedScene } from "./flow/InstanceNotice.jsx";
import { inStepOrder } from "./flow/steps.js";
import { useFlowDraft } from "./flow/useFlowDraft.js";
import { useFlowInstance, useFlowRefs } from "./flow/useFlowInstance.js";
import { useFlowWrite } from "./flow/useFlowWrite.js";
import { useSceneHandOver } from "./flow/useSceneHandOver.js";
import { mediaNow, sourceState } from "./mediaHealth.js";
import { FitBoardFor } from "./domain/photo-fit-board.tsx";
import {
  activationAnswer,
  chosenFrames,
  editActivation,
  endAt,
  framesProblems,
  framesRow,
  framesWords,
  howLongOptions,
  howLongWords,
  lengthWords,
  PAUSE_LENGTHS,
  REFUSAL_WORDS,
  REPEAT_LABELS,
  seedShowNow,
  showLabel,
  showNowBody,
  shownHowLong,
  shownPriority,
  SHOW_ADVANCED_FIELDS,
  SHOW_FIELD_STEP,
  SHOW_KEYS,
  SHOW_NOW_LENGTHS,
  SHOW_STEPS,
  startedSentence,
  toggledFrames,
} from "./showNowModel.js";
import {
  coveringPriority,
  coveringRuns,
  cycleWording,
  protectingRuns,
  protectorOf,
  sceneFrames,
  sceneHasAuthoredMedia,
  sceneProtectedFrames,
  sceneSourceRefs,
  underneathSentence,
} from "./showState.js";
import { sourceName } from "./sourceNames.js";
import { SCENE, schedule } from "./showWords.js";
import { FrameChips, TargetPicker } from "./TargetPicker.jsx";
import { SettingRow } from "./patterns/setting-row.tsx";
import { UndoToast } from "./patterns/undo-toast.tsx";
import { SegmentedControl } from "./ui/segmented-control.tsx";
import { CONSTANTS } from "./generated/contract.ts";

const EMPTY = {};

// Each step's heading: the one question it asks.
const HEADINGS = { scene: "Which Scene?", review: "Check and show it now" };

// Said while the last request's outcome is unknown (its key is kept).
const UNKNOWN_ACTIVATION =
  "Outcome unknown. Try again; it will not start twice. " +
  "Changing the form makes this a new request.";

// Show now's routes beside the activation (central/show_now_routes.py; decision 0036, As built:
// slice 3): the ends the flow offers, and settings #84 and #86.
const ENDS_PATH = CONSTANTS.SHOW_NOW_ENDS_PATH;
const DEFAULTS_PATH = "/v1/operator/everyday-defaults";
// Settings #84 and #86 until Central's are read (central/show_now.py `EverydayDefaults`).
const FALLBACK_DEFAULTS = Object.freeze({ show_now_seconds: 3600, pause_seconds: 3600 });

/**
 * When the chosen Frames' Show now could end, from Central (its now and their next Night off),
 * read again whenever they change and with every snapshot read while Review shows (a read the
 * snapshot's own cadence drives, never a timer of this flow). Null until read, or with no Frame.
 *
 * @param {string[]|null} frames the chosen Frames, or null while Review is not shown
 * @param {object|null} snapshot
 */
function useShowNowEnds(frames, snapshot) {
  const [ends, setEnds] = useState(/** @type {{key: string, value: object}|null} */ (null));
  const key = frames === null ? null : frames.join("\n");
  useEffect(() => {
    if (key === null || key === "") return undefined;
    let current = true;
    const query = key.split("\n").map((frame) => `frame_id=${encodeURIComponent(frame)}`).join("&");
    callApi("ends", `${ENDS_PATH}?${query}`, { method: "GET" }).then((read) => {
      if (current && read.ok) setEnds({ key, value: read.ends });
    });
    return () => {
      current = false;
    };
  }, [key, snapshot]);
  return ends !== null && ends.key === key ? ends.value : null;
}

/**
 * Settings #84 and #86 (`GET`/`PUT /v1/operator/everyday-defaults`): Central's, read once the
 * flow mounts; `save` stores a change (last write wins) and says how it went.
 */
function useEverydayDefaults() {
  const [value, setValue] = useState(/** @type {object|null} */ (null));
  const [state, setState] = useState(/** @type {"idle"|"saving"|"saved"|"error"} */ ("idle"));
  useEffect(() => {
    let current = true;
    callApi("defaults", DEFAULTS_PATH, { method: "GET" }).then((read) => {
      if (current && read.ok) setValue(read.defaults);
    });
    return () => {
      current = false;
    };
  }, []);
  const save = async (next) => {
    setState("saving");
    const saved = await callApi("defaults", DEFAULTS_PATH, { method: "PUT", body: next });
    if (saved.ok) setValue(saved.defaults);
    setState(saved.ok ? "saved" : "error");
    return saved.ok;
  };
  return { value: value ?? FALLBACK_DEFAULTS, state, save };
}

/**
 * Show now (flow design §7 J7), on the Now page: Scene → Review, then the
 * activation (POST `/v1/operator/activations`), whose synchronous Admission is said at
 * the moment, from served facts only (slice 3 §11).
 *
 * THE CONTAINER. It owns the flow's one draft (`useFlowDraft`; showNowModel.js has its
 * shape) and never unmounts (the shell keeps Show sections mounted, rule 2), so a step
 * or section change, a Wall visit, a poll or the sign-in overlay keep the draft and its
 * ACTIVATION KEY. The key is minted with the draft and again by every change the
 * operator makes (`editActivation`); an unknown outcome keeps it, so a retry cannot
 * start the Scene twice, and so does a refusal before the Runtime (the session, the
 * origin: showNowModel.js `activationAnswer`); a known outcome ends the flow
 * (`finish`). The Scene step is
 * prefilled from the shell's `recentScene`: a clean draft follows each hand-over
 * (a Scene card's or the Scene flow's "Show now"); a dirty one, or one whose outcome is
 * unknown, is kept, and its Scene step offers the handed-over Scene instead (the kit's
 * `useSceneHandOver`, shared with the Schedule flow).
 *
 * PRIORITY defaults to showState.js `coveringPriority` of the Scene's frames, read from
 * the current snapshot until the operator sets one under Advanced. Review always shows
 * it; a priority below that default holds Advanced open with where the Run would stay
 * underneath (or, when the Scene protects frames a higher Run covers, that Central will
 * refuse it). When a live Run protects any of the frames, Central refuses it at any
 * priority: Review says so, holds Advanced open, and never promises "on top".
 * Refusals keep slice 3's wording (`admissionSentence`).
 *
 * @param {{snapshot: object|null, route: import("./routes.js").Route|null,
 *          navigate: (route: import("./routes.js").Route, options?: {replace?: boolean}) => void,
 *          recentScene: {sceneId: string, seq: number}|null,
 *          markDraft: (section: string, dirty: boolean) => void}} props
 */
export function ShowNowFlow({ snapshot, route, navigate, recentScene, markDraft }) {
  const definitions = snapshot?.runtime?.definitions ?? EMPTY;
  const draft = useFlowDraft(
    seedShowNow(recentScene?.sceneId ?? null, definitions, undefined, route?.initialTarget ?? null),
  );
  const value = draft.value ?? seedShowNow(null, EMPTY, () => "")();

  // The last outcome, held here only; null until an activation. An Admission is put in
  // words on each render, so the Run that refused it is named once served.
  const [outcome, setOutcome] = useState(
    /** @type {null|{unknown: true}|{text: string}|{asked: object, admission: object}} */ (null),
  );
  const refs = useFlowRefs();
  const unknown = outcome !== null && "unknown" in outcome;

  const scene = definitions[value.sceneId];
  const frames = useMemo(() => sceneFrames(scene), [scene]);
  const sourceRefs = useMemo(() => sceneSourceRefs(scene), [scene]);
  const authoredMedia = useMemo(() => sceneHasAuthoredMedia(scene), [scene]);
  // The Frames it is shown on: every Frame of the Scene, or the one of "Show now here…",
  // until the person ticks their own (#85).
  const chosen = useMemo(() => chosenFrames(value, frames), [value, frames]);
  const named = (frameId) => frameLabel(snapshot, frameId);
  const covering = coveringPriority(snapshot, chosen);
  // Whether a live Run covers the frames at all: one may itself have priority 0.
  const covered = coveringRuns(snapshot, chosen).length > 0;
  // Whether one protects any of them: Central refuses it at any priority.
  const protectedNow = protectingRuns(snapshot, chosen).length > 0;
  const priority = shownPriority(value, covering);
  const defaults = useEverydayDefaults();
  const seconds = defaults.value.show_now_seconds;

  const problemList = useMemo(
    () =>
      inStepOrder(
        [
          ...activationProblems({ sceneId: value.sceneId, priority }),
          ...(value.sceneId === "" ? [] : framesProblems(chosen)),
        ],
        SHOW_FIELD_STEP,
        SHOW_STEPS,
      ),
    [value.sceneId, priority, chosen],
  );
  const problems = useProblems(problemList);
  // One confirmation for this flow: discarding its draft (its `after` runs once done).
  const confirm = useConfirm(
    () => refs.newRef.current?.focus(),
    (_result, request) => request.after?.(),
  );

  const flow = useFlowInstance({
    section: "now",
    draft,
    route,
    navigate,
    markDraft,
    keys: SHOW_KEYS,
    refs,
    steps: SHOW_STEPS,
    fieldStep: SHOW_FIELD_STEP,
    advancedFields: SHOW_ADVANCED_FIELDS,
    problemList,
    problems,
    confirm,
    onOpened: () => {
      setOutcome(null);
      handOver.clear();
    },
  });
  const { step } = flow;
  const write = useFlowWrite({ draft, confirm, failure: "Not started" });
  const ends = useShowNowEnds(step === "review" && value.sceneId !== "" ? chosen : null, snapshot);
  const howLong = shownHowLong(value, ends);
  const end = endAt(howLong, ends, seconds);

  // "Show now here…" while the draft is clean: that Frame alone (a dirty draft keeps its own).
  const initialTarget = route?.initialTarget ?? null;
  useEffect(() => {
    if (initialTarget !== null && draft.value !== null && !draft.dirty && draft.value.target !== initialTarget) {
      draft.patch(editActivation({ target: initialTarget, frames: null }));
    }
  }, [initialTarget, draft]);

  // A clean draft follows the Scene the operator last saved or picked, while it is
  // stored; a dirty one, or one whose outcome is unknown (its key must be kept for the
  // retry), is kept and offered it instead.
  const handOver = useSceneHandOver({
    recentScene,
    draft,
    sceneId: value.sceneId,
    held: unknown,
    accepts: (sceneId) => definitions[sceneId] !== undefined,
    choose: (sceneId) => edit({ sceneId }, "scene"),
  });

  const edit = (changes, field = null) => {
    draft.patch(editActivation(changes));
    if (field !== null) {
      problems.touch(field);
    }
  };

  const activate = () =>
    write.send(flow, async (sent) => {
      const asked = {
        sceneId: value.sceneId, priority: Number(priority), frames: framesWords(chosen.map(named), frames), end,
      };
      const body = showNowBody(value, { frames: chosen, howLong, seconds, priority: asked.priority });
      setOutcome(null);
      const result = await sent.request(() =>
        apiWrite("/v1/operator/activations", { method: "POST", body }),
      );
      const answer = activationAnswer(result);
      if (answer.kind === "unknown") {
        setOutcome({ unknown: true }); // the draft, and its key, stay for the retry
        return;
      }
      if (answer.kind === "kept") {
        // Refused before it reached the Runtime (the session, the page's origin, the
        // request): nothing started, and the draft and its key stay for the retry.
        setOutcome({ text: answer.text });
        return;
      }
      setOutcome(
        result.ok
          ? { asked, admission: result.data }
          : { text: REFUSAL_WORDS[result.error] ?? `Not started: ${result.error ?? `HTTP ${result.status}`}.` },
      );
      sent.finish();
    });

  const priorityValid = !problemList.some((problem) => problem.field === "priority");
  const stepProps = { value, problems, edit, snapshot, frames, sourceRefs, authoredMedia };
  const writeLabel = showLabel(howLong, end, seconds);
  const views = {
    scene: () => (
      <SceneStep
        {...stepProps}
        definitions={definitions}
        offered={handOver.offered}
        onTake={handOver.take}
      />
    ),
    review: () => (
      <ReviewStep
        {...stepProps}
        chosen={chosen}
        ends={ends}
        seconds={seconds}
        howLong={howLong}
        end={end}
        defaults={defaults}
        definitions={definitions}
        covering={covering}
        covered={covered}
        protectedNow={protectedNow}
        priority={priority}
        priorityValid={priorityValid}
        advanced={flow.advanced("review")}
        onChange={flow.openField}
      />
    ),
  };

  return (
    <FlowFrame
      className="show-now"
      flow={flow}
      draft={draft}
      keys={SHOW_KEYS}
      noun="Show now"
      sectionLabel="Now"
      confirm={confirm}
      problems={problems}
      said={
        // The SYNCHRONOUS activation outcome — shown at the moment, only after an
        // activation (null until then).
        outcome !== null && (
          <p className="run-control__outcome flow__said" role="status" aria-label="Show now outcome">
            {unknown
              ? UNKNOWN_ACTIVATION
              : "text" in outcome
                ? outcome.text
                : admissionSentence(snapshot, outcome.asked, outcome.admission)}
          </p>
        )
      }
      newLabel={SCENE.showNow}
      replace
      title="Show a Scene now"
      steps={SHOW_STEPS}
      formLabel="Show a Scene now"
      heading={HEADINGS[step]}
      busy={write.busy}
      onWrite={activate}
      writeLabel={writeLabel}
      problemsLabel="Show now problems"
    >
      {step !== null && views[step]()}
    </FlowFrame>
  );
}

/** The Scene's frames with their health, or why there are none. */
function SceneFramesValue({ snapshot, frames }) {
  return frames.length > 0 ? (
    <FrameChips snapshot={snapshot} frameIds={frames} recoveryLinks />
  ) : "none";
}

/**
 * Step 1, Scene: the one Scene picker (slice 3 §3), a card each; the chosen one says the Frames it reaches. `offered`
 * is a Scene handed over while the draft keeps its own: a button offers it instead.
 */
function SceneStep({ value, problems, edit, snapshot, frames, sourceRefs, authoredMedia, definitions, offered, onTake }) {
  return (
    <>
      <OfferedScene
        offered={offered}
        current={value.sceneId}
        drafts="shows"
        take="showInstead"
        onTake={onTake}
      />
      <SceneChoice
        id={problems.idFor("scene")}
        label="Scene"
        reason={problems.reasonFor("scene")}
        snapshot={snapshot}
        value={value.sceneId}
        onChange={(sceneId) => edit({ sceneId }, "scene")}
        chosen={value.sceneId !== "" && (
          <>
            <dl className="record record--even">
              <dt>Frames</dt>
              <dd>
                <SceneFramesValue snapshot={snapshot} frames={frames} />
              </dd>
            </dl>
            <SceneSources snapshot={snapshot} refs={sourceRefs} authoredMedia={authoredMedia} />
            {sourceRefs.length > 0 && frames.length > 0 && (
              <SceneFit sceneId={value.sceneId} scene={definitions[value.sceneId]} sourceRefs={sourceRefs} frames={frames} />
            )}
          </>
        )}
      />
    </>
  );
}

/**
 * How the chosen Scene's photos fit its Frames, in one line that opens its Fit board
 * (follow-ups C1): "Fits 3 of 4 Frames · Hall has no photo that fits". At the Scene's crop
 * limit, or the house's when it has none.
 */
function SceneFit({ sceneId, scene, sourceRefs, frames }) {
  const cropLimit = typeof scene?.selection?.crop_limit === "number" ? scene.selection.crop_limit : null;
  const sourceKey = sourceRefs.join("\n");
  const frameKey = frames.join("\n");
  const question = useMemo(() => ({
    selection: { sources: sourceKey.split("\n") }, frames: frameKey.split("\n"), crop_limit: cropLimit,
  }), [sourceKey, frameKey, cropLimit]);
  return (
    <FitBoardFor question={question} size="strip" lead="wall" title={`How ${sceneId} fills its Frames`}
      judged={{ at: "show-now", ownCrop: cropLimit !== null }} />
  );
}

/**
 * Review's words for the priority: its value, and where a default comes from. `covered`
 * says whether any live Run covers the frames (a covering Run may have priority 0), and
 * `protectedNow` whether one protects any of them (no priority shows it on top then).
 */
function priorityWords(value, priority, covering, covered, protectedNow) {
  if (value.priority !== null) {
    return Number(priority) < covering
      ? `${priority} (below ${covering}, the highest of what shows on its Frames)`
      : String(priority);
  }
  if (!covered) {
    return "0 (the default: nothing else shows on its Frames)";
  }
  const lead = `${priority} (the default: the highest of what shows on its Frames has priority ${covering}`;
  return protectedNow ? `${lead})` : `${lead}; at equal priority the newer one shows on top)`;
}

/**
 * Step 2, Review (UX spec §6): a check-answers list of every value, the advanced ones
 * included: the Scene, its **Frames** (every one ticked; Change opens the picker in place, the
 * Scene's own Frames only), **How long** (asked once: its row's Change opens its three choices in
 * place, "Until Night off" absent while no chosen Frame turns off ahead), and under Advanced "Priority", "If it is already running"
 * and settings #84, #85 and #86. A priority below the default holds Advanced open and says
 * where it stays underneath, or, for a Scene that protects those frames, that Central will
 * refuse it.
 */
function ReviewStep({
  value,
  problems,
  edit,
  snapshot,
  frames,
  chosen,
  ends,
  seconds,
  howLong,
  end,
  defaults,
  sourceRefs,
  authoredMedia,
  definitions,
  covering,
  covered,
  protectedNow,
  priority,
  priorityValid,
  advanced,
  onChange,
}) {
  const repeatName = useId();
  const hintId = useId();
  // The Frames' picker, opened in place by Change and held open while none is ticked.
  const [picking, setPicking] = useState(false);
  const framesOpen = picking || chosen.length === 0;
  // How long's choices, opened in place by its row's Change (or by a problem with the end chosen).
  const [choosingHowLong, setChoosingHowLong] = useState(false);
  const howLongOpen = choosingHowLong || problems.reasonFor("howLong") != null;
  const underneath = priorityValid
    ? underneathSentence(
        snapshot,
        chosen,
        Number(priority),
        sceneProtectedFrames(definitions[value.sceneId]),
      )
    : null;
  const restartsFor = cycleWording(definitions[value.sceneId]) ?? "plays until finished";
  const named = (frameId) => frameLabel(snapshot, frameId);
  // The Frames in words, then each with its status (a Frame that needs a look links to its tab).
  const framesValue = chosen.length === 0 ? <NotChosen /> : (
    <>
      {framesRow(chosen.map(named), frames)}
      <SceneFramesValue snapshot={snapshot} frames={chosen} />
    </>
  );
  return (
    <>
      <CheckAnswers
        onChange={(field) => {
          if (field === "frames") setPicking(true);
          if (field === "howLong") setChoosingHowLong(true);
          onChange(field);
        }}
        rows={[
          { label: "Scene", field: "scene", value: value.sceneId === "" ? <NotChosen /> : value.sceneId },
          { label: "Frames", field: "frames", value: framesValue },
          { label: "How long", field: "howLong", value: howLongWords(howLong, end, seconds) },
          {
            label: "Priority",
            field: "priority",
            value: priorityWords(value, priority, covering, covered, protectedNow),
          },
          { label: "If it is already running", field: "repeat", value: REPEAT_LABELS[value.repeat] },
        ]}
      />
      {framesOpen && (
        <TargetPicker
          id={problems.idFor("frames")}
          reason={problems.reasonFor("frames")}
          snapshot={snapshot}
          only={frames}
          targets={new Set(chosen)}
          onToggle={(frameId) => edit({ frames: toggledFrames(chosen, frameId) }, "frames")}
        />
      )}
      {howLongOpen && (
        <div id={problems.idFor("howLong")} className="show-now__how-long">
          <SegmentedControl
            label="How long"
            layout="stack"
            value={howLong}
            options={howLongOptions(ends, seconds)}
            onChange={(next) => edit({ howLong: next }, "howLong")}
          />
        </div>
      )}
      {value.sceneId !== "" && (
        <SceneSources snapshot={snapshot} refs={sourceRefs} authoredMedia={authoredMedia} />
      )}
      <Advanced
        summary={`Priority ${priority} · ${REPEAT_LABELS[value.repeat]}`}
        open={advanced.open}
        lockedOpen={underneath !== null}
        onToggle={advanced.onToggle}
      >
        <PriorityField
          label="Priority"
          problems={problems}
          value={priority}
          onChange={(next) => edit({ priority: next }, "priority")}
        />
        {underneath !== null && (
          <p className="show-now__underneath notice notice--warn" role="status">
            {underneath}
          </p>
        )}
        <fieldset
          id={problems.idFor("repeat")}
          className="run-control__repeat"
          aria-label="If it is already running"
        >
          <legend>If it is already running</legend>
          {Object.entries(REPEAT_LABELS).map(([repeat, label]) => (
            <label key={repeat} className="run-control__repeat-option">
              <input
                type="radio"
                name={repeatName}
                aria-describedby={repeat === "restart" ? hintId : undefined}
                checked={value.repeat === repeat}
                onChange={() => edit({ repeat })}
              />
              {label}
            </label>
          ))}
          {value.repeat === "restart" && (
            <p id={hintId} className="field__hint">
              {schedule("restartHint", { length: restartsFor })}
            </p>
          )}
        </fieldset>
        <EverydaySettings defaults={defaults} />
      </Advanced>
    </>
  );
}

/**
 * Settings #84, #85 and #86 under Advanced (UX spec §6, U7), each a SettingRow saved as it
 * changes, with Undo: how long Show now lasts, which Frames it starts with (the one choice
 * so far, stated), and how long a pause lasts.
 */
function EverydaySettings({ defaults }) {
  const [toast, setToast] = useState(/** @type {null|{key: number, message: string, before: object}} */ (null));
  const toasts = useRef(0);   // each toast its own key; never the browser's clock (R10)
  const change = async (patch, message) => {
    const before = defaults.value;
    if (await defaults.save({ ...before, ...patch })) {
      toasts.current += 1;
      setToast({ key: toasts.current, message, before });
    }
  };
  const lengths = (choices, current) =>
    [...new Set([...choices, current])].sort((a, b) => a - b)
      .map((length) => ({ value: String(length), label: lengthWords(length) }));
  const state = defaults.state === "saved" ? "saved" : defaults.state;
  return (
    <>
      <SettingRow
        kind="house"
        label="Show now lasts"
        defaultLabel={`Default: ${lengthWords(FALLBACK_DEFAULTS.show_now_seconds)}`}
        state={state}
        control={
          <SegmentedControl
            label="Show now lasts"
            layout="grid"
            value={String(defaults.value.show_now_seconds)}
            options={lengths(SHOW_NOW_LENGTHS, defaults.value.show_now_seconds)}
            onChange={(next) =>
              change({ show_now_seconds: Number(next) }, `Show now lasts ${lengthWords(Number(next))}.`)}
          />
        }
      />
      <SettingRow
        kind="house"
        label="Show now starts with"
        state="idle"
        control={<p className="setting-row__stated">Every Frame of the Scene</p>}
      />
      <SettingRow
        kind="house"
        label="A pause lasts"
        defaultLabel={`Default: ${lengthWords(FALLBACK_DEFAULTS.pause_seconds)}`}
        state={state}
        control={
          <SegmentedControl
            label="A pause lasts"
            layout="grid"
            value={String(defaults.value.pause_seconds)}
            options={lengths(PAUSE_LENGTHS, defaults.value.pause_seconds)}
            onChange={(next) =>
              change({ pause_seconds: Number(next) }, `A pause lasts ${lengthWords(Number(next))}.`)}
          />
        }
      />
      {toast !== null && (
        <UndoToast
          key={toast.key}
          message={toast.message}
          onUndo={() => {
            defaults.save(toast.before);
            setToast(null);
          }}
          onExpire={() => setToast(null)}
        />
      )}
    </>
  );
}

/**
 * The chosen Scene's Photo sources (roadmap 4, K4; follow-ups D1), one line: each by its name and
 * its check's state in words ("garden (Checked Sun 03:39)"). Checking a Source is the Sources
 * page's action, not this quick action's.
 */
function SceneSources({ snapshot, refs, authoredMedia }) {
  const sources = snapshot?.media?.sources ?? [];
  const now = mediaNow(snapshot);
  const chosen = refs.map((ref) => sources.find((candidate) => candidate.source_ref === ref) ?? null);
  const words = refs.map((ref, index) => {
    const source = chosen[index];
    const state = source === null ? null : sourceState(source, now);
    // A failed check is said once, as its problem below (SourceCheckProblem).
    const label = state === null ? "its state is not served" : state.state === "failed" ? CHECK_FAILED : state.label;
    return `${sourceName(source ?? ref)} (${label})`;
  });
  return (
    <>
      <dl className="record record--even" aria-label="Photos from">
        <dt>Photos from</dt>
        <dd>
          {refs.length > 0 ? words.join(", ")
            : authoredMedia ? "Hand-picked photos" : "No Photo source"}
        </dd>
      </dl>
      {chosen.map((source, index) => source !== null && (
        <SourceCheckProblem key={refs[index]} name={sourceName(source)} check={source.check} />
      ))}
    </>
  );
}

/**
 * An Admission in words (slice 3 §11; UX spec §6: never "Run", "Activation" or "admission"),
 * from served facts only: a refusal names the Scene Central says refused it
 * (`blocking_run_id`) once the snapshot serves it, and a start says its Frames and its end as
 * Central serves it (the Run's `ends_at`), else as asked.
 *
 * @param {object|null} snapshot the current snapshot
 * @param {{sceneId: string, priority: number, frames: string, end: number|null}} asked
 * @param {{status: string, run_id?: string|null, reason: string|null, blocking_run_id?: string|null}} admission
 * @returns {string}
 */
function admissionSentence(snapshot, asked, admission) {
  switch (admission?.status) {
    case "admitted": {
      const served = (snapshot?.runtime?.current?.runs ?? []).find((run) => run.run_id === admission.run_id);
      return startedSentence(asked.sceneId, asked.frames, served === undefined ? asked.end : served.ends_at ?? null);
    }
    case "ignored":
      return `Not started: “${asked.sceneId}” already shows on ${asked.frames}, left as is.`;
    case "queued":
      return `Waiting: “${asked.sceneId}” starts on ${asked.frames} when it ends there.`;
    case "expired":
      return "Not started: it expired before it could start.";
    case "rejected":
      break;
    default:
      return UNKNOWN_ACTIVATION;
  }
  const { run, frames } = protectorOf(snapshot, admission);
  if (admission.reason === "protected_frames") {
    return run !== null
      ? `Not started: ${frames} is kept for “${run.scene_id}”.`
      : "Not started: its Frames are kept for another Scene.";
  }
  if (admission.reason === "protection_not_visible") {
    return run !== null
      ? `Not started: this Scene keeps Frames that “${run.scene_id}” ` +
          `(priority ${run.priority}) shows on; use priority at least ${run.priority}.`
      : "Not started: this Scene keeps Frames that a higher priority shows on.";
  }
  if (admission.reason === "queue_full") {
    return "Not started: 16 requests are already waiting.";
  }
  return `Not started: ${admission.reason ?? "refused"}.`;
}
